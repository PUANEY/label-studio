"""Native entry-point hooks (architecture §6.2): import_sync and on_open triggers.

The on-open hook is best effort. Import intents commit atomically with their tasks,
and consumers can recover them if the post-commit wake fails.
"""

import logging

import django_rq
from django.db import transaction
from mzs.access.legacy import capable, enforced
from mzs.access.policy import effective_member
from mzs.jobs.service import item_limit
from mzs.project_ops.models import PrelabelPolicy

from .service import accept_single, drain_import_events, record_import_event

logger = logging.getLogger(__name__)


def managed(project):
    """True when MZS prelabeling is enabled for ``project`` (legacy prediction paths must yield)."""
    if not enforced():
        return False
    policy = PrelabelPolicy.objects.filter(project_id=project.pk).values_list('enabled', flat=True).first()
    return bool(policy)


def tasks_created(project, task_ids, *, user=None):
    """Persist bounded import intents inside the transaction that creates the tasks."""
    ids = sorted({task_id for task_id in (task_ids or ()) if task_id})
    if not ids or not enforced():
        return
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError('Import intents must be recorded in the task creation transaction')

    limit = item_limit()
    if limit < 1:
        raise ValueError('MZS_JOB_MAX_ITEMS must be positive')
    recorded = False
    for start in range(0, len(ids), limit):
        if record_import_event(project, ids[start : start + limit], user=user) is not None:
            recorded = True
    if recorded:
        transaction.on_commit(lambda: wake_import_consumer(project.pk), robust=True)


def wake_import_consumer(project_id):
    """Wake the asynchronous consumer. The recovery poller also drains pending rows."""
    queue = django_rq.get_queue('low', is_async=True, commit_mode='auto')
    queue.enqueue(drain_import_events, project_id=project_id, result_ttl=0)


def task_opened(request, project, task):
    """on_open: hand the legacy GET prediction path over to the interactive queue.

    The editor enters without waiting; predictions appear once the job publishes. Only a caller
    allowed to run prelabeling may cause the side effect; anyone else gets a pure read.
    """
    if not enforced() or not all(
        capable(request, code, project.pk) for code in ('prelabel.run', 'predictions.manage')
    ):
        return None
    if task.predictions.all() or task.is_labeled:
        return None
    member = effective_member(request.user)
    if member is None:
        return None
    try:
        return accept_single(member, project, task, reason='on_open')
    except Exception as exc:  # noqa: BLE001 - the task GET must never fail because of prelabeling
        logger.info('mzs prelabel: on_open not queued for task %s (%s)', task.pk, type(exc).__name__)
        return None


__all__ = ['managed', 'task_opened', 'tasks_created']
