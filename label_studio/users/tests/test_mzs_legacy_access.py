from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from mzs.access.models import AccessAudit, MemberAccess, Role
from mzs.access.services import seed_organization
from organizations.models import OrganizationMember
from organizations.tests.factories import OrganizationFactory
from rest_framework.test import APITestCase
from users.models import User
from users.tests.factories import UserFactory
from users.tests.test_avatar_api import _make_png_bytes


@override_settings(MZS_ACCESS_ENFORCED=True, USE_NGINX_FOR_UPLOADS=False)
class TestLegacyUsersAccess(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = OrganizationFactory()
        cls.other_org = OrganizationFactory()
        cls.admin = UserFactory(active_organization=cls.org)
        cls.peer = UserFactory(active_organization=cls.org)
        cls.outsider = UserFactory(active_organization=cls.other_org)
        cls.admin_member = OrganizationMember.objects.get(user=cls.admin, organization=cls.org)
        role = Role.objects.create(organization=cls.org, key='users_manager', permission_codes=['system.users.manage'])
        MemberAccess.objects.create(member=cls.admin_member).roles.add(role)

    def test_directory_requires_manage_and_filters_outside_and_revoked_users(self):
        revoked = UserFactory(active_organization=self.org)
        OrganizationMember.objects.filter(user=revoked, organization=self.org).update(
            deleted_at=self.admin.date_joined
        )
        assert self.client.get('/api/users/').status_code == 401
        self.client.force_authenticate(self.peer)
        assert self.client.get('/api/users/').status_code == 403
        assert self.client.get(f'/api/users/{self.admin.pk}/').status_code == 403
        self.client.force_authenticate(self.admin)
        response = self.client.get('/api/users.json')
        assert response.status_code == 200
        assert {user['id'] for user in response.json()} >= {self.admin.pk, self.peer.pk}
        assert {user['id'] for user in response.json()}.isdisjoint({revoked.pk, self.outsider.pk})
        assert self.client.get(f'/api/users/{self.outsider.pk}/').status_code == 404
        assert self.client.head('/api/users/').status_code == 200

    def test_self_profile_does_not_require_a_role_or_allow_org_changes(self):
        self.client.force_authenticate(self.peer)
        path = f'/api/users/{self.peer.pk}/'
        assert self.client.get(path).status_code == 200
        assert self.client.patch(path, {'first_name': 'Updated'}, format='json').status_code == 200
        assert (
            self.client.patch(
                path, {'active_organization': self.other_org.pk, 'first_name': 'Rejected'}, format='json'
            ).status_code
            == 405
        )
        self.peer.refresh_from_db()
        assert (self.peer.first_name, self.peer.active_organization_id) == ('Updated', self.org.pk)

    def test_admin_management_uses_current_org_and_audited_membership_revoke(self):
        self.client.force_authenticate(self.admin)
        payload = {'email': 'new@example.test', 'username': 'new-user', 'active_organization': self.other_org.pk}
        assert self.client.post('/api/users/', payload, format='json').status_code == 403
        payload['active_organization'] = self.org.pk
        response = self.client.post('/api/users/', payload, format='json')
        assert response.status_code == 201, response.json()
        target = User.objects.get(pk=response.json()['id'])
        path = f'/api/users/{target.pk}/'
        assert target.active_organization_id == self.org.pk
        assert self.org.has_permission(target)
        assert self.client.patch(path, {'first_name': 'Updated'}, format='json').status_code == 200
        assert self.client.delete(path).status_code == 204
        assert self.client.delete(path).status_code == 404
        assert User.objects.filter(pk=target.pk, first_name='Updated').exists()
        assert AccessAudit.objects.filter(organization=self.org, action='member.revoke', actor=self.admin).count() == 1

    def test_admin_cannot_revoke_the_last_effective_admin(self):
        seed_organization(self.org.pk)
        member = OrganizationMember.objects.get(organization=self.org, user=self.peer)
        role = Role.objects.get(organization=self.org, key='admin')
        MemberAccess.objects.create(member=member).roles.add(role)
        self.client.force_authenticate(self.admin)
        assert self.client.delete(f'/api/users/{self.peer.pk}/').status_code == 409
        member.refresh_from_db()
        assert member.deleted_at is None

    def test_admin_cannot_edit_the_global_profile_of_a_shared_member(self):
        self.other_org.add_user(self.peer)
        self.client.force_authenticate(self.admin)
        path = f'/api/users/{self.peer.pk}/'
        assert self.client.get(path).status_code == 200
        assert self.client.patch(path, {'first_name': 'Rejected'}, format='json').status_code == 403

    def test_avatar_reads_require_active_same_org_membership_and_writes_are_self_only(self):
        with TemporaryDirectory() as root, override_settings(MEDIA_ROOT=root):
            path = f'/api/users/{self.peer.pk}/avatar.json'
            image = _make_png_bytes(10, 10)
            upload = SimpleUploadedFile('avatar.png', image, content_type='image/png')
            self.client.force_authenticate(self.peer)
            assert self.client.post(path, {'avatar': upload}, format='multipart').status_code == 200
            self.peer.refresh_from_db()
            file_url = self.peer.avatar_url
            alias = '/storage-data/uploaded/'
            query = {'filepath': self.peer.avatar.name}
            self.client.force_authenticate(None)
            assert self.client.get(file_url).status_code == 401
            self.client.force_authenticate(self.outsider)
            assert self.client.get(file_url).status_code == 404
            assert self.client.get(alias, query).status_code == 403
            self.client.force_authenticate(self.admin)
            response = self.client.get(file_url)
            assert response.status_code == 200
            assert b''.join(response.streaming_content) == image
            assert 'private' in response['Cache-Control']
            assert self.client.get(alias, query).status_code == 200
            assert self.client.delete(path).status_code == 404
            MemberAccess.objects.filter(member=self.admin_member).update(enabled=False)
            assert self.client.get(file_url).status_code == 404
            assert self.client.get(alias, query).status_code == 403
            self.client.force_authenticate(self.peer)
            assert self.client.delete(path).status_code == 204
            assert self.client.get(file_url).status_code == 404
