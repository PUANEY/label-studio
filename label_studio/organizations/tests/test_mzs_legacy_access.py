from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.db import transaction
from django.test import SimpleTestCase, TestCase, override_settings
from mzs.access.models import AccessAudit, MemberAccess, OrganizationAccess, Role
from mzs.access.services import seed_organization
from organizations.api import OrganizationMemberDetailAPI
from organizations.models import Organization
from rest_framework.exceptions import NotFound
from rest_framework.test import APIClient


class LegacyMembershipScopeTest(SimpleTestCase):
    @override_settings(MZS_ACCESS_ENFORCED=True)
    def test_membership_routes_resolve_only_the_current_organization(self):
        request = SimpleNamespace(user=Mock(is_authenticated=True, is_active=True, active_organization_id=1))

        with patch('mzs.access.policy.has_capability', autospec=True) as has_capability:
            with self.assertRaises(NotFound):
                OrganizationMemberDetailAPI().get(request, pk=2, user_pk=3)

        has_capability.assert_not_called()


@override_settings(MZS_ACCESS_ENFORCED=True)
class LegacyMembershipAccessTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organization.objects.create(title='Current organization')
        seed_organization(cls.org.pk)
        cls.actor = get_user_model().objects.create_user('manager@example.test', active_organization=cls.org)
        cls.actor_member = cls.org.add_user(cls.actor)
        cls.actor_access = MemberAccess.objects.create(member=cls.actor_member)
        cls.manager_role = Role.objects.create(
            organization=cls.org, key='member_manager', permission_codes=['system.users.manage']
        )
        cls.actor_access.roles.add(cls.manager_role)
        cls.target = get_user_model().objects.create_user('admin@example.test', active_organization=cls.org)
        cls.target_member = cls.org.add_user(cls.target)
        cls.admin_role = Role.objects.get(organization=cls.org, key='admin')
        MemberAccess.objects.create(member=cls.target_member).roles.add(cls.admin_role)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.actor)
        self.path = f'/api/organizations/{self.org.pk}/memberships/{self.target.pk}/'

    def test_manager_can_revoke_and_audit_once(self):
        self.actor_access.roles.add(self.admin_role)
        self.assertEqual(self.client.delete(self.path).status_code, 204)
        self.assertEqual(self.client.delete(self.path).status_code, 404)
        self.target_member.refresh_from_db()
        self.assertIsNotNone(self.target_member.deleted_at)
        audit = AccessAudit.objects.get(organization=self.org)
        self.assertEqual(
            (audit.actor_id, audit.action, audit.object_id), (self.actor.pk, 'member.revoke', self.target_member.pk)
        )
        self.assertEqual(audit.before['member_id'], self.target_member.pk)
        self.assertIsNone(audit.after)
        self.assertEqual(audit.access_version, 2)

    def test_last_admin_is_protected_for_both_routes(self):
        response = self.client.delete(self.path)
        self.assertEqual(response.status_code, 409)
        response = self.client.delete(
            f'/api/mzs/v1/system/users/{self.target_member.pk}', HTTP_IF_MATCH='"1"', HTTP_IDEMPOTENCY_KEY='revoke'
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error']['code'], 'LAST_ADMIN_REQUIRED')
        self.target_member.refresh_from_db()
        self.assertIsNone(self.target_member.deleted_at)
        self.assertFalse(AccessAudit.objects.filter(organization=self.org).exists())

    def test_mzs_delete_preserves_version_and_replay_checks(self):
        self.actor_access.roles.add(self.admin_role)
        path = f'/api/mzs/v1/system/users/{self.target_member.pk}'
        response = self.client.delete(path, HTTP_IF_MATCH='"2"', HTTP_IDEMPOTENCY_KEY='revoke')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error']['code'], 'VERSION_CONFLICT')
        for _ in range(2):
            response = self.client.delete(path, HTTP_IF_MATCH='"1"', HTTP_IDEMPOTENCY_KEY='revoke')
            self.assertEqual(response.status_code, 204)
        self.assertEqual(AccessAudit.objects.filter(organization=self.org, action='member.revoke').count(), 1)

    def test_disabled_actor_is_denied(self):
        self.actor_access.enabled = False
        self.actor_access.save(update_fields=['enabled'])
        self.assertEqual(self.client.delete(self.path).status_code, 403)

    def test_legacy_self_deletion_is_denied(self):
        path = f'/api/organizations/{self.org.pk}/memberships/{self.actor.pk}/'
        self.assertEqual(self.client.delete(path).status_code, 405)

    def test_revocation_rollback_preserves_avatar_and_discards_audit(self):
        self.actor_access.roles.add(self.admin_role)
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self.target.avatar.save('avatar.png', ContentFile(b'avatar'))
            storage, name = self.target.avatar.storage, self.target.avatar.name
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                with transaction.atomic():
                    self.assertEqual(self.client.delete(self.path).status_code, 204)
                    self.target.refresh_from_db()
                    self.assertFalse(self.target.avatar)
                    self.assertTrue(storage.exists(name))
                    transaction.set_rollback(True)
            self.assertEqual(callbacks, [])
            self.target.refresh_from_db()
            self.target_member.refresh_from_db()
            self.assertEqual(self.target.avatar.name, name)
            self.assertEqual(self.target.active_organization_id, self.org.pk)
            self.assertIsNone(self.target_member.deleted_at)
            self.assertTrue(storage.exists(name))
            self.assertFalse(AccessAudit.objects.filter(organization=self.org).exists())
            self.assertEqual(OrganizationAccess.objects.get(organization=self.org).version, 1)

            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.delete(self.path).status_code, 204)
                self.assertTrue(storage.exists(name))
            self.assertFalse(storage.exists(name))
