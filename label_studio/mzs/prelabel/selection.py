"""The four manual selection scopes (architecture §6.2.1) and the frozen task revisions.

Scopes are computed on the server from the project's tasks; client-side filters are never turned
into SQL. ``overwrite=false`` keeps the current prediction of the same model endpoint, so only tasks
without such a prediction are eligible; ``overwrite=true`` replaces that pointer and nothing else.
"""

from django.db.models import Exists, OuterRef
from tasks.models import Prediction, Task

from .models import PrelabelOutput

SCOPES = ('unlabeled_without_prediction', 'selected', 'unlabeled', 'all')
LIMITED = ('unlabeled_without_prediction', 'unlabeled')


def has_prediction():
    return Exists(Prediction.objects.filter(task_id=OuterRef('pk')))


def has_output(model_endpoint_id):
    return Exists(PrelabelOutput.objects.filter(task_id=OuterRef('pk'), model_endpoint_id=model_endpoint_id))


def scoped(project, scope, task_ids=None):
    queryset = Task.objects.filter(project_id=project.pk)
    if scope == 'selected':
        return queryset.filter(id__in=task_ids)
    if scope in LIMITED:
        queryset = queryset.filter(is_labeled=False)
    if scope == 'unlabeled_without_prediction':
        queryset = queryset.annotate(_predicted=has_prediction()).filter(_predicted=False)
    return queryset


def eligible(project, *, scope, task_ids=None, overwrite=False, model_endpoint_id):
    """Task IDs of ``scope`` that a run would process now, in ascending ID order."""
    queryset = scoped(project, scope, task_ids)
    if not overwrite:
        queryset = queryset.exclude(has_output(model_endpoint_id))
    return queryset.order_by('id')


def skip_reason(task, *, scope, overwrite, model_endpoint_id):
    """Why ``task`` is no longer eligible, or ``None`` when it still is. Mirrors :func:`eligible`."""
    if scope in LIMITED and task.is_labeled:
        return 'NO_LONGER_ELIGIBLE'
    if scope == 'unlabeled_without_prediction' and Prediction.objects.filter(task_id=task.pk).exists():
        return 'PREDICTION_EXISTS'
    if not overwrite and PrelabelOutput.objects.filter(task_id=task.pk, model_endpoint_id=model_endpoint_id).exists():
        return 'PREDICTION_EXISTS'
    return None


def preview_counts(project, *, scope, task_ids, overwrite, model_endpoint_id):
    base = Task.objects.filter(project_id=project.pk)
    unlabeled = base.filter(is_labeled=False)
    return {
        'total': base.count(),
        'unlabeled': unlabeled.count(),
        'unlabeled_without_prediction': unlabeled.annotate(_predicted=has_prediction())
        .filter(_predicted=False)
        .count(),
        'selected': len(task_ids or ()),
        'eligible': eligible(
            project,
            scope=scope,
            task_ids=task_ids,
            overwrite=overwrite,
            model_endpoint_id=model_endpoint_id,
        ).count(),
    }


def revisions(queryset):
    """Freeze ``Task.updated_at`` per task ID, the same revision the purge flow uses."""
    return {
        task_id: updated_at.isoformat()
        for task_id, updated_at in queryset.order_by('id').values_list('id', 'updated_at')
    }


def active_for_task(project_id, task_id, states):
    """Active prelabel jobs that already carry ``task_id`` (on_open coalescing)."""
    from mzs.jobs.models import Job

    return Job.objects.filter(
        project_id=project_id, kind='prelabel', state__in=states, items__task_id=task_id
    ).distinct()


__all__ = [
    'SCOPES',
    'active_for_task',
    'eligible',
    'has_output',
    'has_prediction',
    'preview_counts',
    'revisions',
    'scoped',
    'skip_reason',
]
