import hashlib
import json
import os
from uuid import uuid4

from django.conf import settings
from django.db import OperationalError, transaction
from django.http import Http404
from mzs.access.api_base import AccessError
from mzs.access.policy import permission_codes
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import DispatchState, IdempotencyRecord, ItemState, Job, JobAudit, JobItem, JobOutbox, Kind, State

CONTROL_CODES = {Kind.PRELABEL: 'prelabel.run', Kind.DELIVERY: 'deliveries.manage', Kind.MAINTENANCE: 'projects.purge'}
SUBMIT_CODES = {**CONTROL_CODES, Kind.DELIVERY: 'deliveries.create'}
VIEW_CODES = {Kind.PRELABEL: 'projects.view', Kind.DELIVERY: 'deliveries.view', Kind.MAINTENANCE: 'projects.purge'}
QUEUES = {Kind.DELIVERY: 'mzs_delivery', Kind.MAINTENANCE: 'mzs_maintenance'}
ACTIVE_STATES = (State.QUEUED, State.RUNNING, State.PAUSING, State.PAUSED, State.CANCELING)


def epoch():
    return int(getattr(settings, 'MZS_JOB_DEPLOYMENT_EPOCH', os.environ.get('MZS_JOB_DEPLOYMENT_EPOCH', '1')))


def queue_name(kind, source):
    if kind == Kind.PRELABEL:
        return 'mzs_prelabel_interactive' if source == 'on_open' else 'mzs_prelabel_batch'
    return QUEUES[kind]


def item_limit():
    return int(getattr(settings, 'MZS_JOB_MAX_ITEMS', os.environ.get('MZS_JOB_MAX_ITEMS', '10000')))


def admission(kind, *, org_id, project_id, source, item_count, exclude_job_id=None):
    """Shared admission for a new submission and for a retry of an existing job.

    The same limits apply to both paths: the item ceiling and the one-active-batch rule of the
    prelabel pool. A retry is checked as if it were a new run of the same kind, minus the job
    that is being retried, so a retry never queues behind itself and never doubles the pool.
    """
    if item_count > item_limit():
        raise AccessError('RATE_LIMITED', 'Job item limit exceeded.', 429)
    if kind == Kind.PRELABEL and source != 'on_open':
        active = Job.objects.filter(
            org_id=org_id,
            project_id=project_id,
            kind=kind,
            state__in=ACTIVE_STATES,
        ).exclude(source='on_open')
        if exclude_job_id is not None:
            active = active.exclude(pk=exclude_job_id)
        if active.exists():
            raise AccessError('RATE_LIMITED', 'A batch prelabel job is already active in this project.', 429)


def admit_retry(job):
    """Admission for the retry action: the shared limits plus the scope checks of the job kind.

    A maintenance retry must still own the project latch it was accepted with. A latch that was
    released after the job went terminal, or one that now belongs to another job, refuses the
    retry instead of queueing a worker that can only fail.
    """
    admission(
        job.kind,
        org_id=job.org_id,
        project_id=job.project_id,
        source=job.source,
        item_count=job.total,
        exclude_job_id=job.pk,
    )
    if job.kind == Kind.MAINTENANCE and job.project_id is not None:
        # The project scope owns the maintenance latch, so it owns the availability check as well.
        from mzs.project_ops.admission import purge_admission

        purge_admission(job.project_id, job_id=job.pk)


def request_hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    ).hexdigest()


def checked_key(key, *, required):
    if key is None and not required:
        return None
    if not isinstance(key, str) or not key.strip() or len(key) > 255:
        raise ValidationError({'Idempotency-Key': 'A key of at most 255 characters is required.'})
    return key


def replay_entry(member, operation, key, digest):
    entry = dict(org_id=member.organization_id, actor_member_id=member.pk, operation=operation, key=key)
    record = IdempotencyRecord.objects.filter(**entry).first() if key is not None else None
    if record is not None and record.request_hash != digest:
        raise AccessError('IDEMPOTENCY_CONFLICT', 'This key was already used for a different request.')
    return record, dict(**entry, request_hash=digest)


def live_member(org_id, member_id):
    return (
        OrganizationMember.objects.filter(
            pk=member_id, organization_id=org_id, deleted_at__isnull=True, user__is_active=True
        )
        .exclude(mzs_access__enabled=False)
        .first()
    )


def project_in_org(org_id, project_id, *, lock=False):
    if project_id is None:
        return True
    projects = Project.objects.select_for_update() if lock else Project.objects
    return projects.filter(pk=project_id, organization_id=org_id).exists()


def execution_codes(kind):
    if kind == Kind.PRELABEL:
        return {SUBMIT_CODES[kind], 'projects.view', 'tasks.view'}
    visibility = 'projects.view' if kind == Kind.DELIVERY else VIEW_CODES[kind]
    return {SUBMIT_CODES[kind], visibility}


def service_identity_authorized(identity_id, *, project_id, member_id):
    from mzs.prelabel.models import PrelabelServiceIdentity

    return PrelabelServiceIdentity.objects.select_for_update().filter(
        pk=identity_id, project_id=project_id, member_id=member_id, enabled=True
    ).exists()


def actor_authorized(job):
    member = live_member(job.org_id, job.actor_member_id)
    if (
        job.capability != SUBMIT_CODES.get(job.kind)
        or not execution_codes(job.kind) <= permission_codes(member)
        or (job.kind == Kind.PRELABEL and job.project_id is None)
        or not project_in_org(job.org_id, job.project_id, lock=job.kind == Kind.PRELABEL)
    ):
        return False
    if job.actor_origin == 'human':
        return job.service_identity_id is None
    return (
        job.actor_origin == 'service'
        and job.kind == Kind.PRELABEL
        and job.source == 'import_sync'
        and service_identity_authorized(
            job.service_identity_id, project_id=job.project_id, member_id=job.actor_member_id
        )
    )


def locked_job(job_id):
    """Call inside atomic. Match B1's org lock before taking a Job lock."""
    org_id = Job.objects.filter(pk=job_id).values_list('org_id', flat=True).first()
    if org_id is None or not Organization.objects.select_for_update().filter(pk=org_id).exists():
        return None
    return Job.objects.select_for_update().filter(pk=job_id, org_id=org_id).first()


def audit(job, operation, *, member_id=None):
    JobAudit.objects.create(
        job=job, operation=operation, actor_member_id=member_id, state=job.state, version=job.version
    )


def outbox(job, **kwargs):
    return JobOutbox.objects.create(job=job, generation=job.generation, **kwargs)


def touch(job, *fields):
    job.version += 1
    job.save(update_fields=[*fields, 'version', 'updated_at'])


def transition(job, state, operation, *, member_id=None, error_code='', requeue_at=None, deployment_epoch=None):
    job.state = state
    job.error_code = error_code
    fields = ['state', 'error_code']
    if state not in (State.RUNNING, State.PAUSING, State.CANCELING):
        job.lease_until = job.heartbeat_at = None
        fields += ['lease_until', 'heartbeat_at']
        job.outbox.exclude(dispatch_status=DispatchState.CLOSED).update(dispatch_status=DispatchState.CLOSED)
    if state == State.CANCELED:
        job.items.filter(state=ItemState.PENDING).update(
            state=ItemState.CANCELED, terminal_reason='CANCELED_BY_REQUEST'
        )
    if state == State.QUEUED:
        job.generation += 1
        job.deployment_epoch = deployment_epoch if deployment_epoch is not None else max(job.deployment_epoch, epoch())
        fields += ['generation', 'deployment_epoch']
        outbox(job, **({'next_attempt_at': requeue_at} if requeue_at else {}))
    touch(job, *fields)
    audit(job, operation, member_id=member_id)


def submit(*, member, project, kind, title, key, items=None, config=None, source='manual', service_identity_id=None):
    """Persist a domain-authorized submission. Domain callers freeze and validate their task IDs before calling.

    Returns the same Job identity for a replay. HTTP domain callers storing an accepted response can
    use the replay record in their surrounding transaction.
    """
    try:
        return _submit(member, project, kind, title, key, items, config, source, service_identity_id)
    except OperationalError as exc:
        raise AccessError('PERSISTENCE_UNAVAILABLE', 'Job could not be persisted.', 503) from exc


@transaction.atomic
def _submit(member, project, kind, title, key, items, config, source, service_identity_id):
    if kind not in Kind.values or not title or len(title) > 255 or not source or len(source) > 32:
        raise ValidationError('Invalid job kind, title or source.')
    key = checked_key(key, required=True)
    items = {} if items is None else items
    config = {} if config is None else config
    org_id = member.organization_id
    if not Organization.objects.select_for_update().filter(pk=org_id).exists():
        raise PermissionDenied()
    project_id = project.pk if project is not None else None
    codes = permission_codes(live_member(org_id, member.pk))
    if not execution_codes(kind) <= codes:
        raise PermissionDenied()
    if (project is not None or kind == Kind.PRELABEL) and project_id is None:
        raise Http404()
    if not project_in_org(org_id, project_id, lock=True):
        raise Http404()
    fingerprint = [kind, project_id, title, source, sorted(items.items()), config]
    if service_identity_id is not None:
        if kind != Kind.PRELABEL or source != 'import_sync' or not service_identity_authorized(
            service_identity_id, project_id=project_id, member_id=member.pk
        ):
            raise PermissionDenied()
        fingerprint.append(service_identity_id)
    digest = request_hash(fingerprint)
    record, entry = replay_entry(member, f'submit:{kind}', key, digest)
    if record is not None:
        return record.job
    admission(
        kind,
        org_id=org_id,
        project_id=project_id,
        source=source,
        item_count=len(items),
    )
    job_id = uuid4()
    prefix = {Kind.PRELABEL: 'PL', Kind.DELIVERY: 'DL', Kind.MAINTENANCE: 'MT'}[kind]
    job = Job.objects.create(
        id=job_id,
        number=f'{prefix}-{job_id.hex.upper()}',
        org_id=org_id,
        project_id=project_id,
        actor_member=member,
        actor_origin='service' if service_identity_id is not None else 'human',
        service_identity_id=service_identity_id,
        capability=SUBMIT_CODES[kind],
        kind=kind,
        title=title,
        source=source,
        total=len(items),
        request_hash=digest,
        idempotency_key=key,
        config_snapshot=config,
        deployment_epoch=epoch(),
        phase='snapshot' if kind == Kind.DELIVERY else '',
        snapshot_status='not_captured' if kind == Kind.DELIVERY else '',
    )
    JobItem.objects.bulk_create(
        [JobItem(job=job, task_id=task_id, task_revision=revision) for task_id, revision in items.items()],
        batch_size=1000,
    )
    outbox(job)
    audit(job, 'submit', member_id=member.pk)
    IdempotencyRecord.objects.create(**entry, job=job)
    return job
