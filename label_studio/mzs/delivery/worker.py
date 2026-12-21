import logging
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread

from django.conf import settings
from django.db import OperationalError, connections, transaction
from django.utils import timezone
from mzs.access.api_base import AccessError
from mzs.jobs.service import audit
from mzs.jobs.worker import TemporaryJobError, finish
from mzs.project_ops.maintenance import require_open
from organizations.models import Organization

from . import artifacts
from .models import Delivery, DeliveryFile
from .snapshot import SourceChanged, capture
from .storage import artifact_path, stage_immutable, staging

logger = logging.getLogger(__name__)


@contextmanager
def heartbeat(lease):
    """Maintain the B3 fence while synchronous SDK and filesystem operations run."""
    done = Event()
    interval = max(0.1, getattr(settings, 'MZS_JOB_LEASE_SECONDS', 90) / 3)

    def renew():
        try:
            while not done.wait(interval):
                if not lease.checkpoint():
                    return
        except OperationalError:
            logger.warning("Could not renew delivery job %s", lease.job_id)
        finally:
            connections.close_all()

    thread = Thread(target=renew, name="delivery-heartbeat", daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()


def publish(lease, delivery, **kwargs):
    with transaction.atomic():
        if not Organization.objects.select_for_update().filter(pk=delivery.org_id).exists():
            return False
        require_open(delivery.project_id)
        return lease.publish(**kwargs)


def require_snapshot(delivery):
    snapshot = artifact_path(delivery.snapshot_key)
    if delivery.snapshot_expires_at <= timezone.now() or not all(
        (snapshot / name).is_file() for name in ("snapshot.json", "tasks.json")
    ):
        raise AccessError("SNAPSHOT_EXPIRED", "The snapshot is unavailable.")
    return snapshot


def run(lease):
    delivery = Delivery.objects.select_related("job").get(job_id=lease.job_id)
    if not lease.checkpoint():
        return
    try:
        with staging() as tmp, heartbeat(lease):
            work = Path(tmp)
            if not delivery.snapshot_key:
                if not publish(lease, delivery, phase="snapshot"):
                    return
                spool = work / "snapshot"
                spool.mkdir()
                delivery.captured_at = capture(delivery, spool)
                delivery.snapshot_key = stage_immutable(delivery, "snapshot", spool)
                delivery.snapshot_expires_at = timezone.now() + timedelta(
                    seconds=int(getattr(settings, "MZS_DELIVERY_SNAPSHOT_TTL_SECONDS", 7 * 86400))
                )

                def commit_snapshot():
                    delivery.save(
                        update_fields=[
                            "snapshot_key",
                            "captured_at",
                            "snapshot_expires_at",
                        ]
                    )
                    audit(delivery.job, "delivery.snapshot")

                if not publish(
                    lease,
                    delivery,
                    phase="convert",
                    snapshot_status="available",
                    commit=commit_snapshot,
                ):
                    return
            if not publish(lease, delivery, phase="convert"):
                return
            snapshot = require_snapshot(delivery)
            try:
                meta, converted = artifacts.convert(delivery, snapshot, work)
            except FileNotFoundError:
                require_snapshot(delivery)
                raise
            except (SourceChanged, AccessError, OSError):
                raise
            except Exception:
                finish(lease, error_code="CONVERSION_FAILED")
                return
            if not publish(lease, delivery, phase="package"):
                return
            output = work / "artifacts"
            output.mkdir()
            files = artifacts.package(delivery, meta, converted, output)
            key = stage_immutable(delivery, f"attempt-{delivery.job.attempt}", output)
            require_snapshot(delivery)

            def commit_files():
                if delivery.snapshot_expires_at <= timezone.now():
                    raise AccessError("SNAPSHOT_EXPIRED", "The snapshot has expired.")
                DeliveryFile.objects.bulk_create(
                    [
                        DeliveryFile(
                            delivery=delivery,
                            attempt=delivery.job.attempt,
                            storage_key=f"{key}/{filename}",
                            **data,
                        )
                        for filename, data in files
                    ]
                )
                audit(delivery.job, "delivery.publish")

            publish(
                lease,
                delivery,
                phase="publish",
                result_ref={"type": "delivery", "id": str(delivery.pk)},
                commit=commit_files,
                complete=True,
                complete_pending=True,
            )
    except SourceChanged:
        finish(lease, error_code="SOURCE_CHANGED")
    except AccessError as exc:
        if exc.detail.code == "MAINTENANCE_LOCKED":
            raise TemporaryJobError from exc
        if exc.detail.code == "SNAPSHOT_EXPIRED":
            with transaction.atomic():
                if lease.publish(snapshot_status="expired"):
                    finish(lease, error_code="SNAPSHOT_EXPIRED")
            return
        finish(lease, error_code=str(exc.detail.code))
    except (OSError, OperationalError) as exc:
        raise TemporaryJobError from exc
