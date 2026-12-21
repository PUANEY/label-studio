"""Native entry-point hooks (architecture §6.2): import_sync and on_open triggers.

The hooks are deliberately tiny and never raise into the host request: a failed prelabel
submission must not fail an import or a task GET.
"""

import logging

from django.db import transaction
from mzs.access.legacy import capable, enforced
from mzs.access.policy import effective_member
from mzs.project_ops.models import PrelabelPolicy

from .service import accept_single, record_import_event, schedule_import_sync

logger = logging.getLogger(__name__)


def managed(project):
    """True when MZS prelabeling is enabled for ``project`` (legacy prediction paths must yield)."""
    if not enforced():
        return False
    policy = PrelabelPolicy.objects.filter(project_id=project.pk).values_list('enabled', flat=True).first()
    return bool(policy)


def tasks_created(project, task_ids, *, user=None):
    """import_sync: queue prelabeling for tasks whose creation just committed.

    Call where native import, reimport and storage sync emit ``TASKS_CREATED``. The intent is first
    written to the durable ``import_sync`` event table inside the caller's transaction, so it commits
    with the tasks; the submission itself is deferred to commit, and whatever the fast path misses
    (a crashed worker, a batch job already active in the project) is recovered by
    ``mzs_dispatch_import_sync``.
    """
    ids = [task_id for task_id in (task_ids or ()) if task_id]
    if not ids or not enforced():
        return None
    try:
        event = record_import_event(project, ids, user=user)
    except Exception:  # noqa: BLE001 - never break the import that created the tasks
        logger.exception('mzs prelabel: import_sync event not recorded for project %s', project.pk)
        return None
    if event is None:
        return None

    def schedule():
        try:
            return schedule_import_sync(project.pk, ids, user=user, event_id=event.pk)
        except Exception:  # noqa: BLE001 - never break the import that created the tasks
            logger.exception('mzs prelabel: import_sync hook failed for project %s', project.pk)
            return None

    if transaction.get_connection().in_atomic_block:
        transaction.on_commit(schedule)
        return None
    return schedule()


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
