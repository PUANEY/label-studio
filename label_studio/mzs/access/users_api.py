import logging
from collections.abc import Mapping

from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordResetForm
from django.db import transaction
from django.db.models import Q
from organizations.models import OrganizationMember
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .api_base import AccessError, AccessView, StrictInput, validated
from .models import MemberAccess, Role
from .services import current_members, effective_admins, member_data, revoke_member

logger = logging.getLogger(__name__)


def _send_invitation(request, user_id, email):
    class InvitePasswordResetForm(PasswordResetForm):
        # Native password resets skip accounts without a password. Only opt in this invitee.
        def get_users(self, email):
            user = get_user_model().objects.filter(pk=user_id, email__iexact=email, is_active=True).first()
            if user and not user.has_usable_password():
                yield user

    try:
        form = InvitePasswordResetForm({'email': email})
        if not form.is_valid():
            logger.error('Invalid invitation address for user %s', user_id)
            return
        form.save(request=request, use_https=request.is_secure())
    except Exception:
        # Django logs SMTP errors itself; rendering or lookup can also fail after commit.
        logger.exception('Failed to prepare invitation for user %s', user_id)


class MemberInput(StrictInput):
    email = serializers.EmailField()
    display_name = serializers.CharField(max_length=150, allow_blank=True, required=False)
    enabled = serializers.BooleanField(required=False)
    role_ids = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=2**63 - 1), required=False)


class Users(AccessView):
    capability = 'system.users.manage'

    def members(self):
        return current_members(self.org_id)

    def get(self, request, pk=None):
        if pk is not None:
            return Response(member_data(self.lookup(self.members(), pk)))
        query = request.query_params
        members = self.members()
        if term := query.get('q'):
            members = members.filter(
                Q(user__email__icontains=term)
                | Q(mzs_access__display_name__icontains=term)
                | Q(user__first_name__icontains=term)
                | Q(user__last_name__icontains=term)
            )
        if 'enabled' in query:
            enabled = serializers.BooleanField().run_validation(query['enabled'])
            active = Q(user__is_active=True) & (Q(mzs_access__isnull=True) | Q(mzs_access__enabled=True))
            members = members.filter(active) if enabled else members.exclude(active)
        if 'role_id' in query:
            role_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(query['role_id'])
            members = members.filter(mzs_access__roles__pk=role_id, mzs_access__roles__organization_id=self.org_id)
        return self.page(members.order_by('pk'), member_data)

    @staticmethod
    def role_capability(data):
        if isinstance(data, Mapping) and 'role_ids' in data:
            return 'system.roles.manage'
        return None

    def resolved_roles(self, data):
        if 'role_ids' not in data:
            return None
        ids = data['role_ids']
        roles = list(Role.objects.filter(organization_id=self.org_id, pk__in=ids))
        if len(roles) != len(ids):
            raise serializers.ValidationError({'role_ids': 'Use distinct role IDs from this organization.'})
        return roles

    def save_access(self, member, data, roles, *, update=False):
        access, _ = MemberAccess.objects.get_or_create(member=member)
        for field in ('enabled', 'display_name'):
            if field in data:
                setattr(access, field, data[field])
        if update:
            access.version += 1
        access.save()
        if roles is not None:
            access.roles.set(roles)
        member.mzs_access = access
        return member_data(member)

    def post(self, request):
        def create():
            data = validated(MemberInput, request.data)
            roles = self.resolved_roles(data)
            user_model = get_user_model()
            email = user_model.objects.normalize_email(data['email'])
            user = user_model.objects.filter(email__iexact=email).first()
            if user is None:
                user = user_model.objects.create_user(email, None, active_organization_id=self.org_id)
            if OrganizationMember.objects.filter(organization_id=self.org_id, user=user).exists():
                raise serializers.ValidationError({'email': 'This account already has a membership record.'})
            member = self.member.organization.add_user(user)
            if member is None:
                raise PermissionDenied()
            after = self.save_access(member, data, roles)
            self.audit('member.create', member.pk, None, after)
            if not user.has_usable_password():
                transaction.on_commit(lambda: _send_invitation(request, user.pk, email))
            return Response(after, status=201)

        return self.mutate(create, replay=True, additional_capability=self.role_capability(request.data))

    def patch(self, request, pk):
        def update():
            member = self.lookup(self.members(), pk)
            before = member_data(member)
            self.version(before['version'])
            data = validated(MemberInput, request.data, partial=True)
            if 'email' in data and data['email'].casefold() != member.user.email.casefold():
                raise serializers.ValidationError({'email': 'Edit account email through the account flow.'})
            roles = self.resolved_roles(data)
            admins = effective_admins(self.org_id)
            was_admin = admins.filter(member_id=pk).exists()
            after = self.save_access(member, data, roles, update=True)
            if was_admin and not admins.exists():
                raise AccessError('LAST_ADMIN_REQUIRED', 'Keep at least one effective administrator.')
            self.audit('member.update', pk, before, after)
            return Response(after)

        return self.mutate(update, additional_capability=self.role_capability(request.data))

    def delete(self, request, pk):
        def revoke():
            revoke_member(request, self.org_id, pk, check_version=self.version)
            return Response(status=204)

        return self.mutate(revoke, replay=True)
