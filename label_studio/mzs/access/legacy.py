"""Feature-gated authorization for native views with explicit route mappings."""

from functools import wraps

from django.conf import settings
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import transaction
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
        if project_id is not None and getattr(request, '_mzs_native_write', False):
            from mzs.project_ops.maintenance import lock_writable_project

            # Dynamic project-scoped native writes (including Data Manager and predictions)
            # resolve their project later than initial(). Hold the latch as soon as it is known.
            lock_writable_project(project_id, request.user.active_organization_id)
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


def native_conflict(code, detail):
    """Legacy-envelope 409 returned straight from a native view (like ``PURGE_CONFIRMATION_REQUIRED``)."""
    return Response({'detail': detail, 'code': code}, status=409)


def delete_confirmation(request, project):
    """AC-03-09: check a supplied confirmation name against the live title of the project.
    The MZS project list sends ``{"project_name": <typed name>}`` like the purge acceptance
    does. The native DELETE carries no body for SDK callers, so the name is checked only when it
    is supplied, and against the current title: a dialog opened before a rename must not delete
    the renamed project. An empty or non-matching value is a mismatch. Returns the response to
    return, or ``None`` when the deletion may proceed.
    """
    if 'project_name' in request.data and request.data['project_name'] != project.title:
        return native_conflict('PROJECT_NAME_MISMATCH', 'The project name does not match.')
    return None


def require_no_active_job(project_id):
    """Refuse deleting a project that still owns a queued, running, paused or canceling job.

    The maintenance latch itself is checked by :class:`LegacyAccessMixin` for every mutation.
    Returns the response to return, or ``None`` when no job is active.
    """
    from mzs.jobs.models import Job
    from mzs.project_ops.maintenance import BUSY_JOB_STATES

    if Job.objects.filter(project_id=project_id, state__in=BUSY_JOB_STATES).exists():
        return native_conflict('MAINTENANCE_LOCKED', 'Another job is still active in this project.')
    return None


def audit_project_delete(request, project):
    """Record a project deletion in the access audit (security baseline: dangerous operations)."""
    from mzs.access.models import AccessAudit, OrganizationAccess

    organization_id = project.organization_id or request.user.active_organization_id
    access, _ = OrganizationAccess.objects.get_or_create(organization_id=organization_id)
    AccessAudit.objects.create(
        organization_id=organization_id,
        actor=request.user,
        action='project.delete',
        object_id=project.pk,
        before={'title': project.title},
        after=None,
        access_version=access.version,
    )


class LegacyAccessMixin:
    legacy_methods = {}
    # (model, project lookup, URL parameter) for routes with a single fixed object.
    legacy_object = None

    def dispatch(self, request, *args, **kwargs):
        if not enforced() or request.method in ('GET', 'HEAD', 'OPTIONS'):
            return super().dispatch(request, *args, **kwargs)
        # DRF's initial() and the actual mutation need the same transaction. A standalone
        # initial() check otherwise leaves a race between authorization and the write.
        request._mzs_native_write = True
        with transaction.atomic():
            response = super().dispatch(request, *args, **kwargs)
            if response.status_code >= 400:
                transaction.set_rollback(True)
            return response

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
        if method not in ('GET', 'OPTIONS'):
            # require() holds the live project latch. Resolve the object again after a
            # competing maintenance transaction (or a native delete) may have completed.
            self.legacy_target = get_object_or_404(
                model.objects.filter(**{project_lookup: project_id}), pk=kwargs[param]
            )
