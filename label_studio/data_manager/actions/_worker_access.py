from types import SimpleNamespace

from mzs.access.legacy import require_project
from projects.models import Project
from rest_framework.exceptions import NotAuthenticated, NotFound, PermissionDenied
from users.models import User


def authorize_worker(project_id, organization_id, actor_id, *codes):
    """Resolve the queued actor and project against live authorization and tenant scope."""
    if organization_id is None or actor_id is None:
        raise PermissionDenied()
    actor = User.objects.filter(pk=actor_id, active_organization_id=organization_id, is_active=True).first()
    project = Project.objects.filter(pk=project_id, organization_id=organization_id).first()
    if actor is None or project is None:
        raise PermissionDenied()
    try:
        require_project(SimpleNamespace(user=actor), project_id, 'tasks.view', *codes)
    except (NotAuthenticated, NotFound) as exc:
        raise PermissionDenied() from exc
    return project
