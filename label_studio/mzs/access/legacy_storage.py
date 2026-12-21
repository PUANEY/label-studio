from contextlib import contextmanager
from types import SimpleNamespace

from django.conf import settings
from django.db import transaction
from django.http import Http404
from rest_framework.exceptions import MethodNotAllowed, NotFound, PermissionDenied
from rest_framework.generics import get_object_or_404


def enforced():
    return getattr(settings, 'MZS_ACCESS_ENFORCED', False)


def require_access(request, *codes, project_id=None, allow_embed=False):
    if not enforced():
        return
    from mzs.access import policy

    user = request.user
    if not user.is_authenticated or not getattr(user, 'active_organization_id', None):
        raise PermissionDenied()
    embed_project_id = getattr(request, 'embed_project_id', None)
    if embed_project_id is not None:
        if not allow_embed or project_id is None:
            raise PermissionDenied()
        if str(project_id) != str(embed_project_id):
            raise NotFound()
    if project_id is not None:
        get_object_or_404(policy.visible_projects(user), pk=project_id)
    if not all(policy.has_capability(user, code, project_id=project_id) for code in codes):
        raise PermissionDenied()


def require_worker_access(actor_id, organization_id, project_id, *codes):
    if not enforced():
        return
    from users.models import User

    user = User.objects.filter(pk=actor_id, active_organization_id=organization_id).first()
    if user is None or organization_id is None or project_id is None:
        raise PermissionDenied()
    try:
        require_access(SimpleNamespace(user=user), *codes, project_id=project_id)
    except Http404 as exc:
        raise PermissionDenied() from exc


@contextmanager
def worker_project_write(actor_id, organization_id, project_id, *codes):
    if not enforced():
        yield
        return
    from mzs.project_ops.maintenance import lock_writable_project

    with transaction.atomic():
        lock_writable_project(project_id, organization_id)
        require_worker_access(actor_id, organization_id, project_id, *codes)
        yield


class LegacyProjectAccessMixin:
    """Check URL-bound projects after DRF authentication and before handler side effects."""

    legacy_project_permissions = {}

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not enforced():
            return
        method = 'GET' if request.method == 'HEAD' else request.method
        codes = self.legacy_project_permissions.get(method)
        if codes is None:
            raise MethodNotAllowed(request.method)
        project_id = self.kwargs.get('pk')
        if project_id is None:
            raise NotFound()
        require_access(request, *codes, project_id=project_id)
