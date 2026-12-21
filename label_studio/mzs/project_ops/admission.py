"""Shared read-only admission checks for job submissions and retries.

The purge acceptance (B2) and the job retry action (B3) ask the same questions about a project:
is destructive execution still enabled, does the maintenance latch still belong to this job, and is
another job already active in the project. Both paths therefore use the checks in this module.

The checks are read-only. The caller owns the transaction and the locks: the acceptance path holds
the organization lock and the project latch, the retry path holds the organization lock and the job
row. Nothing here writes, so the module can be consulted from the jobs package without creating a
write path in the project scope.
"""

from mzs.access.api_base import AccessError
from mzs.jobs.models import Job
from rest_framework.exceptions import PermissionDenied

from .maintenance import ACTIVE, BUSY_JOB_STATES, purge_enabled
from .models import ProjectProfile


def purge_admission(project_id, *, job_id=None, profile=None):
    """Admission for a purge run.

    ``job_id=None`` asks whether a *new* purge may be accepted in this project. A job id asks
    whether that *existing* purge job may run again: its own latch must still be held by it, so a
    latch that was cleared after the job went terminal, or a latch that now belongs to another job,
    refuses the run instead of queueing a worker that can only fail.

    Raises ``PermissionDenied`` when destructive execution is disabled and ``AccessError`` with the
    frozen envelope when the project cannot take the run right now.
    """
    if not purge_enabled():
        raise PermissionDenied()
    if profile is None:
        profile = ProjectProfile.objects.filter(project_id=project_id).first()
    if job_id is None:
        if profile is not None and profile.maintenance_state in ACTIVE:
            raise AccessError('MAINTENANCE_LOCKED', 'Project maintenance is in progress.')
    elif (
        profile is None
        or profile.maintenance_state not in ACTIVE
        or str(profile.maintenance_job_id) != str(job_id)
    ):
        raise AccessError(
            'MAINTENANCE_LATCH_LOST',
            'The maintenance latch of this job is no longer held. Start a new purge instead.',
        )
    busy = Job.objects.filter(project_id=project_id, state__in=BUSY_JOB_STATES)
    if job_id is not None:
        busy = busy.exclude(pk=job_id)
    if busy.exists():
        raise AccessError('MAINTENANCE_LOCKED', 'Another job is still active in this project.')
