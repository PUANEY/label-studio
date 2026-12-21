"""Task-row locking shared by editor entry points and prelabel publication."""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from organizations.models import Organization
from projects.models import Project
from rest_framework.generics import get_object_or_404
from tasks.models import Task, TaskLock


def lock_project_task(task_id, project_id, org_id):
    """Take the same organization and project locks as MZS publication and maintenance."""
    from mzs.project_ops.maintenance import locked_latch

    get_object_or_404(Organization.objects.select_for_update(), pk=org_id)
    project = get_object_or_404(Project, pk=project_id, organization_id=org_id)
    locked_latch(org_id, project)
    return lock_task(task_id, project_id)


def lock_task(task_id, project_id):
    return get_object_or_404(Task.objects.select_for_update(), pk=task_id, project_id=project_id)


def register_open(task, user):
    """Record an explicit editor open with the task row already locked.

    Explicit opens can edit alongside another user. The overlap limit applies to
    assignment through the label stream, whose next-task selector also sees these locks.
    """
    ttl = task.project.custom_task_lock_ttl or settings.TASK_LOCK_TTL
    expire_at = timezone.now() + timedelta(seconds=ttl)
    locks = TaskLock.objects.filter(task=task, user=user)
    if not locks.update(expire_at=expire_at):
        TaskLock.objects.create(task=task, user=user, expire_at=expire_at)
