"""B2 project maintenance latch and destructive purge execution.

Lock protocol (architecture §5.4): every purge transaction takes
``Organization`` → project latch (``ProjectProfile``) → ``Project`` → ``Task`` rows in ascending ID
order, and only then the ``Job`` fence inside :func:`mzs.jobs.worker.publish`.
"""

import hashlib
import json
import secrets
from datetime import timedelta

from core.current_request import CurrentContext
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from mzs.access.api_base import AccessError
from mzs.access.models import AccessAudit, OrganizationAccess
from mzs.jobs.models import ItemState, Job, State
from mzs.jobs.worker import finish, publish
from organizations.models import Organization
from projects.models import Project
from rest_framework.exceptions import APIException
from tasks.functions import touch_tasks_updated_at
from tasks.models import Annotation, AnnotationDraft, Prediction, Task

from .models import ProjectProfile, PurgeConfirmation

KINDS = ('tasks', 'annotations', 'predictions')
ACTIVE = ('queued', 'purging')
BUSY_JOB_STATES = (State.QUEUED, State.RUNNING, State.PAUSING, State.PAUSED, State.CANCELING)
SOURCE_FIELDS = ('id', 'parent_prediction_id', 'parent_prediction__model_version')
# A task whose live revision no longer matches the revision frozen at confirmation needs a new preview.
STALE_REASON = 'INPUT_REVISION_CHANGED'


class MaintenanceLocked(APIException):
    """Legacy-envelope 409 for native views that would write into a project under maintenance."""

    status_code = 409

    def __init__(self):
        super().__init__({'detail': 'Project maintenance is in progress.', 'code': 'MAINTENANCE_LOCKED'})


class _LostFence(Exception):
    """The job or its project latch moved on. Roll the current chunk back and stop."""


def purge_enabled():
    """Destructive execution stays disabled unless the rollout and the purge flag are both on."""
    return bool(
        getattr(settings, 'MZS_PROJECT_PURGES_ENABLED', False) and getattr(settings, 'MZS_ACCESS_ENFORCED', False)
    )


def chunk_size():
    return int(getattr(settings, 'MZS_PURGE_CHUNK_SIZE', 500))


def confirmation_ttl():
    return int(getattr(settings, 'MZS_PURGE_CONFIRMATION_TTL_SECONDS', 900))


def gate_active(project_id):
    return ProjectProfile.objects.filter(project_id=project_id, maintenance_state__in=ACTIVE).exists()


def require_writable(project_id):
    """Legacy views: refuse a mutating request while the project latch is held."""
    if project_id is not None and gate_active(project_id):
        raise MaintenanceLocked()


def lock_writable_project(project_id, org_id):
    """Native write boundary: organization → latch → project; keep locks through the mutation."""
    from rest_framework.exceptions import NotFound

    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError('A native project write must hold a transaction')
    if not Organization.objects.select_for_update().filter(pk=org_id).exists():
        raise NotFound()
    project = Project.objects.filter(pk=project_id, organization_id=org_id).first()
    if project is None:
        raise NotFound()
    profile = locked_latch(org_id, project)
    if profile.maintenance_state in ACTIVE:
        raise MaintenanceLocked()
    if not Project.objects.select_for_update().filter(pk=project_id, organization_id=org_id).exists():
        raise NotFound()


def require_open(project_id):
    """MZS views: refuse with the frozen error envelope."""
    if gate_active(project_id):
        raise AccessError('MAINTENANCE_LOCKED', 'Project maintenance is in progress.')


def locked_latch(org_id, project):
    """Organization is already locked by the caller. Take the project latch and return the profile.

    Preview and acceptance go through this same helper so the scope a confirmation freezes and the
    scope it is compared against are both computed under identical locks.
    """
    ProjectProfile.objects.get_or_create(project=project)
    return ProjectProfile.objects.select_for_update().get(project=project)


def _item_scope(items, *, lock=False):
    """Fingerprint each task and all of its child IDs/revisions; no unbounded job-item payload."""
    children = {task_id: [] for task_id in items}
    counts = {'tasks': len(items)}
    for key, model in (('annotations', Annotation), ('predictions', Prediction), ('drafts', AnnotationDraft)):
        rows = model.objects.filter(task_id__in=items).order_by('pk')
        if lock:
            rows = rows.select_for_update()
        count = 0
        for task_id, pk, updated_at in rows.values_list('task_id', 'pk', 'updated_at'):
            children[task_id].append((key, pk, updated_at))
            count += 1
        counts[key] = count
    revisions = {
        task_id: hashlib.sha256(
            json.dumps([revision, children[task_id]], separators=(',', ':'), default=str).encode()
        ).hexdigest()
        for task_id, revision in items.items()
    }
    return revisions, counts


def purge_scope(project_id, kind):
    """Frozen purge scope of one kind: affected tasks with their revisions, row counts and a digest.

    ``items`` is exactly what acceptance freezes into job items. Child identities and revisions
    also participate in the digest, including drafts that do not touch ``Task.updated_at``.
    """
    if kind == 'tasks':
        rows = Task.objects.filter(project_id=project_id).order_by('id').values_list('id', 'updated_at')
    elif kind == 'annotations':
        rows = (
            Annotation.objects.filter(project_id=project_id)
            .order_by('task_id')
            .values_list('task_id', 'task__updated_at')
            .distinct()
        )
    else:
        rows = (
            Prediction.objects.filter(project_id=project_id)
            .order_by('task_id')
            .values_list('task_id', 'task__updated_at')
            .distinct()
        )
    items = {
        task_id: updated_at.isoformat() if updated_at is not None else None
        for task_id, updated_at in rows
    }
    items, children = _item_scope(items)
    counts = {kind: children[kind]}
    digest = hashlib.sha256(
        json.dumps([kind, sorted(items.items()), children], sort_keys=True, separators=(',', ':')).encode()
    ).hexdigest()
    return {'items': items, 'counts': counts, 'children': children, 'digest': digest}


def issue_confirmation(*, organization_id, actor, project, kind, project_version, counts, scope_digest=''):
    token = secrets.token_urlsafe(32)
    confirmation = PurgeConfirmation.objects.create(
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        organization_id=organization_id,
        actor=actor,
        project=project,
        kind=kind,
        project_version=project_version,
        counts=counts,
        scope_digest=scope_digest,
        expires_at=timezone.now() + timedelta(seconds=confirmation_ttl()),
    )
    return token, confirmation


def consume_confirmation(*, token, organization_id, actor_id, project_id):
    """Validate a preview token under the caller's project latch. Call inside an atomic block."""
    if not isinstance(token, str) or not token:
        raise AccessError('PURGE_CONFIRMATION_INVALID', 'Preview the purge again.')
    confirmation = (
        PurgeConfirmation.objects.select_for_update()
        .filter(
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            organization_id=organization_id,
            actor_id=actor_id,
            project_id=project_id,
            consumed_at__isnull=True,
        )
        .first()
    )
    if confirmation is None or confirmation.expires_at <= timezone.now():
        raise AccessError('PURGE_CONFIRMATION_INVALID', 'Preview the purge again.')
    return confirmation


def _audit(project, actor_id, action, before, after=None):
    access, _ = OrganizationAccess.objects.get_or_create(organization_id=project.organization_id)
    AccessAudit.objects.create(
        organization_id=project.organization_id,
        actor_id=actor_id,
        action=action,
        object_id=project.pk,
        before=before,
        after=after,
        access_version=access.version,
    )


def _locked_project(org_id, project_id, lease):
    if not Organization.objects.select_for_update().filter(pk=org_id).exists():
        raise _LostFence
    profile = ProjectProfile.objects.select_for_update().filter(project_id=project_id).first()
    if (
        profile is None
        or profile.maintenance_state not in ACTIVE
        or str(profile.maintenance_job_id) != str(lease.job_id)
    ):
        raise _LostFence
    project = Project.objects.select_for_update().filter(pk=project_id, organization_id=org_id).first()
    if project is None:
        raise _LostFence
    return profile, project


def _delete(project, kind, task_ids, actor_id):
    if not task_ids:
        return
    before = {'kind': kind, 'task_ids': task_ids}
    if kind == 'tasks':
        before['tasks'] = len(task_ids)
        _audit(project, actor_id, 'project.purge.tasks', before)
        Task.delete_tasks_without_signals(Task.objects.filter(project_id=project.pk, id__in=task_ids))
        return
    if kind == 'predictions':
        # Detaching parent_prediction would erase the machine source, so record it first.
        sources = list(
            Annotation.objects.filter(task_id__in=task_ids, parent_prediction__isnull=False).values_list(
                *SOURCE_FIELDS
            )
        )
        before['predictions'] = Prediction.objects.filter(project_id=project.pk, task_id__in=task_ids).count()
        before['annotations_from_predictions'] = [list(row) for row in sources]
        _audit(project, actor_id, 'project.purge.predictions', before)
        touch_tasks_updated_at(task_ids)
        Prediction.objects.filter(project_id=project.pk, task_id__in=task_ids).delete()
    else:
        before['annotations'] = Annotation.objects.filter(project_id=project.pk, task_id__in=task_ids).count()
        _audit(project, actor_id, 'project.purge.annotations', before)
        Annotation.objects.filter(project_id=project.pk, task_id__in=task_ids).delete()
        AnnotationDraft.objects.filter(task_id__in=task_ids).delete()
    # Final statistics for the touched tasks, recomputed inside this transaction.
    project.update_tasks_counters_and_is_labeled(task_ids, run_sync=True)


def _locked_tasks(project_id, task_ids):
    """Lock the task rows in ascending ID order before the Job fence and return their live revisions."""
    return {
        task_id: updated_at.isoformat() if updated_at is not None else None
        for task_id, updated_at in (
            Task.objects.select_for_update()
            .filter(project_id=project_id, id__in=task_ids)
            .order_by('id')
            .values_list('id', 'updated_at')
        )
    }


@transaction.atomic
def _purge_chunk(lease, org_id, project_id, kind, task_ids, actor_id):
    profile, project = _locked_project(org_id, project_id, lease)
    live, _ = _item_scope(_locked_tasks(project_id, task_ids), lock=True)
    frozen = dict(lease.pending_items().filter(task_id__in=task_ids).values_list('task_id', 'task_revision'))
    # The fingerprint compares task and child row IDs/revisions under the same locks. Old jobs
    # with timestamp-only revisions fail closed too: the user must confirm a new preview.
    stale = {task_id for task_id, revision in live.items() if frozen.get(task_id) != revision}
    fresh = [task_id for task_id in live if task_id not in stale]
    if profile.maintenance_state != 'purging':
        profile.maintenance_state = 'purging'
        profile.version += 1
        profile.save(update_fields=['maintenance_state', 'version'])
    if not publish(lease, irreversible=True, phase='purge'):
        raise _LostFence
    previous = CurrentContext.get('bulk_annotation_delete_in_progress')
    CurrentContext.set('bulk_annotation_delete_in_progress', True)
    try:
        _delete(project, kind, fresh, actor_id)
    finally:
        CurrentContext.set('bulk_annotation_delete_in_progress', previous)
    for task_id in task_ids:
        if task_id in stale:
            outcome, reason = ItemState.FAILED, STALE_REASON
        elif task_id in live:
            outcome, reason = ItemState.SUCCEEDED, ''
        else:
            outcome, reason = ItemState.SKIPPED, 'NO_LONGER_ELIGIBLE'
        if not publish(lease, item_id=task_id, outcome=outcome, reason=reason):
            raise _LostFence


@transaction.atomic
def _finalize(lease, org_id, project_id, kind):
    profile, project = _locked_project(org_id, project_id, lease)
    if kind in ('tasks', 'annotations'):
        # A stale item is intentionally retained. Rebuild from the live project instead of
        # clearing the cache, otherwise the successful partial purge erases summary data for
        # tasks/annotations that still exist and need a new confirmation.
        from projects.functions.utils import recalculate_created_annotations_and_labels_from_scratch

        recalculate_created_annotations_and_labels_from_scratch(project, project.summary, project.organization_id)
    profile.maintenance_state = ''
    profile.maintenance_job = None
    profile.version += 1
    profile.save(update_fields=['maintenance_state', 'maintenance_job', 'version'])
    # The latch is released in the same transaction that completes the job, so an irreversible
    # failure (which rolls this back) keeps the project gated.
    if not publish(lease, result_ref={'type': 'project', 'id': project_id}, complete=True):
        raise _LostFence


def run(lease):
    """B3 maintenance handler.

    Each delivery walks the items that are still pending, so a redelivery or a retry resumes after the last
    committed chunk and never repeats it. Every chunk rechecks the frozen task revision under the project
    latch and task row locks before it deletes anything.
    """
    job = (
        Job.objects.filter(pk=lease.job_id)
        .values('org_id', 'project_id', 'config_snapshot', 'actor_member__user_id')
        .first()
    )
    if job is None:
        return
    if not purge_enabled():
        finish(lease, error_code='PURGE_DISABLED')
        return
    config = job['config_snapshot'] or {}
    kind, task_ids = config.get('kind'), config.get('task_ids') or []
    if kind not in KINDS or job['project_id'] is None or not isinstance(task_ids, list):
        finish(lease, error_code='INVALID_PURGE_SNAPSHOT')
        return
    task_ids = list(lease.pending_items().values_list('task_id', flat=True))
    size = chunk_size()
    for index in range(0, len(task_ids), size):
        try:
            _purge_chunk(
                lease, job['org_id'], job['project_id'], kind, task_ids[index : index + size], job['actor_member__user_id']
            )
        except _LostFence:
            return
    try:
        _finalize(lease, job['org_id'], job['project_id'], kind)
    except _LostFence:
        return
