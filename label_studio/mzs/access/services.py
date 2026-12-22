from django.db import transaction
from organizations.models import Organization, OrganizationMember
from rest_framework.exceptions import MethodNotAllowed, NotFound, PermissionDenied

from .api_base import AccessError
from .catalog import MENU_DIRECTORY_KEYS, MENU_ORDERS, MENUS, ROLE_CODES, ROLE_LABELS
from .models import AccessAudit, MemberAccess, Menu, OrganizationAccess, Role
from .policy import effective_member, permission_codes


def seed_defaults(apps, organization_id, using):
    def table(name):
        return apps.get_model('mzs', name).objects.using(using)

    table('OrganizationAccess').get_or_create(organization_id=organization_id)
    for key, codes in ROLE_CODES.items():
        table('Role').get_or_create(
            organization_id=organization_id,
            key=key,
            defaults={'name': ROLE_LABELS[key], 'permission_codes': codes, 'system': True},
        )
    nodes = {}
    for position, (key, zh, en, code, parent) in enumerate(MENUS, start=1):
        is_directory = key in MENU_DIRECTORY_KEYS
        order = MENU_ORDERS.get(key, position * 10)
        nodes[key], _ = table('Menu').get_or_create(
            organization_id=organization_id,
            key=key,
            defaults=dict(
                type='directory' if is_directory else 'page',
                parent=nodes.get(parent),
                title_zh=zh,
                title_en=en,
                permission=code,
                route_key=None if is_directory else key,
                order=order,
                system=True,
            ),
        )


def seed_organization(organization_id, using='default'):
    from django.apps import apps

    with transaction.atomic(using=using):
        Organization.objects.using(using).select_for_update().get(pk=organization_id)
        seed_defaults(apps, organization_id, using)


def effective_admins(organization_id):
    return MemberAccess.objects.filter(
        member__organization_id=organization_id,
        member__deleted_at__isnull=True,
        member__user__is_active=True,
        enabled=True,
        roles__organization_id=organization_id,
        roles__key='admin',
        roles__system=True,
        roles__enabled=True,
    )


def member_data(member):
    access = getattr(member, 'mzs_access', None)
    return dict(
        member_id=member.pk,
        email=member.user.email,
        display_name=(access.display_name if access else '') or member.user.get_full_name() or member.user.email,
        enabled=member.user.is_active and (access is None or access.enabled),
        role_ids=(
            list(
                access.roles.filter(organization_id=member.organization_id).order_by('pk').values_list('pk', flat=True)
            )
            if access
            else []
        ),
        created_at=member.created_at.isoformat(),
        version=access.version if access else 1,
    )


def current_members(organization_id):
    return OrganizationMember.objects.filter(organization_id=organization_id, deleted_at__isnull=True).select_related(
        'user', 'mzs_access'
    )


@transaction.atomic
def revoke_member(request, organization_id, target_id, *, by_user=False, check_version=None):
    # Serialize with role and member changes before rechecking the actor and the last-admin invariant.
    if not Organization.objects.select_for_update().filter(pk=organization_id).exists():
        raise NotFound()
    actor = effective_member(request.user)
    if (
        actor is None
        or actor.organization_id != organization_id
        or actor.user.active_organization_id != organization_id
        or getattr(request, 'embed_project_id', None) is not None
        or 'system.users.manage' not in permission_codes(actor)
    ):
        raise PermissionDenied()

    if target_id is None or not 0 < int(target_id) <= 2**63 - 1:
        raise NotFound('Member not found')
    lookup = {'user_id' if by_user else 'pk': target_id}
    member = current_members(organization_id).filter(**lookup).first()
    if member is None:
        raise NotFound('Member not found')
    if by_user and member.user_id == actor.user_id:
        raise MethodNotAllowed('DELETE', detail='User cannot soft delete self')

    before = member_data(member)
    if check_version is not None:
        check_version(before['version'])
    admins = effective_admins(organization_id)
    if admins.filter(member_id=member.pk).exists() and not admins.exclude(member_id=member.pk).exists():
        raise AccessError('LAST_ADMIN_REQUIRED', 'Keep at least one effective administrator.')

    member.soft_delete()
    access, _ = OrganizationAccess.objects.get_or_create(organization_id=organization_id)
    access.version += 1
    access.save(update_fields=['version'])
    AccessAudit.objects.create(
        organization_id=organization_id,
        actor=request.user,
        action='member.revoke',
        object_id=member.pk,
        before=before,
        after=None,
        access_version=access.version,
    )
