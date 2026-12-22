import json
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from organizations.models import Organization, OrganizationMember
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken


class AccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_user('owner@example.test', 'password')
        cls.org = Organization.objects.create(title='One', created_by=cls.admin)
        cls.admin.active_organization = cls.org
        cls.admin.save(update_fields=['active_organization'])
        cls.member = OrganizationMember.objects.create(organization=cls.org, user=cls.admin)

    def setUp(self):
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.get('/user/login/')
        csrf = self.client.cookies[settings.CSRF_COOKIE_NAME].value
        response = self.client.post(
            '/user/login/', {'email': self.admin.email, 'password': 'password'}, HTTP_X_CSRFTOKEN=csrf
        )
        self.assertEqual(response.status_code, 302)
        self.client.credentials(HTTP_X_CSRFTOKEN=self.client.cookies[settings.CSRF_COOKIE_NAME].value)

    def get(self, path):
        return self.client.get('/api/mzs/v1/' + path)

    def grant(self):
        from mzs.access.models import MemberAccess, Role
        from mzs.access.services import seed_organization

        seed_organization(self.org.pk)
        access, _ = MemberAccess.objects.get_or_create(member=self.member)
        access.roles.add(Role.objects.get(organization=self.org, key='admin'))
        return access

    def test_unmapped_member_has_no_permissions_and_can_read_preferences(self):
        response = self.get('me/access')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['permissions'], [])
        self.assertEqual(response.json()['menu_tree'], [])
        self.assertEqual(self.get('system/users').status_code, 403)
        self.assertEqual(self.get('me/preferences').json(), {'theme': 'system', 'locale': 'zh-CN'})

    def test_disabled_and_revoked_members_are_denied_on_next_request(self):
        access = self.grant()
        self.assertEqual(self.get('system/users').status_code, 200)
        access.enabled = False
        access.save(update_fields=['enabled'])
        self.assertEqual(self.get('me/access').status_code, 403)
        access.enabled = True
        access.save(update_fields=['enabled'])
        self.member.deleted_at = timezone.now()
        self.member.save(update_fields=['deleted_at'])
        self.assertEqual(self.get('me/access').status_code, 403)

    def test_last_admin_is_protected_and_foreign_members_are_hidden(self):
        access = self.grant()
        foreign = Organization.objects.create(title='Two')
        foreign_member = OrganizationMember.objects.create(organization=foreign, user=self.admin)
        self.assertEqual(self.get(f'system/users/{foreign_member.pk}').status_code, 404)
        for data in ({'enabled': False}, {'role_ids': []}):
            response = self.client.patch(
                f'/api/mzs/v1/system/users/{self.member.pk}', data, format='json', HTTP_IF_MATCH=f'"{access.version}"'
            )
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['error']['code'], 'LAST_ADMIN_REQUIRED')

    def test_builtin_roles_cannot_be_disabled_or_deleted(self):
        self.grant()
        roles = self.get('system/roles').json()['results']
        self.assertEqual({role['key'] for role in roles if role['system']}, {'admin', 'manager', 'annotator'})
        for role in roles:
            with self.subTest(role=role['key']):
                path = f'/api/mzs/v1/system/roles/{role["id"]}'
                version = f'"{role["version"]}"'
                disabled = self.client.patch(path, {'enabled': False}, format='json', HTTP_IF_MATCH=version)
                self.assertEqual(disabled.status_code, 409)
                self.assertEqual(disabled.json()['error']['code'], 'SYSTEM_ROLE_PROTECTED')
                deleted = self.client.delete(path, HTTP_IF_MATCH=version, HTTP_IDEMPOTENCY_KEY=f'delete-{role["key"]}')
                self.assertEqual(deleted.status_code, 409)
                self.assertEqual(deleted.json()['error']['code'], 'SYSTEM_ROLE_PROTECTED')
                self.assertEqual(self.get(f'system/roles/{role["id"]}').json(), role)

    def test_only_admin_permissions_are_protected_and_custom_roles_can_be_disabled(self):
        self.grant()
        for role in self.get('system/roles').json()['results']:
            with self.subTest(role=role['key']):
                response = self.client.put(
                    f'/api/mzs/v1/system/roles/{role["id"]}/permissions',
                    {'permission_codes': ['projects.view']},
                    format='json',
                    HTTP_IF_MATCH=f'"{role["version"]}"',
                )
                if role['key'] == 'admin':
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(response.json()['error']['code'], 'SYSTEM_ROLE_PROTECTED')
                else:
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['permission_codes'], ['projects.view'])
        custom = self.client.post(
            '/api/mzs/v1/system/roles',
            {'key': 'reviewer', 'name': 'Reviewer'},
            format='json',
            HTTP_IDEMPOTENCY_KEY='create-reviewer',
        )
        self.assertEqual(custom.status_code, 201)
        role = custom.json()
        response = self.client.patch(
            f'/api/mzs/v1/system/roles/{role["id"]}',
            {'enabled': False},
            format='json',
            HTTP_IF_MATCH=f'"{role["version"]}"',
        )
        self.assertEqual(response.status_code, 200)
        self.assertIs(response.json()['enabled'], False)

    def test_menu_protection_versions_and_audit(self):
        from mzs.access.models import AccessAudit

        self.grant()
        menu = self.get('system/menus').json()['results'][0]
        path = f'/api/mzs/v1/system/menus/{menu["id"]}'
        version = f'"{menu["version"]}"'
        response = self.client.patch(path, {'enabled': False}, format='json', HTTP_IF_MATCH=version)
        self.assertEqual(response.json()['error']['code'], 'SYSTEM_MENU_PROTECTED')
        response = self.client.patch(path, {'title_en': 'Updated'}, format='json', HTTP_IF_MATCH=version)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(AccessAudit.objects.get().after['title_en'], 'Updated')
        response = self.client.patch(path, {'title_en': 'Stale'}, format='json', HTTP_IF_MATCH=version)
        self.assertEqual(response.json()['error']['code'], 'VERSION_CONFLICT')

    def test_session_write_requires_csrf_and_preferences_patch_preserves_locale(self):
        self.client.credentials()
        path = '/api/mzs/v1/me/preferences'
        self.assertEqual(self.client.patch(path, {'theme': 'dark'}, format='json').status_code, 403)
        self.client.credentials(HTTP_X_CSRFTOKEN=self.client.cookies[settings.CSRF_COOKIE_NAME].value)
        response = self.client.patch(path, {'theme': 'dark'}, format='json')
        self.assertEqual(response.json(), {'theme': 'dark', 'locale': 'zh-CN'})

    def test_created_at_fields_role_member_and_member_role_delete_guard(self):
        self.grant()
        roles = self.get('system/roles').json()['results']
        assert all('created_at' in role for role in roles)
        response = self.client.post(
            '/api/mzs/v1/system/roles',
            {'key': 'reviewer', 'name': 'Reviewer'},
            format='json',
            HTTP_IDEMPOTENCY_KEY='create-reviewer',
        )
        self.assertEqual(response.status_code, 201)
        role = response.json()
        self.assertTrue(role['created_at'])
        other = get_user_model().objects.create_user('reviewer@example.test', 'pw')
        member = OrganizationMember.objects.create(organization=self.org, user=other)
        from mzs.access.models import MemberAccess, Role

        access, _ = MemberAccess.objects.get_or_create(member=member)
        access.roles.add(Role.objects.get(pk=role['id']))
        member_data = self.get(f'system/users/{member.pk}').json()
        self.assertTrue(member_data['created_at'])
        deleted = self.client.delete(
            f'/api/mzs/v1/system/roles/{role["id"]}',
            HTTP_IDEMPOTENCY_KEY='delete-reviewer',
            HTTP_IF_MATCH=f'"{role["version"]}"',
        )
        self.assertEqual(deleted.status_code, 409)
        self.assertEqual(deleted.json()['error']['code'], 'ROLE_HAS_MEMBERS')

    def invite(self):
        return self.client.post(
            '/api/mzs/v1/system/users',
            {'email': 'invited@example.test'},
            format='json',
            HTTP_IDEMPOTENCY_KEY='invite-new',
        )

    def test_new_member_gets_native_password_reset_email_once_after_commit(self):
        from django.core import mail

        self.grant()
        with self.captureOnCommitCallbacks(execute=True):
            response = self.invite()
            self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(response.status_code, 201)
        invited = get_user_model().objects.get(email='invited@example.test')
        self.assertFalse(invited.has_usable_password())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.invite().json(), response.json())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('invited@example.test', mail.outbox[0].to)
        self.assertTrue(mail.outbox[0].body)

    def test_invitation_is_discarded_when_replay_write_rolls_back(self):
        from django.core import mail
        from mzs.access.models import AccessReplay

        self.grant()
        with self.captureOnCommitCallbacks(execute=True):
            with patch.object(AccessReplay.objects, 'create', side_effect=RuntimeError('replay failed')):
                self.assertEqual(self.invite().status_code, 500)
        self.assertFalse(get_user_model().objects.filter(email='invited@example.test').exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_invitation_failure_is_logged_without_invalidating_creation(self):
        self.grant()
        with (
            patch('django.contrib.auth.forms.PasswordResetForm.save', side_effect=OSError('mail unavailable')),
            self.assertLogs('mzs.access.users_api', level='ERROR'),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.invite()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.invite().json(), response.json())

    def test_smtp_error_is_logged_after_commit(self):
        from smtplib import SMTPException

        self.grant()
        with (
            patch('django.core.mail.EmailMultiAlternatives.send', side_effect=SMTPException) as send,
            self.assertLogs('django.contrib.auth', level='ERROR'),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.invite()
            send.assert_not_called()
        send.assert_called_once()
        self.assertEqual(response.status_code, 201)

    def test_token_auth_checks_membership_and_roles(self):
        self.grant()
        self.org.jwt.legacy_api_tokens_enabled = True
        self.org.jwt.save(update_fields=['legacy_api_tokens_enabled'])
        token, _ = Token.objects.get_or_create(user=self.admin)
        client = APIClient(enforce_csrf_checks=True)
        client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
        self.assertEqual(client.get('/api/mzs/v1/system/roles').status_code, 200)
        response = client.patch('/api/mzs/v1/me/preferences', {'theme': 'light'}, format='json')
        self.assertEqual(response.status_code, 200)

    def test_jwt_policy_and_embed_scope(self):
        self.grant()
        self.org.jwt.api_tokens_enabled = True
        self.org.jwt.save(update_fields=['api_tokens_enabled'])
        token = AccessToken.for_user(self.admin)
        client = APIClient(enforce_csrf_checks=True)
        with patch('core.feature_flags.flag_set', return_value=True):
            client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
            self.assertEqual(client.get('/api/mzs/v1/system/roles').status_code, 200)
            self.assertEqual(
                client.patch('/api/mzs/v1/me/preferences', {'theme': 'light'}, format='json').status_code, 200
            )
            token['embed_project_id'] = 123
            client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
            self.assertEqual(client.get('/api/mzs/v1/system/roles').status_code, 403)
            self.assertEqual(client.get('/api/mzs/v1/me/access').status_code, 403)

    def test_role_create_replays_and_permissions_are_whitelisted(self):
        self.grant()
        path = '/api/mzs/v1/system/roles'
        data = {'key': 'read_only', 'name': 'Read only'}
        create = self.client.post(path, data, format='json', HTTP_IDEMPOTENCY_KEY='new-role')
        self.assertEqual(create.status_code, 201)
        replay = self.client.post(path, data, format='json', HTTP_IDEMPOTENCY_KEY='new-role')
        self.assertEqual(replay.json(), create.json())
        conflict = self.client.post(path, {**data, 'name': 'Changed'}, format='json', HTTP_IDEMPOTENCY_KEY='new-role')
        self.assertEqual(conflict.json()['error']['code'], 'IDEMPOTENCY_CONFLICT')
        update = self.client.put(
            f'{path}/{create.json()["id"]}/permissions',
            {'permission_codes': ['member']},
            format='json',
            HTTP_IF_MATCH='"1"',
        )
        self.assertEqual(update.status_code, 400)

    def test_project_scope_and_seeded_roles(self):
        from mzs.access.models import MemberAccess, Role
        from mzs.access.policy import has_capability, visible_projects
        from projects.tests.factories import ProjectFactory

        project = ProjectFactory(organization=self.org, created_by=self.admin)
        foreign_org = Organization.objects.create(title='Other')
        foreign = ProjectFactory(organization=foreign_org, created_by=self.admin)
        deleted = ProjectFactory(organization=self.org, created_by=self.admin, deleted_at=timezone.now())
        self.assertFalse(visible_projects(self.admin).exists())
        access = MemberAccess.objects.create(member=self.member)
        roles = Role.objects.filter(organization=self.org)
        access.roles.set([roles.get(key='annotator')])
        self.assertEqual(list(visible_projects(self.admin).values_list('pk', flat=True)), [project.pk])
        self.assertTrue(has_capability(self.admin, 'annotations.create', project.pk))
        self.assertFalse(has_capability(self.admin, 'projects.change', project.pk))
        self.assertFalse(has_capability(self.admin, 'projects.view', foreign.pk))
        self.assertFalse(has_capability(self.admin, 'projects.view', deleted.pk))
        access.roles.set([roles.get(key='manager')])
        self.assertTrue(has_capability(self.admin, 'projects.change', project.pk))
        self.assertFalse(has_capability(self.admin, 'system.users.manage'))
        access.roles.set([roles.get(key='admin')])
        self.assertTrue(has_capability(self.admin, 'system.users.manage'))

    @override_settings(MZS_ACCESS_ENFORCED=True)
    def test_sample_task_post_requires_project_change(self):
        from mzs.access.models import Role
        from projects.tests.factories import ProjectFactory

        access = self.grant()
        project = ProjectFactory(organization=self.org, created_by=self.admin)
        path = f'/api/projects/{project.pk}/sample-task/'
        payload = {'label_config': '<View><Text name="text" value="$text"/></View>'}
        access.roles.set([Role.objects.get(organization=self.org, key='annotator')])

        self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.post(path, payload, format='json').status_code, 403)

        access.roles.set([Role.objects.get(organization=self.org, key='manager')])
        self.assertEqual(self.client.post(path, payload, format='json').status_code, 200)

    @override_settings(MZS_ACCESS_ENFORCED=True)
    def test_data_manager_progress_counts_finished_tasks_for_the_whole_project(self):
        from projects.tests.factories import ProjectFactory
        from tasks.tests.factories import TaskFactory

        self.grant()
        project = ProjectFactory(organization=self.org, created_by=self.admin)
        TaskFactory.create_batch(10, project=project, is_labeled=True)
        TaskFactory.create_batch(8, project=project, is_labeled=False)

        path = '/api/dm/project/'
        for params in ({}, {'interaction': 'timer', 'include': 'finished_task_number'}):
            with self.subTest(params=params):
                response = self.client.get(path, {'project': project.pk, **params})
                self.assertEqual(response.status_code, 200)
                data = response.json()
                self.assertEqual(data['task_count'], 18)
                if not params:
                    self.assertEqual(data['queue_done'], 0)
                self.assertEqual(data['finished_task_number'], 10)

    def test_mapping_is_read_only(self):
        from mzs.access.models import MemberAccess

        output = StringIO()
        call_command('mzs_role_mapping', '--dry-run', '--organization-id', str(self.org.pk), stdout=output)
        self.assertEqual(
            [json.loads(line) for line in output.getvalue().splitlines()],
            [
                {
                    'organization_id': self.org.pk,
                    'member_id': self.member.pk,
                    'user_id': self.admin.pk,
                    'basis': 'organization_admin',
                    'proposed_role': 'admin',
                }
            ],
        )
        self.assertFalse(MemberAccess.objects.exists())
