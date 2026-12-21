from django.db import transaction
from rest_framework import serializers
from rest_framework.response import Response

from .api_base import AccessView, StrictInput, validated
from .models import Menu, OrganizationAccess, Preferences

MENU_FIELDS = ('id', 'type', 'key', 'parent_id', 'title_zh', 'title_en', 'route_key', 'permission', 'order')


def menu_data(menu, managed=False):
    fields = MENU_FIELDS + ('enabled', 'version', 'system') if managed else MENU_FIELDS
    return {field: getattr(menu, field) for field in fields}


class MeAccess(AccessView):
    def get(self, request):
        nodes = list(Menu.objects.filter(organization_id=self.org_id, enabled=True).order_by('order', 'pk'))
        visible = set()
        if self.codes:
            candidates = {node.pk: node for node in nodes if node.permission is None or node.permission in self.codes}
            for node in candidates.values():
                ancestors = set()
                current = node
                while current is not None and current.pk not in ancestors:
                    ancestors.add(current.pk)
                    if current.parent_id is None:
                        visible.update(ancestors)
                        break
                    current = candidates.get(current.parent_id)
            # Empty directories are navigation containers, not destinations.
            while True:
                parents = {candidates[pk].parent_id for pk in visible}
                empty = {pk for pk in visible if candidates[pk].type == 'directory' and pk not in parents}
                if not empty:
                    break
                visible -= empty
        version = (
            OrganizationAccess.objects.filter(organization_id=self.org_id).values_list('version', flat=True).first()
        )
        return Response(
            dict(
                organization_id=self.org_id,
                user_id=request.user.pk,
                permissions=sorted(self.codes),
                menu_tree=[menu_data(node) for node in nodes if node.pk in visible],
                access_version=version or 1,
            )
        )


class PreferencesInput(StrictInput):
    theme = serializers.ChoiceField(choices=('light', 'dark', 'system'), required=False)
    locale = serializers.ChoiceField(choices=('zh-CN', 'en-US'), required=False)


class MePreferences(AccessView):
    def get(self, request):
        preferences = Preferences.objects.filter(user=request.user).first() or Preferences()
        return Response(dict(theme=preferences.theme, locale=preferences.locale))

    @transaction.atomic
    def patch(self, request):
        data = validated(PreferencesInput, request.data)
        if not data:
            raise serializers.ValidationError({'preferences': 'Provide at least one preference.'})
        preferences, _ = Preferences.objects.select_for_update().get_or_create(user=request.user)
        for field, value in data.items():
            setattr(preferences, field, value)
        preferences.save(update_fields=list(data))
        return Response(dict(theme=preferences.theme, locale=preferences.locale))
