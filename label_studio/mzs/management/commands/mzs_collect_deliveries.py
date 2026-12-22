import re
import shutil
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from mzs.delivery.models import Delivery
from mzs.delivery.storage import root
from mzs.jobs.models import TERMINAL
from projects.models import Project


class Command(BaseCommand):
    help = "Collect withdrawn, expired and abandoned private delivery files."

    def handle(self, **options):
        now = timezone.now()
        # Ordinary collection is not gap-manifest aware. If a gap-fill root owner
        # marker is present, refuse to collect from a root owned by another DB
        # instance; deployment must use one delivery root per DB instance (or a
        # verifiable per-instance directory).
        from django.db import connection
        from mzs.demo_gap_manifest import (
            database_instance_identity,
            instance_identity_matches,
            instance_reconcile_ready,
            read_root_owner,
        )

        try:
            owner_marker = read_root_owner(root())
        except Exception as exc:
            raise CommandError(f"Cannot verify delivery root ownership: {exc}") from exc
        if owner_marker is not None:
            current_identity = database_instance_identity(connection)
            if not instance_reconcile_ready(current_identity) or not instance_identity_matches(
                owner_marker.get("database_instance"), current_identity
            ):
                raise CommandError(
                    "Delivery root is owned by another database instance or its ownership "
                    "cannot be verified; refusing ordinary collection. Configure a "
                    "dedicated delivery root per database instance."
                )
        cutoff = (now - timedelta(days=1)).timestamp()
        count = 0
        for directory in root().iterdir():
            if not directory.is_dir() or directory.is_symlink():
                continue
            if directory.name.startswith("staging-"):
                if directory.stat().st_mtime < cutoff:
                    shutil.rmtree(directory, ignore_errors=True)
                    count += 1
                continue
            if not re.fullmatch(r"[0-9a-f]{32}", directory.name):
                continue
            delivery = Delivery.objects.select_related("job").filter(pk=directory.name).first()
            if delivery and delivery.job.state not in TERMINAL:
                continue
            keys = set()
            if (
                delivery
                and not delivery.deleted_at
                # Soft deletion revokes access but preserves each file's normal retention period.
                and Project.all_objects.filter(pk=delivery.project_id, organization_id=delivery.org_id).exists()
            ):
                if delivery.snapshot_key and delivery.snapshot_expires_at > now:
                    keys.add(delivery.snapshot_key)
                keys.update(
                    key.rsplit("/", 1)[0]
                    for key in delivery.files.filter(expires_at__gt=now).values_list("storage_key", flat=True)
                )
            for subdir in directory.iterdir():
                if not subdir.is_dir() or subdir.is_symlink():
                    continue
                if f"{directory.name}/{subdir.name}" not in keys and subdir.stat().st_mtime < cutoff:
                    shutil.rmtree(subdir, ignore_errors=True)
                    count += 1
        self.stdout.write(f"Collected {count} delivery directories.")
