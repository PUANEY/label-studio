import logging
from datetime import timedelta

import django_rq
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from redis.exceptions import RedisError

from .models import LEASED, DispatchState, Job, JobOutbox, State
from .service import actor_authorized, epoch, locked_job, queue_name, transition
from .worker import execute, settle_control

logger = logging.getLogger(__name__)


def enqueue(row):
    job = row.job
    queue = django_rq.get_queue(queue_name(job.kind, job.source), is_async=True, commit_mode='auto')
    # Each dispatch has its own RQ identity. The database generation is the logical deduplication key.
    queue.enqueue_call(
        execute,
        args=(str(job.pk), row.generation, job.deployment_epoch),
        job_id=f'mzs-{job.pk}-{row.generation}-{row.pk}-{row.attempts}',
        result_ttl=0,
        ttl=getattr(settings, 'MZS_JOB_UNCLAIMED_SECONDS', 60),
    )


@transaction.atomic
def reserve(limit):
    now = timezone.now()
    rows = list(
        JobOutbox.objects.select_related('job')
        .select_for_update(skip_locked=True, of=('self',))
        .filter(
            dispatch_status__in=(DispatchState.PENDING, DispatchState.SENDING),
            next_attempt_at__lte=now,
            job__state=State.QUEUED,
            job__deployment_epoch=epoch(),
        )
        .order_by('next_attempt_at', 'id')[:limit]
    )
    for row in rows:
        row.attempts += 1
        row.dispatch_status = DispatchState.SENDING
        row.next_attempt_at = now + timedelta(seconds=30)
    JobOutbox.objects.bulk_update(rows, ['attempts', 'dispatch_status', 'next_attempt_at'])
    return rows


def dispatch(limit=20):
    """Send due outbox entries after committing the reservation."""
    if transaction.get_connection().in_atomic_block:
        raise RuntimeError('Dispatch must run outside an enclosing database transaction')
    rows = reserve(limit)
    for row in rows:
        try:
            enqueue(row)
        except RedisError:
            logger.warning('Redis dispatch failed for job %s, attempt %s', row.job_id, row.attempts)
            status = DispatchState.PENDING
            delay = min(60, 2 ** min(row.attempts, 6))
        else:
            status = DispatchState.DISPATCHED
            delay = getattr(settings, 'MZS_JOB_UNCLAIMED_SECONDS', 60)
        JobOutbox.objects.filter(pk=row.pk, attempts=row.attempts, dispatch_status=DispatchState.SENDING).update(
            dispatch_status=status, next_attempt_at=timezone.now() + timedelta(seconds=delay)
        )
    return len(rows)


@transaction.atomic
def recover_job(job_id, current_epoch):
    job = locked_job(job_id)
    if not job or job.deployment_epoch > current_epoch:
        return
    stale_epoch = job.deployment_epoch < current_epoch
    expired = job.lease_until is None or job.lease_until <= timezone.now()
    if job.state in (State.PAUSING, State.CANCELING) and (stale_epoch or expired):
        settle_control(job)
    elif (job.state in LEASED and (stale_epoch or expired)) or (job.state == State.QUEUED and stale_epoch):
        if actor_authorized(job):
            transition(job, State.QUEUED, 'recover', deployment_epoch=current_epoch)
        else:
            transition(job, State.FAILED, 'access_revoked', error_code='ACCESS_REVOKED')


def reconcile(limit=100):
    """Recover dropped broker messages and claims whose workers stopped renewing."""
    now = timezone.now()
    current_epoch = epoch()
    JobOutbox.objects.filter(
        dispatch_status=DispatchState.DISPATCHED,
        next_attempt_at__lte=now,
        job__state=State.QUEUED,
        job__deployment_epoch=current_epoch,
    ).update(dispatch_status=DispatchState.PENDING)
    candidates = (
        Job.objects.filter(
            Q(state__in=LEASED, deployment_epoch__lte=current_epoch)
            & (Q(lease_until__lte=now) | Q(lease_until__isnull=True) | Q(deployment_epoch__lt=current_epoch))
            | Q(state=State.QUEUED, deployment_epoch__lt=current_epoch)
        )
        .order_by('updated_at', 'id')
        .values_list('pk', flat=True)[:limit]
    )
    for job_id in list(candidates):
        recover_job(job_id, current_epoch)
