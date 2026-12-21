"""Prelabel orchestration shared by the API views, the import_sync hook and the on_open hook.

Every entry point follows the same order: maintenance latch → policy → runnable binding (B4 model
registry) → label schema → selection → frozen task revisions → :func:`mzs.jobs.service.submit`.
The B3 job is the only executor; nothing here calls the model.
"""

import hashlib
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from mzs.access.api_base import AccessError
from mzs.access.legacy import enforced
from mzs.access.policy import effective_member, permission_codes
from mzs.jobs.models import Job, Kind
from mzs.jobs.service import ACTIVE_STATES, execution_codes, item_limit, live_member, submit
from mzs.model_registry.services import ModelUnavailable, runnable_binding
from mzs.project_ops.maintenance import require_open
from mzs.project_ops.models import PrelabelPolicy
from organizations.models import Organization
from projects.models import Project
from rest_framework.exceptions import PermissionDenied, ValidationError
from tasks.models import Task

from .media import InputError, input_revision, item_inputs
from .models import ImportSyncEvent, PrelabelOutput, PrelabelServiceIdentity
from .schema import IMAGE_OBJECTS, compile_schema
from .selection import active_for_task, eligible, revisions

logger = logging.getLogger(__name__)
ACTIVE = ('queued', 'running', 'pausing', 'paused')
SUBMIT_CODES = execution_codes(Kind.PRELABEL)
IMPORT_SCOPE = 'unlabeled_without_prediction'
PENDING, QUEUED, CLOSED = ImportSyncEvent.State.PENDING, ImportSyncEvent.State.QUEUED, ImportSyncEvent.State.CLOSED


def policy_of(project):
    return PrelabelPolicy.objects.filter(project_id=project.pk).first()


def runnable(project, mode):
    try:
        return runnable_binding(project, mode=mode)
    except ModelUnavailable as exc:
        raise AccessError(exc.code, exc.message, 422 if exc.code == 'INCOMPATIBLE_CONFIG' else 409) from exc


def controls_for(bound, project):
    """The image controls this model may fill, or 422 ``INCOMPATIBLE_CONFIG`` when there is none."""
    try:
        schema = compile_schema(project)
    except ValidationError as exc:
        raise AccessError('INCOMPATIBLE_CONFIG', 'The project label config cannot be parsed.', 422) from exc
    controls = tuple(
        control
        for control in schema.output_controls((bound.capabilities or {}).get('control_types'))
        if control.object_type in IMAGE_OBJECTS and control.data_key
    )
    if not controls:
        raise AccessError('INCOMPATIBLE_CONFIG', 'The bound model fills no image control of this project.', 422)
    return schema, controls


def checked_selection(project, scope, task_ids):
    """Server-side validation of a selection; ``selected`` only accepts explicit, existing project IDs."""
    if scope == 'selected':
        ids = sorted(set(task_ids or ()))
        if not ids:
            raise ValidationError({'task_ids': 'Select at least one task.'})
        if len(ids) > item_limit():
            raise ValidationError({'task_ids': f'Select at most {item_limit()} tasks.'})
        known = set(Task.objects.filter(project_id=project.pk, id__in=ids).values_list('id', flat=True))
        if known != set(ids):
            raise ValidationError({'task_ids': 'Every task ID must belong to this project.'})
        return ids
    if task_ids:
        raise ValidationError({'task_ids': 'task_ids is only accepted with scope=selected.'})
    return None


def plan(project, *, scope, task_ids=None, overwrite=False, mode='batch', only=None):
    """Authorize the run against live project state and return what may be processed now.

    ``task_ids`` is the caller's ``selected`` scope; ``only`` is a server-side restriction to
    known task IDs (one task, or the tasks an import just created) applied on top of ``scope``.
    """
    require_open(project.pk)
    policy = policy_of(project)
    if policy is None or not policy.enabled:
        raise AccessError('PRELABEL_DISABLED', 'Prelabeling is disabled for this project.')
    bound = runnable(project, mode)
    schema, controls = controls_for(bound, project)
    ids = checked_selection(project, scope, task_ids)
    queryset = eligible(
        project,
        scope=scope,
        task_ids=ids if ids is not None else only,
        overwrite=overwrite,
        model_endpoint_id=bound.model_id,
    )
    if only is not None:
        # ``eligible`` only narrows the ``selected`` scope, so the server-side restriction has to be
        # applied here: an import shard or a single opened task must never widen to the whole scope.
        queryset = queryset.filter(id__in=only)
    return policy, bound, schema, controls, queryset


def job_config(policy, bound, *, scope, overwrite, reason, mode):
    """Frozen description of the run; the worker re-checks each part at its checkpoints."""
    return {
        'scope': scope,
        'overwrite': bool(overwrite),
        'reason': reason,
        'mode': mode,
        'policy_version': policy.version,
        'display_threshold': policy.display_threshold,
        'binding': {
            'model_id': bound.model_id,
            'binding_version': bound.binding_version,
            'model_key': bound.model_key,
            'model_version': bound.model_version,
            'config_digest': bound.config_digest,
            'endpoint_revision': bound.endpoint_revision,
            'label_map': dict(bound.label_map or {}),
        },
    }


def _accept(member, project, *, key, title, source, config, queryset, service_identity_id=None):
    ids = list(queryset.values_list('id', flat=True)[: item_limit() + 1])
    if len(ids) > item_limit():
        raise AccessError('RATE_LIMITED', 'Job item limit exceeded.', 429)
    if not ids:
        raise ValidationError({'scope': 'No tasks are eligible for this selection.'})
    items = revisions(Task.objects.filter(id__in=ids))
    return submit(
        member=member,
        project=project,
        kind='prelabel',
        title=title[:255],
        key=key,
        items=items,
        config=config,
        source=source,
        service_identity_id=service_identity_id,
    )


def accept_batch(member, project, *, key, scope, task_ids, overwrite, policy_version):
    policy, bound, _, _, queryset = plan(project, scope=scope, task_ids=task_ids, overwrite=overwrite)
    if policy.version != policy_version:
        raise AccessError('POLICY_VERSION_CHANGED', 'Preview the selection again before submitting.')
    config = job_config(policy, bound, scope=scope, overwrite=overwrite, reason='manual', mode='batch')
    title = f'Prelabel {scope} tasks in {project.title}'
    return _accept(member, project, key=key, title=title, source='manual', config=config, queryset=queryset)


def accept_single(member, project, task, *, reason, key=None):
    """Explicit single-task AI (``manual``) or the editor's on_open request (``interactive`` queue)."""
    if authorized_submitter(project, actor_id=member.pk) is None:
        raise PermissionDenied()
    if task.project_id != project.pk:
        raise Http404()
    if key is None:
        # Hook path: a deterministic key lets a redelivered open reuse the same job.
        key = f'on-open:{project.pk}:{task.pk}:{task.updated_at.isoformat()}'
    if reason == 'on_open':
        policy = policy_of(project)
        if policy is None or not policy.enabled or policy.trigger != 'on_open':
            raise AccessError('PRELABEL_DISABLED', 'Prelabeling on task open is disabled for this project.')
        # The same input was already labeled by this model: reuse that job instead of inferring again.
        bound = runnable(project, 'interactive')
        current = (
            PrelabelOutput.objects.filter(task_id=task.pk, model_endpoint_id=bound.model_id, job_item__isnull=False)
            .select_related('job_item__job')
            .first()
        )
        if current is not None:
            _, controls = controls_for(bound, project)
            try:
                current_inputs = item_inputs(task, controls, project=project)
                revision = input_revision(task, current_inputs.payload)
            except InputError:
                pass
            else:
                if current.input_revision == revision:
                    return current.job_item.job
    # First request wins: an in-flight job for the same task and input revision is reused, whatever
    # entry point (manual AI, on_open) asked for it, so a task is never inferred twice at once.
    coalesced = (
        active_for_task(project.pk, task.pk, ACTIVE).filter(items__task_revision=task.updated_at.isoformat()).first()
    )
    if coalesced is not None:
        return coalesced
    if reason == 'on_open':
        scope, overwrite, mode = 'unlabeled_without_prediction', False, 'interactive'
    else:
        scope, overwrite, mode = 'selected', True, 'batch'
    restriction = {'only': [task.pk]} if reason == 'on_open' else {'task_ids': [task.pk]}
    policy, bound, _, _, queryset = plan(project, scope=scope, overwrite=overwrite, mode=mode, **restriction)
    if not queryset.exists():
        raise AccessError('INVALID_JOB_STATE', 'The task already has predictions or is already labeled.')
    config = job_config(policy, bound, scope=scope, overwrite=overwrite, reason=reason, mode=mode)
    source = 'on_open' if reason == 'on_open' else 'manual'
    return _accept(
        member,
        project,
        key=key,
        title=f'Prelabel task {task.pk} in {project.title}',
        source=source,
        config=config,
        queryset=queryset,
    )


def shard_digest(ids):
    return hashlib.sha256(','.join(map(str, ids)).encode()).hexdigest()[:32]


def batch_active(project):
    """True while a batch prelabel job occupies the project pool (the shared B3 admission rule)."""
    return (
        Job.objects.filter(project_id=project.pk, kind=Kind.PRELABEL, state__in=ACTIVE_STATES)
        .exclude(source='on_open')
        .exists()
    )


def service_identity(project):
    """Resolve the project service identity, with the same grants as a human submitter."""
    identity = (
        PrelabelServiceIdentity.objects.filter(
            project_id=project.pk,
            enabled=True,
            member__organization_id=project.organization_id,
            member__deleted_at__isnull=True,
            member__user__is_active=True,
        )
        .exclude(member__mzs_access__enabled=False)
        .order_by('created_at', 'pk')
        .select_related('member')
        .first()
    )
    if identity is not None and SUBMIT_CODES <= permission_codes(identity.member):
        return identity
    return None


def authorized_submitter(project, *, user=None, actor_id=None):
    """Resolve a human submitter without falling back to project service authority."""
    if actor_id is not None:
        member = live_member(project.organization_id, actor_id)
        return member if member is not None and SUBMIT_CODES <= permission_codes(member) else None
    if user is not None:
        actor = effective_member(user)
        if actor is None or actor.organization_id != project.organization_id:
            return None
        return authorized_submitter(project, actor_id=actor.pk)
    return None


def _submit_shard(member, project, policy, ids, digest, *, service_identity_id=None):
    _, bound, _, _, queryset = plan(project, scope=IMPORT_SCOPE, only=ids, overwrite=False)
    config = job_config(policy, bound, scope=IMPORT_SCOPE, overwrite=False, reason='import_sync', mode='batch')
    return _accept(
        member,
        project,
        key=f'import-sync:{project.pk}:{digest}',
        title=f'Prelabel {len(ids)} imported tasks in {project.title}',
        source='import_sync',
        config=config,
        queryset=queryset,
        service_identity_id=service_identity_id,
    )


def record_import_event(project, task_ids, *, user=None):
    """Persist the durable ``import_sync`` intent of a committed shard; returns the row or ``None``.

    Called inside the import transaction, so the intent commits with the tasks it describes. Only a
    project whose policy asks for ``import_sync`` produces a row.
    """
    ids = sorted({task_id for task_id in (task_ids or ()) if task_id})
    if not ids:
        return None
    policy = policy_of(project)
    if policy is None or not policy.enabled or policy.trigger != 'import_sync':
        return None
    actor = effective_member(user) if user is not None else None
    if actor is not None and actor.organization_id != project.organization_id:
        actor = None
    defaults = {
        'task_ids': ids,
        'actor': actor,
        'is_background': user is None,
        'state': PENDING,
        'reason': '',
        'job': None,
        'attempts': 0,
        'next_attempt_at': timezone.now(),
    }
    event, _ = ImportSyncEvent.objects.get_or_create(
        project_id=project.pk, digest=shard_digest(ids), defaults=defaults
    )
    return event


def event_backoff(attempts):
    return min(300, 5 * 2 ** min(attempts, 6))


def event_attempt_limit():
    return int(getattr(settings, 'MZS_PRELABEL_IMPORT_EVENT_MAX_ATTEMPTS', 20))


def _finish(event, state, reason='', job=None, *, defer_seconds=0):
    now = timezone.now()
    ImportSyncEvent.objects.filter(pk=event.pk).update(
        state=state,
        reason=reason,
        job=job,
        attempts=event.attempts + 1,
        next_attempt_at=now + timedelta(seconds=defer_seconds),
        updated_at=now,
    )
    return {'state': state, 'reason': reason, 'job': job}


@transaction.atomic
def _run_event(event_id):
    project_ref = ImportSyncEvent.objects.filter(pk=event_id, state=PENDING).values_list(
        'project_id', 'project__organization_id'
    ).first()
    if project_ref is None:
        return {'state': None, 'reason': 'NOT_PENDING', 'job': None}
    project_id, org_id = project_ref
    if not Organization.objects.select_for_update().filter(pk=org_id).exists():
        return {'state': None, 'reason': 'PROJECT_GONE', 'job': None}
    project = Project.objects.select_for_update().filter(pk=project_id, organization_id=org_id).first()
    event = (
        ImportSyncEvent.objects.select_for_update(skip_locked=True)
        .filter(pk=event_id, project_id=project_id, state=PENDING)
        .first()
    )
    if event is None:
        return {'state': None, 'reason': 'NOT_PENDING', 'job': None}
    if project is None:
        return _finish(event, CLOSED, 'PROJECT_GONE')
    if not enforced():
        return _finish(event, CLOSED, 'ACCESS_NOT_ENFORCED')
    policy = policy_of(project)
    if policy is None or not policy.enabled or policy.trigger != 'import_sync':
        return _finish(event, CLOSED, 'POLICY_DISABLED')
    if event.is_background:
        identity = service_identity(project) if event.actor_id is None else None
        member = identity.member if identity is not None else None
    else:
        identity = None
        member = authorized_submitter(project, actor_id=event.actor_id)
    if member is None:
        reason = 'SERVICE_IDENTITY_UNAVAILABLE' if event.is_background else 'ACTOR_UNAUTHORIZED'
        return _finish(event, CLOSED, reason)
    # A batch job already active in the project is transient: keep the intent pending and recover it.
    if batch_active(project):
        return _finish(event, PENDING, 'BATCH_ACTIVE', defer_seconds=event_backoff(event.attempts))
    try:
        job = _submit_shard(
            member,
            project,
            policy,
            event.task_ids,
            event.digest,
            service_identity_id=identity.pk if identity else None,
        )
    except AccessError as exc:
        code = exc.get_codes()
        if code == 'RATE_LIMITED' and batch_active(project):
            code = 'BATCH_ACTIVE'
        if code in ('BATCH_ACTIVE', 'MAINTENANCE_LOCKED', 'PERSISTENCE_UNAVAILABLE'):
            return _finish(event, PENDING, code, defer_seconds=event_backoff(event.attempts))
        return _finish(event, CLOSED, code)
    except ValidationError:
        return _finish(event, CLOSED, 'INELIGIBLE')
    except PermissionDenied:
        return _finish(event, CLOSED, 'ACTOR_UNAUTHORIZED')
    except Http404:
        return _finish(event, CLOSED, 'PROJECT_GONE')
    return _finish(event, QUEUED, '', job=job)


def _defer_failed(event_id):
    event = ImportSyncEvent.objects.filter(pk=event_id, state=PENDING).first()
    if event is None:
        return {'state': None, 'reason': 'NOT_PENDING', 'job': None}
    if event.attempts + 1 >= event_attempt_limit():
        return _finish(event, CLOSED, 'ATTEMPTS_EXHAUSTED')
    return _finish(event, PENDING, 'RETRYABLE_ERROR', defer_seconds=event_backoff(event.attempts))


def attempt_event(event_id):
    """Run one durable event; returns ``{'state', 'reason', 'job'}`` and never raises."""
    try:
        outcome = _run_event(event_id)
    except Exception:  # noqa: BLE001 - a drain must survive one broken event
        logger.exception('mzs prelabel: import_sync event %s failed', event_id)
        outcome = _defer_failed(event_id)
    if outcome['reason']:
        logger.info('mzs prelabel: import_sync event %s -> %s (%s)', event_id, outcome['state'], outcome['reason'])
    return outcome


def process_import_event(event_id):
    """Attempt one durable event and return the queued job, if any."""
    return attempt_event(event_id)['job']


def drain_import_events(limit=50, *, project_id=None):
    """Recover due pending events; returns how many were queued, deferred and closed."""
    due = ImportSyncEvent.objects.filter(state=PENDING, next_attempt_at__lte=timezone.now())
    if project_id is not None:
        due = due.filter(project_id=project_id)
    counts = {'queued': 0, 'deferred': 0, 'closed': 0}
    for event_id in list(due.order_by('next_attempt_at', 'id').values_list('pk', flat=True)[:limit]):
        outcome = attempt_event(event_id)
        if outcome['state'] == QUEUED:
            counts['queued'] += 1
        elif outcome['state'] == PENDING:
            counts['deferred'] += 1
        elif outcome['state'] == CLOSED:
            counts['closed'] += 1
    return counts


def schedule_import_sync(project_id, task_ids, *, user=None, event_id=None):
    """import_sync trigger: queue prelabeling for tasks whose creation just committed.

    Called after the native import, reimport and storage-sync paths emit ``TASKS_CREATED``. With
    ``event_id`` the durable row recorded inside the import transaction is processed; without one the
    shard is attempted directly. An authenticated importing member must have ``prelabel.run``;
    actorless background syncs need a project-scoped service identity, and are otherwise skipped.
    """
    if event_id is not None:
        return process_import_event(event_id)
    ids = sorted({task_id for task_id in (task_ids or ()) if task_id})
    if not ids:
        return None
    project = Project.objects.filter(pk=project_id).first()
    if project is None:
        return None
    identity = service_identity(project) if user is None else None
    member = identity.member if identity is not None else authorized_submitter(project, user=user)
    if member is None:
        logger.info('mzs prelabel: import_sync skipped for project %s (no authorized actor)', project_id)
        return None
    policy = policy_of(project)
    if policy is None or not policy.enabled or policy.trigger != 'import_sync':
        return None
    try:
        return _submit_shard(
            member, project, policy, ids, shard_digest(ids), service_identity_id=identity.pk if identity else None
        )
    except (AccessError, ValidationError, PermissionDenied) as exc:
        # A batch job already active in the project, an unavailable model or nothing eligible:
        # the import itself succeeded, so only record why no run was queued.
        logger.info(
            'mzs prelabel: import_sync not queued for project %s (%s)', project_id, getattr(exc, 'code', 'ineligible')
        )
        return None


__all__ = [
    'ACTIVE',
    'IMPORT_SCOPE',
    'accept_batch',
    'accept_single',
    'attempt_event',
    'authorized_submitter',
    'batch_active',
    'controls_for',
    'drain_import_events',
    'job_config',
    'plan',
    'policy_of',
    'process_import_event',
    'record_import_event',
    'runnable',
    'schedule_import_sync',
    'service_identity',
]
