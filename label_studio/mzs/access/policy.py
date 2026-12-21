from organizations.models import OrganizationMember
from projects.models import Project

from .catalog import CODES
from .models import Role

EMBED_CODES = frozenset(
    {
        'projects.view',
        'tasks.view',
        'annotations.view',
        'annotations.create',
        'annotations.change',
        'annotations.delete',
        'predictions.view',
    }
)


def effective_member(user):
    if not user.is_authenticated or not user.is_active or not user.active_organization_id:
        return None
    members = OrganizationMember.objects.filter(
        user_id=user.pk,
        organization_id=user.active_organization_id,
        deleted_at__isnull=True,
        user__is_active=True,
    ).exclude(mzs_access__enabled=False)
    return members.first()


def permission_codes(member):
    if member is None:
        return frozenset()
    role_codes = Role.objects.filter(
        organization_id=member.organization_id,
        enabled=True,
        member_accesses__member_id=member.pk,
        member_accesses__enabled=True,
    ).values_list('permission_codes', flat=True)
    return frozenset(code for codes in role_codes for code in codes if code in CODES)


def has_capability(user, code, project_id=None):
    """Check a fresh member grant and, when supplied, the project's live org scope."""
    member = effective_member(user)
    if member is None or (code != 'member' and code not in permission_codes(member)):
        return False
    if project_id is None:
        return True
    return Project.objects.filter(pk=project_id, organization_id=member.organization_id).exists()


def visible_projects(user):
    """Return the live project queryset visible to the authenticated user's current org."""
    member = effective_member(user)
    if 'projects.view' not in permission_codes(member):
        return Project.objects.none()
    return Project.objects.filter(organization_id=member.organization_id)


def request_has_capability(request, code, project_id=None):
    """Apply the authenticated request's embed claim in addition to user policy."""
    bound_project = getattr(request, 'embed_project_id', None)
    if bound_project is not None and (code not in EMBED_CODES or str(project_id) != str(bound_project)):
        return False
    return has_capability(request.user, code, project_id)


def request_visible_projects(request):
    projects = visible_projects(request.user)
    bound_project = getattr(request, 'embed_project_id', None)
    return projects if bound_project is None else projects.filter(pk=bound_project)
