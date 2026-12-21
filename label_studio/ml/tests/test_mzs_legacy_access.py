from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, call, patch

from django.test import override_settings
from ml.api import MLBackendTrainAPI
from rest_framework.exceptions import PermissionDenied


class LegacyMLAccessTest(TestCase):
    @override_settings(MZS_ACCESS_ENFORCED=True)
    def test_training_requires_both_capabilities_before_triggering_backend(self):
        view = MLBackendTrainAPI()
        request = SimpleNamespace(user=Mock())
        view.request = request
        view.kwargs = {'pk': 1}
        backend = Mock(project_id=2)
        view.check_object_permissions = Mock()

        with (
            patch('ml.api._get_backend', return_value=backend),
            patch('mzs.access.policy.has_capability', autospec=True, side_effect=[True, True, False]) as has_capability,
        ):
            with self.assertRaises(PermissionDenied):
                view.post(request)

        has_capability.assert_has_calls(
            [call(request.user, code, project_id=2) for code in ('projects.view', 'models.manage', 'projects.change')]
        )
        backend.train.assert_not_called()

    @override_settings(MZS_ACCESS_ENFORCED=False)
    def test_training_keeps_legacy_behavior_with_enforcement_off(self):
        view = MLBackendTrainAPI()
        request = SimpleNamespace(user=Mock())
        view.request = request
        view.kwargs = {'pk': 1}
        view.check_object_permissions = Mock()
        backend = Mock(project_id=2)

        with (
            patch('ml.api._get_backend', return_value=backend),
            patch('mzs.access.policy.has_capability', autospec=True) as has_capability,
        ):
            response = view.post(request)

        self.assertEqual(response.status_code, 200)
        has_capability.assert_not_called()
        backend.train.assert_called_once_with()
