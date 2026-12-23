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
        from mzs.demo_gap_manifest import verified_delivery_root

        now = timezone.now()
        cutoff = (now - timedelta(days=1)).timestamp()
        count = 0
        # Every path that can delete delivery artifacts shares the root lock,
        # a freshly opened connection, and the same DB/disk owner/generation/
        # committed-state proof.  The lock is held until collection finishes.
        with verified_delivery_root(None, root()) as guard:
            protected_keys = set(guard.get("protected_keys") or ())
            has_active_manifests = bool(guard.get("has_active_manifests"))

            def _protected(key):
                return key in protected_keys or any(
                    protected.startswith(key + "/") for protected in protected_keys
                )

            for directory in root().iterdir():
                if not directory.is_dir() or directory.is_symlink():
                    continue
                if directory.name.startswith("staging-"):
                    if not has_active_manifests and directory.stat().st_mtime < cutoff:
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
                    subdir_key = f"{directory.name}/{subdir.name}"
                    if (
                        subdir_key not in keys
                        and not _protected(subdir_key)
                        and subdir.stat().st_mtime < cutoff
                    ):
                        shutil.rmtree(subdir, ignore_errors=True)
                        count += 1
        self.stdout.write(f"Collected {count} delivery directories.")
