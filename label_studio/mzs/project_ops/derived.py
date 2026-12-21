import sys
from core.redis import redis_connected, start_job_async_or_sync
from django.db import transaction
from mzs.access.legacy_storage import worker_project_write
from rq import Retry, get_current_job


def run_derived_project_write(identity, operation, *args, **kwargs):
    from mzs.project_ops.maintenance import MaintenanceLocked

    actor_id, organization_id, project_id, permissions = identity
    try:
        with worker_project_write(actor_id, organization_id, project_id, *permissions):
            return operation(*args, **kwargs)
    except MaintenanceLocked:
        current_job = get_current_job()
        if current_job is None or current_job.func_name != f'{__name__}.run_derived_project_write':
            raise
        # RQ reschedules the same job and payload through its scheduler. Keep retrying
        # while maintenance is active, including gates that require operator recovery.
        return Retry(max=sys.maxsize, interval=30)


def schedule_derived_project_write(identity, operation, *args, **kwargs):
    def enqueue():
        start_job_async_or_sync(
            run_derived_project_write, identity, operation, *args, job_tenant=identity[1], **kwargs
        )

    if redis_connected():
        # The originating write may already be committed when the queue is unavailable.
        transaction.on_commit(enqueue, robust=True)
    else:
        run_derived_project_write(identity, operation, *args, **kwargs)
