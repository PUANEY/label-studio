from django.db.models import Q
from rest_framework import serializers
from rest_framework.response import Response

from .api_base import AccessError, AccessView, StrictInput, validated
from .catalog import CODES, ROUTE_KEYS
from .me_api import menu_data
from .models import Menu

MENU_TYPES = ('directory', 'page', 'button')


class MenuInput(StrictInput):
    type = serializers.ChoiceField(choices=MENU_TYPES)
    key = serializers.SlugField(max_length=80)
    parent_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, allow_null=True)
    title_zh = serializers.CharField(max_length=150)
    title_en = serializers.CharField(max_length=150)
    route_key = serializers.ChoiceField(choices=ROUTE_KEYS, allow_null=True)
    permission = serializers.ChoiceField(choices=sorted(CODES), allow_null=True)
    order = serializers.IntegerField(min_value=-(2**31), max_value=2**31 - 1)
    enabled = serializers.BooleanField(required=False)


class Menus(AccessView):
    capability = 'system.menus.manage'

    def menus(self):
        return Menu.objects.filter(organization_id=self.org_id)

    def get(self, request):
        query = request.query_params
        nodes = self.menus()
        if term := query.get('q'):
            nodes = nodes.filter(Q(key__icontains=term) | Q(title_zh__icontains=term) | Q(title_en__icontains=term))
        if 'type' in query:
            nodes = nodes.filter(type=serializers.ChoiceField(choices=MENU_TYPES).run_validation(query['type']))
        return self.page(nodes.order_by('order', 'pk'), lambda node: menu_data(node, managed=True))

    def validate_menu(self, data, menu=None):
        pk = menu.pk if menu else None
        if 'key' in data and self.menus().exclude(pk=pk).filter(key=data['key']).exists():
            raise serializers.ValidationError({'key': 'Menu key is already in use.'})
        if menu is None or 'type' in data or 'route_key' in data:
            menu_type = data.get('type', menu.type if menu else None)
            route_key = data['route_key'] if 'route_key' in data else (menu.route_key if menu else None)
            if menu_type == 'page' and not route_key:
                raise serializers.ValidationError({'route_key': 'Page menus require a whitelisted route.'})
            if menu_type != 'page' and route_key:
                raise serializers.ValidationError({'route_key': 'Only page menus can bind a route.'})
        if 'parent_id' in data:
            parent_id = data['parent_id']
            parents = dict(self.menus().values_list('pk', 'parent_id'))
            visited = {pk}
            while parent_id is not None:
                if parent_id in visited or parent_id not in parents:
                    raise serializers.ValidationError(
                        {'parent_id': 'Parent must be in this organization and cannot form a cycle.'}
                    )
                visited.add(parent_id)
                parent_id = parents[parent_id]

    def post(self, request):
        def create():
            data = validated(MenuInput, request.data)
            self.validate_menu(data)
            node = self.menus().create(organization_id=self.org_id, **data)
            after = menu_data(node, managed=True)
            self.audit('menu.create', node.pk, None, after)
            return Response(after, status=201)

        return self.mutate(create, replay=True)


class MenuDetail(Menus):
    http_method_names = ['patch', 'delete', 'options']

    def patch(self, request, pk):
        def update():
            node = self.lookup(self.menus(), pk)
            self.version(node.version)
            data = validated(MenuInput, request.data, partial=True)
            if node.system and data.get('enabled') is False:
                raise AccessError('SYSTEM_MENU_PROTECTED', 'Built-in menus cannot be disabled.')
            self.validate_menu(data, node)
            before = menu_data(node, managed=True)
            for field, value in data.items():
                setattr(node, field, value)
            node.version += 1
            node.save(update_fields=[*data, 'version'])
            after = menu_data(node, managed=True)
            self.audit('menu.update', pk, before, after)
            return Response(after)

        return self.mutate(update)

    def delete(self, request, pk):
        def remove():
            node = self.lookup(self.menus(), pk)
            self.version(node.version)
            if node.system:
                raise AccessError('SYSTEM_MENU_PROTECTED', 'Built-in menus cannot be deleted.')
            if node.children.exists():
                raise AccessError('MENU_NOT_EMPTY', 'Move or remove child nodes first.')
            before = menu_data(node, managed=True)
            node.delete()
            self.audit('menu.delete', pk, before, None)
            return Response(status=204)

        return self.mutate(remove, replay=True)
