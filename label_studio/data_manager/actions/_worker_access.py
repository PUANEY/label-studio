from functools import wraps
from types import SimpleNamespace

from django.db import transaction
from mzs.access.legacy import enforced, require_project
from projects.models import Project
from rest_framework.exceptions import NotAuthenticated, NotFound, PermissionDenied
from users.models import User


def transactional_worker_write(worker):
    @wraps(worker)
    def run(*args, **kwargs):
        if not enforced():
            return worker(*args, **kwargs)
        with transaction.atomic():
            return worker(*args, **kwargs)

    return run


def authorize_worker(project_id, organization_id, actor_id, *codes):
    """Resolve the queued actor and project against live authorization and tenant scope."""
    if organization_id is None or actor_id is None:
        raise PermissionDenied()
    actor = User.objects.filter(pk=actor_id, active_organization_id=organization_id, is_active=True).first()
    project = Project.objects.filter(pk=project_id, organization_id=organization_id).first()
    if actor is None or project is None:
        raise PermissionDenied()
    try:
        require_project(SimpleNamespace(user=actor, _mzs_native_write=True), project_id, 'tasks.view', *codes)
    except (NotAuthenticated, NotFound) as exc:
        raise PermissionDenied() from exc
    return project
