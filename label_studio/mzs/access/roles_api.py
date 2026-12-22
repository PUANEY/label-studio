from django.db.models import Q
from rest_framework import serializers
from rest_framework.response import Response

from .api_base import AccessError, AccessView, StrictInput, validated
from .catalog import CODES
from .models import Role
from .services import current_members


class RoleInput(StrictInput):
    key = serializers.SlugField(max_length=80)
    name = serializers.CharField(max_length=150)
    description = serializers.CharField(max_length=4000, allow_blank=True, required=False)
    enabled = serializers.BooleanField(required=False)


class RolePermissions(StrictInput):
    permission_codes = serializers.ListField(child=serializers.ChoiceField(choices=sorted(CODES)))

    def validate_permission_codes(self, codes):
        if len(codes) != len(set(codes)):
            raise serializers.ValidationError('Permission codes must be distinct.')
        return sorted(codes)


class Roles(AccessView):
    capability = 'system.roles.manage'

    def roles(self):
        return Role.objects.filter(organization_id=self.org_id)

    def serialize(self, role):
        data = {
            field: getattr(role, field)
            for field in ('id', 'key', 'name', 'description', 'enabled', 'system', 'permission_codes', 'version')
        }
        data['member_count'] = current_members(self.org_id).filter(mzs_access__roles=role).count()
        data['created_at'] = role.created_at.isoformat()
        return data

    def get(self, request, pk=None):
        if pk is not None:
            return Response(self.serialize(self.lookup(self.roles(), pk)))
        query = request.query_params
        roles = self.roles()
        if term := query.get('q'):
            roles = roles.filter(Q(key__icontains=term) | Q(name__icontains=term) | Q(description__icontains=term))
        if 'enabled' in query:
            roles = roles.filter(enabled=serializers.BooleanField().run_validation(query['enabled']))
        return self.page(roles.order_by('pk'), self.serialize)

    def validate_key(self, key, pk=None):
        if self.roles().exclude(pk=pk).filter(key=key).exists():
            raise serializers.ValidationError({'key': 'Role key is already in use.'})

    def post(self, request):
        def create():
            data = validated(RoleInput, request.data)
            self.validate_key(data['key'])
            role = self.roles().create(organization_id=self.org_id, **data)
            after = self.serialize(role)
            self.audit('role.create', role.pk, None, after)
            return Response(after, status=201)

        return self.mutate(create, replay=True)

    def patch(self, request, pk):
        return self.update(request, pk, RoleInput)

    def update(self, request, pk, serializer):
        def change():
            role = self.lookup(self.roles(), pk)
            self.version(role.version)
            data = validated(serializer, request.data, partial=serializer is RoleInput)
            if role.system:
                if data.get('key', role.key) != role.key:
                    raise AccessError('SYSTEM_ROLE_PROTECTED', 'Built-in role keys cannot change.')
                if data.get('enabled') is False:
                    raise AccessError('SYSTEM_ROLE_PROTECTED', 'Built-in roles cannot be disabled.')
                if role.key == 'admin' and 'permission_codes' in data:
                    raise AccessError('SYSTEM_ROLE_PROTECTED', 'Administrator permissions cannot be changed.')
            if 'key' in data:
                self.validate_key(data['key'], pk)
            before = self.serialize(role)
            for field, value in data.items():
                setattr(role, field, value)
            role.version += 1
            role.save(update_fields=[*data, 'version'])
            after = self.serialize(role)
            self.audit('role.permissions' if serializer is RolePermissions else 'role.update', pk, before, after)
            return Response(after)

        return self.mutate(change)

    def delete(self, request, pk):
        def remove():
            role = self.lookup(self.roles(), pk)
            self.version(role.version)
            if role.system:
                raise AccessError('SYSTEM_ROLE_PROTECTED', 'Built-in roles cannot be deleted.')
            if current_members(self.org_id).filter(mzs_access__roles=role).exists():
                raise AccessError('ROLE_HAS_MEMBERS', 'Roles with active members cannot be deleted.')
            before = self.serialize(role)
            role.delete()
            self.audit('role.delete', pk, before, None)
            return Response(status=204)

        return self.mutate(remove, replay=True)


class RolePermissionView(Roles):
    http_method_names = ['put', 'options']

    def put(self, request, pk):
        return self.update(request, pk, RolePermissions)
