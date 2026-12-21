"""Feature-gated authorization for native views with explicit route mappings."""

from functools import wraps

from django.conf import settings
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotAuthenticated, NotFound, PermissionDenied
from rest_framework.response import Response


def enforced():
    return getattr(settings, 'MZS_ACCESS_ENFORCED', False)


def capable(request, code, project_id=None):
    from mzs.access.policy import request_has_capability

    return not enforced() or request_has_capability(request, code, project_id)


def require(request, *codes, project_id=None):
    if enforced():
        if not request.user.is_authenticated:
            raise NotAuthenticated()
        if not all(capable(request, code, project_id) for code in codes):
            raise PermissionDenied()


def scoped_projects(request):
    from mzs.access.policy import request_visible_projects

    return request_visible_projects(request)


def require_project(request, project_id, *codes):
    if enforced():
        require(request)
        if not scoped_projects(request).filter(pk=project_id).exists():
            raise NotFound()
        require(request, *codes, project_id=project_id)


def project_page_access(view):
    @wraps(view)
    def checked(request, *args, **kwargs):
        try:
            if 'pk' in kwargs:
                require_project(request, kwargs['pk'], 'projects.view')
            else:
                require(request, 'projects.view', project_id=getattr(request, 'embed_project_id', None))
        except NotFound as exc:
            raise Http404() from exc
        except (PermissionDenied, NotAuthenticated) as exc:
            raise DjangoPermissionDenied() from exc
        return view(request, *args, **kwargs)

    return checked


def require_author(request, project_id, author_id):
    if enforced() and author_id != request.user.pk:
        require(request, 'projects.change', project_id=project_id)


def purge_confirmation():
    return Response(
        {'detail': 'Use the project purge preview and confirmation endpoints.', 'code': 'PURGE_CONFIRMATION_REQUIRED'},
        status=409,
    )


class LegacyAccessMixin:
    legacy_methods = {}
    # (model, project lookup, URL parameter) for routes with a single fixed object.
    legacy_object = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not enforced():
            return
        require(request)
        method = 'GET' if request.method == 'HEAD' else request.method
        codes = self.legacy_methods.get(method)
        if codes is None:
            raise PermissionDenied()
        if self.legacy_object is None:
            project_id = getattr(request, 'embed_project_id', None) if method == 'GET' else None
            require(request, *codes, project_id=project_id)
            return
        model, project_lookup, param = self.legacy_object
        obj = get_object_or_404(
            model.objects.filter(**{f'{project_lookup}__in': scoped_projects(request).values('pk')}),
            pk=kwargs[param],
        )
        self.legacy_target = obj
        if project_lookup == 'pk':
            project_id = obj.pk
        elif project_lookup == 'task__project':
            project_id = obj.task.project_id
        else:
            project_id = obj.project_id
        require(request, *codes, project_id=project_id)
        # B2 maintenance latch: a resolved object mutation may not write into a project under purge.
        if method not in ('GET', 'OPTIONS'):
            from mzs.project_ops.maintenance import require_writable

            require_writable(project_id)
