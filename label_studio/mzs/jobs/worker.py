import logging
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from .models import LEASED, DispatchState, ItemState, State
from .service import actor_authorized, epoch, locked_job, touch, transition

logger = logging.getLogger(__name__)
_handlers = {}


@contextmanager
def register_handler(kind, handler):
    """Temporarily install a handler in this process (for fixtures and embedded runners)."""
    previous = _handlers.get(kind)
    _handlers[kind] = handler
    try:
        yield handler
    finally:
        if previous is None:
            _handlers.pop(kind, None)
        else:
            _handlers[kind] = previous


def handler_for(kind):
    if kind in _handlers:
        return _handlers[kind]
    path = getattr(settings, 'MZS_JOB_HANDLERS', {}).get(kind)
    return import_string(path) if path else None


class TemporaryJobError(Exception):
    """A transient domain failure with no outstanding unpublished side effects."""


@dataclass(frozen=True)
class Lease:
    job_id: str
    generation: int
    deployment_epoch: int

    def checkpoint(self):
        return checkpoint(self)

    def publish(self, **kwargs):
        return publish(self, **kwargs)

    def pending_items(self):
        from .models import JobItem

        return JobItem.objects.filter(job_id=self.job_id, state=ItemState.PENDING).order_by('task_id')


def renew(job):
    job.heartbeat_at = timezone.now()
    job.lease_until = job.heartbeat_at + timedelta(seconds=getattr(settings, 'MZS_JOB_LEASE_SECONDS', 90))
    job.save(update_fields=['heartbeat_at', 'lease_until'])


@transaction.atomic
def claim(job_id, generation, deployment_epoch):
    job = locked_job(job_id)
    if (
        not job
        or job.state != State.QUEUED
        or (generation, deployment_epoch) != (job.generation, job.deployment_epoch)
    ):
        return None
    if deployment_epoch != epoch():
        return None
    if not actor_authorized(job):
        transition(job, State.FAILED, 'access_revoked', error_code='ACCESS_REVOKED')
        return None
    renew(job)
    transition(job, State.RUNNING, 'claim')
    job.outbox.filter(generation=generation).update(dispatch_status=DispatchState.CLOSED)
    return Lease(str(job.pk), generation, deployment_epoch)


def settle_control(job):
    if job.state == State.CANCELING:
        transition(job, State.CANCELED, 'settle_cancel')
    elif job.state == State.PAUSING:
        transition(job, State.PAUSED, 'settle_pause')


def guarded_job(lease):
    job = locked_job(lease.job_id)
    if (
        not job
        or job.generation != lease.generation
        or job.deployment_epoch != lease.deployment_epoch
        or job.deployment_epoch != epoch()
        or job.state not in LEASED
        or job.lease_until is None
        or job.lease_until <= timezone.now()
    ):
        return None
    if job.state != State.RUNNING:
        settle_control(job)
        return None
    if not actor_authorized(job):
        transition(job, State.FAILED, 'access_revoked', error_code='ACCESS_REVOKED')
        return None
    return job


@transaction.atomic
def checkpoint(lease):
    job = guarded_job(lease)
    if not job:
        return False
    renew(job)
    return True


@transaction.atomic
def publish(
    lease,
    *,
    item_id=None,
    outcome=None,
    reason='',
    result_ref=None,
    phase=None,
    snapshot_status=None,
    irreversible=None,
    commit=None,
    complete=False,
    complete_pending=False,
):
    """Publish at a fenced boundary. `commit` performs only transactional domain writes and live resource checks.

    Callers stage external output outside this transaction and make it visible only through the committed DB reference.
    """
    job = guarded_job(lease)
    if not job:
        return False
    item = None
    if item_id is not None:
        if outcome not in (ItemState.SUCCEEDED, ItemState.FAILED, ItemState.SKIPPED):
            raise ValueError('Invalid item outcome')
        item = job.items.filter(task_id=item_id, state=ItemState.PENDING).first()
        if item is None:
            return False
    elif outcome is not None:
        raise ValueError('Item outcome requires an item ID')
    if result_ref is not None:
        validate_ref(result_ref)
    if snapshot_status is not None and (
        job.kind != 'delivery' or snapshot_status not in ('not_captured', 'available', 'expired')
    ):
        raise ValueError('Invalid snapshot status')
    if irreversible is not None and (job.kind != 'maintenance' or irreversible is not True):
        raise ValueError('Only maintenance can enter an irreversible phase')
    if commit is not None:
        commit()
    fields = []
    if complete_pending:
        if job.kind != 'delivery' or not complete or item is not None:
            raise ValueError('Bulk completion is only available when publishing a delivery')
        count = job.items.filter(state=ItemState.PENDING).update(state=ItemState.SUCCEEDED)
        job.succeeded += count
        job.processed += count
        fields.extend(['processed', 'succeeded'])
    if item is not None:
        item.state, item.terminal_reason, item.result_ref = outcome, reason, result_ref
        item.save(update_fields=['state', 'terminal_reason', 'result_ref'])
        setattr(job, outcome, getattr(job, outcome) + 1)
        job.processed += 1
        fields += ['processed', outcome]
    elif result_ref is not None:
        job.result_ref = result_ref
        fields.append('result_ref')
    for name, value in (('phase', phase), ('snapshot_status', snapshot_status), ('irreversible', irreversible)):
        if value is not None:
            setattr(job, name, value)
            fields.append(name)
    renew(job)
    if fields:
        touch(job, *fields)
    if complete:
        if job.processed != job.total:
            raise ValueError('Cannot complete a job with pending items')
        finish_job(job)
    return True


def validate_ref(ref):
    if not isinstance(ref, dict) or set(ref) != {'type', 'id'} or ref['type'] not in ('project', 'task', 'delivery'):
        raise ValueError('Invalid result reference')
    value = ref['id']
    if type(value) is int and 0 < value <= 2**63 - 1:
        return
    if isinstance(value, str) and len(value) == 36:
        UUID(value)
        return
    raise ValueError('Invalid result reference ID')


def finish_job(job):
    state = State.SUCCEEDED
    if job.failed:
        state = State.PARTIAL_FAILED if job.succeeded or job.skipped else State.FAILED
    transition(job, state, 'finish')


@transaction.atomic
def finish(lease, *, error_code='', temporary=False):
    job = guarded_job(lease)
    if not job:
        return False
    if temporary and job.attempt < getattr(settings, 'MZS_JOB_MAX_ATTEMPTS', 3):
        job.attempt += 1
        job.save(update_fields=['attempt'])
        transition(job, State.QUEUED, 'temporary_retry', requeue_at=timezone.now() + timedelta(seconds=2**job.attempt))
    elif error_code or job.processed < job.total:
        transition(job, State.FAILED, 'finish', error_code=error_code or 'INCOMPLETE_JOB')
    else:
        finish_job(job)
    return True


def execute(job_id, generation, deployment_epoch):
    """RQ entry point. A handler receives a Lease and publishes through its fenced methods."""
    lease = claim(job_id, generation, deployment_epoch)
    if lease is None:
        return
    from .models import Job

    try:
        handler = handler_for(Job.objects.only('kind').get(pk=job_id).kind)
        if handler is None:
            finish(lease, error_code='HANDLER_UNAVAILABLE')
            return
        handler(lease)
    except TemporaryJobError:
        finish(lease, error_code='UPSTREAM_TEMPORARY', temporary=True)
    except Exception as exc:
        logger.error('Job handler failed for job %s (%s)', job_id, type(exc).__name__)
        finish(lease, error_code='JOB_EXECUTION_FAILED')
    else:
        finish(lease)
