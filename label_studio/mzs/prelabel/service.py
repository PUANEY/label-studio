"""Prelabel orchestration shared by the API views, the import_sync hook and the on_open hook.

Every entry point follows the same order: maintenance latch → policy → runnable binding (B4 model
registry) → label schema → selection → frozen task revisions → :func:`mzs.jobs.service.submit`.
The B3 job is the only executor; nothing here calls the model.
"""

import hashlib
import logging

from django.conf import settings
from mzs.access.api_base import AccessError
from mzs.access.policy import effective_member, permission_codes
from mzs.jobs.service import submit
from mzs.model_registry.services import ModelUnavailable, runnable_binding
from mzs.project_ops.maintenance import require_open
from mzs.project_ops.models import PrelabelPolicy
from projects.models import Project
from rest_framework.exceptions import ValidationError
from tasks.models import Task

from .media import input_revision
from .models import PrelabelOutput
from .schema import IMAGE_OBJECTS, compile_schema
from .selection import active_for_task, eligible, revisions

logger = logging.getLogger(__name__)
ACTIVE = ('queued', 'running', 'pausing', 'paused')
SUBMIT_CODES = {'prelabel.run', 'projects.view'}


def item_limit():
    return int(getattr(settings, 'MZS_JOB_MAX_ITEMS', 10000))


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


def _accept(member, project, *, key, title, source, config, queryset):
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
    if key is None:
        # Hook path: a deterministic key lets a redelivered open reuse the same job.
        key = f'on-open:{project.pk}:{task.pk}:{task.updated_at.isoformat()}'
    if reason == 'on_open':
        policy = policy_of(project)
        if policy is None or not policy.enabled or policy.trigger != 'on_open':
            raise AccessError('PRELABEL_DISABLED', 'Prelabeling on task open is disabled for this project.')
        # The same input was already labeled by this model: reuse that job instead of inferring again.
        current = PrelabelOutput.objects.filter(
            task_id=task.pk,
            model_endpoint_id=runnable(project, 'interactive').model_id,
            input_revision=input_revision(task),
        ).first()
        if current is not None and current.job_item is not None:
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


def schedule_import_sync(project_id, task_ids, *, user=None):
    """import_sync trigger: queue prelabeling for tasks whose creation just committed.

    Called after the native import, reimport and storage-sync paths emit ``TASKS_CREATED``. The
    submitting member is the importing user, or the organization's service user for background
    storage syncs; a member without ``prelabel.run`` never causes a run. Returns the job or ``None``.
    """
    ids = sorted({task_id for task_id in (task_ids or ()) if task_id})
    if not ids:
        return None
    project = Project.objects.filter(pk=project_id).select_related('organization').first()
    if project is None:
        return None
    actor = user or project.organization.created_by
    member = effective_member(actor)
    if member is None or not SUBMIT_CODES <= permission_codes(member):
        logger.info('mzs prelabel: import_sync skipped for project %s (no authorized actor)', project_id)
        return None
    policy = policy_of(project)
    if policy is None or not policy.enabled or policy.trigger != 'import_sync':
        return None
    try:
        _, bound, _, _, queryset = plan(project, scope='unlabeled_without_prediction', only=ids, overwrite=False)
        digest = hashlib.sha256(','.join(map(str, ids)).encode()).hexdigest()[:32]
        config = job_config(
            policy, bound, scope='unlabeled_without_prediction', overwrite=False, reason='import_sync', mode='batch'
        )
        return _accept(
            member,
            project,
            key=f'import-sync:{project_id}:{digest}',
            title=f'Prelabel {len(ids)} imported tasks in {project.title}',
            source='import_sync',
            config=config,
            queryset=queryset,
        )
    except (AccessError, ValidationError) as exc:
        # A batch job already active in the project, an unavailable model or nothing eligible:
        # the import itself succeeded, so only record why no run was queued.
        logger.info(
            'mzs prelabel: import_sync not queued for project %s (%s)', project_id, getattr(exc, 'code', 'ineligible')
        )
        return None


__all__ = [
    'ACTIVE',
    'accept_batch',
    'accept_single',
    'controls_for',
    'job_config',
    'plan',
    'policy_of',
    'runnable',
    'schedule_import_sync',
]
