from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from django.test import override_settings
from rest_framework.exceptions import PermissionDenied
from webhooks.api import WebhookListAPI


class LegacyWebhookAccessTest(TestCase):
    @override_settings(MZS_ACCESS_ENFORCED=True)
    def test_organization_create_checks_policy_before_save(self):
        view = WebhookListAPI()
        view.request = SimpleNamespace(user=Mock(active_organization_id=1))
        serializer = Mock(validated_data={})

        with patch('mzs.access.policy.has_capability', autospec=True, return_value=False) as has_capability:
            with self.assertRaises(PermissionDenied):
                view.perform_create(serializer)

        has_capability.assert_called_once_with(view.request.user, 'system.users.manage', project_id=None)
        serializer.save.assert_not_called()

    @override_settings(MZS_ACCESS_ENFORCED=True)
    def test_organization_create_saves_in_authenticated_current_org(self):
        view = WebhookListAPI()
        view.request = SimpleNamespace(user=Mock(active_organization_id=1), data={'organization': 2})
        serializer = Mock(validated_data={})

        with patch('mzs.access.policy.has_capability', return_value=True):
            view.perform_create(serializer)

        serializer.save.assert_called_once_with(organization_id=1)
