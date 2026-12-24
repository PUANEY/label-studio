import importlib
import json
import os
from io import StringIO
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.apps import apps as global_apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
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

    def test_builtin_menu_hierarchy_matches_menu_tree_and_management_api(self):
        self.grant()
        managed = self.get('system/menus').json()['results']
        self.assertEqual([node['key'] for node in managed], [
            'home',
            'data',
            'projects',
            'model_management',
            'models',
            'delivery_management',
            'deliveries',
            'system',
            'system_users',
            'system_roles',
            'system_menus',
        ])
        by_key = {node['key']: node for node in managed}
        self.assertEqual(
            [node['key'] for node in managed if node['parent_id'] is None],
            ['home', 'data', 'model_management', 'delivery_management', 'system'],
        )
        expected_parents = {
            'home': None,
            'data': None,
            'projects': 'data',
            'model_management': None,
            'models': 'model_management',
            'delivery_management': None,
            'deliveries': 'delivery_management',
            'system': None,
            'system_users': 'system',
            'system_roles': 'system',
            'system_menus': 'system',
        }
        expected_orders = {
            'home': 10,
            'data': 20,
            'projects': 21,
            'model_management': 30,
            'models': 31,
            'delivery_management': 40,
            'deliveries': 41,
            'system': 90,
            'system_users': 91,
            'system_roles': 92,
            'system_menus': 93,
        }
        for key, parent_key in expected_parents.items():
            node = by_key[key]
            expected_parent = by_key[parent_key]['id'] if parent_key else None
            self.assertEqual(node['parent_id'], expected_parent, key)
            self.assertEqual(node['order'], expected_orders[key], key)
            self.assertTrue(node['system'], key)
            self.assertTrue(node['enabled'], key)
        for key in ('data', 'model_management', 'delivery_management', 'system'):
            node = by_key[key]
            self.assertEqual(node['type'], 'directory', key)
            self.assertIsNone(node['route_key'], key)
            self.assertIsNone(node['permission'], key)
        for key, permission in {
            'home': 'dashboard.view',
            'projects': 'projects.view',
            'models': 'models.view',
            'deliveries': 'deliveries.view',
            'system_users': 'system.users.manage',
            'system_roles': 'system.roles.manage',
            'system_menus': 'system.menus.manage',
        }.items():
            self.assertEqual(by_key[key]['type'], 'page', key)
            self.assertEqual(by_key[key]['permission'], permission, key)
            self.assertEqual(by_key[key]['route_key'], key, key)

        tree = self.get('me/access').json()['menu_tree']
        self.assertEqual([node['key'] for node in tree], [node['key'] for node in managed])
        for managed_node, tree_node in zip(managed, tree):
            for field in ('id', 'type', 'key', 'parent_id', 'title_zh', 'title_en', 'route_key', 'permission', 'order'):
                self.assertEqual(tree_node[field], managed_node[field], field)

    def test_builtin_directories_cannot_be_disabled_or_deleted(self):
        self.grant()
        menus = {node['key']: node for node in self.get('system/menus').json()['results']}
        for key in ('data', 'model_management', 'delivery_management', 'system'):
            with self.subTest(key=key):
                node = menus[key]
                path = f'/api/mzs/v1/system/menus/{node["id"]}'
                version = f'"{node["version"]}"'
                disabled = self.client.patch(path, {'enabled': False}, format='json', HTTP_IF_MATCH=version)
                self.assertEqual(disabled.status_code, 409)
                self.assertEqual(disabled.json()['error']['code'], 'SYSTEM_MENU_PROTECTED')
                deleted = self.client.delete(path, HTTP_IF_MATCH=version, HTTP_IDEMPOTENCY_KEY=f'disable-{key}')
                self.assertEqual(deleted.status_code, 409)
                self.assertEqual(deleted.json()['error']['code'], 'SYSTEM_MENU_PROTECTED')

    def test_menu_tree_rejects_invalid_structures_and_hidden_menu_does_not_change_access(self):
        from mzs.access.models import MemberAccess, Menu, Role

        self.grant()
        other = self._create_org('Foreign')
        foreign = Menu.objects.create(
            organization=other,
            key='foreign_dir',
            type='directory',
            title_zh='外部',
            title_en='Foreign',
            order=1,
        )
        base = {
            'type': 'page',
            'key': 'custom_deliveries',
            'parent_id': None,
            'title_zh': '自定义交付',
            'title_en': 'Custom deliveries',
            'route_key': 'deliveries',
            'permission': 'deliveries.view',
            'order': 200,
            'enabled': True,
        }

        def post(data, key):
            return self.client.post(
                '/api/mzs/v1/system/menus', data, format='json', HTTP_IDEMPOTENCY_KEY=key
            )

        for label, data, field in (
            ('external route', {**base, 'key': 'external', 'route_key': 'https://evil.example'}, 'route_key'),
            ('page without route', {**base, 'key': 'missing-route', 'route_key': None}, 'route_key'),
            ('directory with route', {**base, 'key': 'directory-route', 'type': 'directory'}, 'route_key'),
            ('foreign parent', {**base, 'key': 'foreign-parent', 'parent_id': foreign.pk}, 'parent_id'),
        ):
            with self.subTest(label=label):
                response = post(data, f'menu-{label}')
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()['error']['code'], 'INVALID_PARAMETER')
                self.assertIn(field, response.json()['error']['fields'])

        created = post(base, 'menu-custom')
        self.assertEqual(created.status_code, 201, created.json())
        custom = created.json()
        duplicate = post(
            {**base, 'route_key': 'projects', 'permission': 'projects.view'},
            'menu-duplicate',
        )
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn('key', duplicate.json()['error']['fields'])

        parent = post(
            {
                **base,
                'type': 'directory',
                'key': 'custom_dir',
                'route_key': None,
                'permission': None,
                'order': 201,
            },
            'menu-parent',
        ).json()
        child = post({**base, 'key': 'custom_child', 'parent_id': parent['id']}, 'menu-child').json()
        cycle = self.client.patch(
            f'/api/mzs/v1/system/menus/{parent["id"]}',
            {'parent_id': child['id']},
            format='json',
            HTTP_IF_MATCH=f'"{parent["version"]}"',
        )
        self.assertEqual(cycle.status_code, 400)
        self.assertIn('parent_id', cycle.json()['error']['fields'])
        nonempty = self.client.delete(
            f'/api/mzs/v1/system/menus/{parent["id"]}',
            HTTP_IF_MATCH=f'"{parent["version"]}"',
            HTTP_IDEMPOTENCY_KEY='menu-delete-parent',
        )
        self.assertEqual(nonempty.status_code, 409)
        self.assertEqual(nonempty.json()['error']['code'], 'MENU_NOT_EMPTY')
        self.assertEqual(
            self.client.delete(
                f'/api/mzs/v1/system/menus/{child["id"]}',
                HTTP_IF_MATCH=f'"{child["version"]}"',
                HTTP_IDEMPOTENCY_KEY='menu-delete-child',
            ).status_code,
            204,
        )
        self.assertEqual(
            self.client.delete(
                f'/api/mzs/v1/system/menus/{parent["id"]}',
                HTTP_IF_MATCH=f'"{parent["version"]}"',
                HTTP_IDEMPOTENCY_KEY='menu-delete-parent-empty',
            ).status_code,
            204,
        )

        bad_type = self.client.patch(
            f'/api/mzs/v1/system/menus/{custom["id"]}',
            {'type': 'button'},
            format='json',
            HTTP_IF_MATCH=f'"{custom["version"]}"',
        )
        self.assertEqual(bad_type.status_code, 400)
        self.assertIn('route_key', bad_type.json()['error']['fields'])
        disabled = self.client.patch(
            f'/api/mzs/v1/system/menus/{custom["id"]}',
            {'enabled': False},
            format='json',
            HTTP_IF_MATCH=f'"{custom["version"]}"',
        )
        self.assertEqual(disabled.status_code, 200)
        self.assertNotIn('custom_deliveries', [node['key'] for node in self.get('me/access').json()['menu_tree']])
        self.assertEqual(self.get('deliveries').status_code, 200)

        MemberAccess.objects.get(member=self.member).roles.set(
            [Role.objects.get(organization=self.org, key='annotator')]
        )
        self.assertNotIn('custom_deliveries', [node['key'] for node in self.get('me/access').json()['menu_tree']])
        self.assertEqual(self.get('deliveries').status_code, 403)

    def test_user_management_role_assignment_requires_role_capability_and_audits(self):
        from mzs.access.models import AccessAudit, MemberAccess, Role

        self.grant()
        user_manager = Role.objects.create(
            organization=self.org,
            key='user_manager',
            name='User manager',
            permission_codes=['system.users.manage'],
        )
        MemberAccess.objects.get(member=self.member).roles.set([user_manager])
        self.assertEqual(self.get('system/users').status_code, 200)
        self.assertEqual(self.get('system/roles').status_code, 403)
        self.assertEqual(self.get('system/menus').status_code, 403)

        created = self.client.post(
            '/api/mzs/v1/system/users',
            {'email': 'staff@example.test'},
            format='json',
            HTTP_IDEMPOTENCY_KEY='staff-invite',
        )
        self.assertEqual(created.status_code, 201, created.json())
        target_id = created.json()['member_id']
        target_version = created.json()['version']
        audit = AccessAudit.objects.get(organization=self.org, action='member.create')
        self.assertEqual(audit.actor_id, self.admin.pk)
        self.assertIsNone(audit.before)
        self.assertEqual(audit.after['email'], 'staff@example.test')

        roles = {role.key: role for role in Role.objects.filter(organization=self.org)}
        denied = self.client.patch(
            f'/api/mzs/v1/system/users/{target_id}',
            {'role_ids': [roles['annotator'].pk]},
            format='json',
            HTTP_IF_MATCH=f'"{target_version}"',
        )
        self.assertEqual(denied.status_code, 403)

        MemberAccess.objects.get(member=self.member).roles.set([roles['admin']])
        allowed = self.client.patch(
            f'/api/mzs/v1/system/users/{target_id}',
            {'role_ids': [roles['annotator'].pk]},
            format='json',
            HTTP_IF_MATCH=f'"{target_version}"',
        )
        self.assertEqual(allowed.status_code, 200, allowed.json())
        self.assertEqual(allowed.json()['role_ids'], [roles['annotator'].pk])
        update = AccessAudit.objects.filter(organization=self.org, action='member.update').get()
        self.assertEqual(update.actor_id, self.admin.pk)
        self.assertEqual(update.before['role_ids'], [])
        self.assertEqual(update.after['role_ids'], [roles['annotator'].pk])

    def test_menu_tree_filters_directories_by_visible_children(self):
        from mzs.access.models import MemberAccess, Role

        access = self.grant()
        annotator = Role.objects.get(organization=self.org, key='annotator')
        access.roles.set([annotator])
        tree = self.get('me/access').json()['menu_tree']
        self.assertEqual([node['key'] for node in tree], ['home', 'data', 'projects'])
        data = next(node for node in tree if node['key'] == 'data')
        projects = next(node for node in tree if node['key'] == 'projects')
        self.assertEqual(projects['parent_id'], data['id'])

        manager = Role.objects.get(organization=self.org, key='manager')
        access.roles.set([manager])
        visible = self.get('me/access').json()
        tree = visible['menu_tree']
        keys = [node['key'] for node in tree]
        self.assertEqual(
            keys,
            ['home', 'data', 'projects', 'model_management', 'models', 'delivery_management', 'deliveries'],
        )
        delivery = next(node for node in tree if node['key'] == 'delivery_management')
        deliveries = next(node for node in tree if node['key'] == 'deliveries')
        self.assertEqual(deliveries['parent_id'], delivery['id'])
        model_management = next(node for node in tree if node['key'] == 'model_management')
        models = next(node for node in tree if node['key'] == 'models')
        self.assertEqual(models['parent_id'], model_management['id'])
        self.assertNotIn('models.manage', visible['permissions'])
        self.assertIn('models.view', visible['permissions'])

        model_role = Role.objects.create(
            organization=self.org,
            key='model_viewer',
            name='Model viewer',
            permission_codes=['dashboard.view', 'models.view'],
        )
        access.roles.set([model_role])
        tree = self.get('me/access').json()['menu_tree']
        self.assertEqual([node['key'] for node in tree], ['home', 'model_management', 'models'])
        model_management = next(node for node in tree if node['key'] == 'model_management')
        models = next(node for node in tree if node['key'] == 'models')
        self.assertEqual(models['parent_id'], model_management['id'])

    def _run_menu_migration(self, migration_name, function_name, **kwargs):
        from django.db import connection
        from django.apps import apps as global_apps
        from importlib import import_module
        from types import SimpleNamespace

        migration = import_module(f'mzs.migrations.{migration_name}')
        getattr(migration, function_name)(global_apps, SimpleNamespace(connection=connection), **kwargs)

    def _legacy_0017_module(self):
        import importlib.util
        from pathlib import Path

        path = Path(__file__).with_name('fixtures') / 'legacy_0017_menu_directories.py'
        spec = importlib.util.spec_from_file_location('mzs.tests.legacy_0017_menu_directories', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _create_org(self, title='Extra'):
        user = get_user_model().objects.create_user(
            f'{title.lower().replace(" ", "-")}-{id(self)}-{Organization.objects.count()}@example.test',
            'password',
        )
        org = Organization.objects.create(title=title, created_by=user)
        OrganizationMember.objects.create(organization=org, user=user)
        from mzs.access.models import Menu

        Menu.objects.filter(organization_id=org.pk).delete()
        return org

    @staticmethod
    def _menu_snapshot(row):
        return {
            'id': row.pk,
            'type': row.type,
            'key': row.key,
            'parent_id': row.parent_id,
            'title_zh': row.title_zh,
            'title_en': row.title_en,
            'route_key': row.route_key,
            'permission': row.permission,
            'order': row.order,
            'enabled': row.enabled,
            'system': row.system,
            'version': row.version,
        }

    def _seed_legacy_builtin_rows(self, org, *, models_permission='models.manage'):
        from mzs.access.models import Menu

        legacy = self._legacy_0017_module()
        Menu.objects.filter(organization_id=org.pk).delete()
        rows = {}
        for spec in legacy.BUILTIN_MENUS:
            permission = models_permission if spec['key'] == 'models' else spec['permission']
            rows[spec['key']] = Menu.objects.create(
                organization_id=org.pk,
                key=spec['key'],
                type=spec['menu_type'],
                parent=None,
                title_zh=spec['title_zh'],
                title_en=spec['title_en'],
                route_key=spec['route_key'],
                permission=permission,
                order=spec['order'],
                enabled=True,
                system=True,
                version=1,
            )
        return rows

    def _pre0017_audit(self, org, row, when):
        from mzs.access.models import AccessAudit

        audit = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.update',
            object_id=row.pk,
            before=None,
            after=self._menu_snapshot(row),
            access_version=row.version,
        )
        AccessAudit.objects.filter(pk=audit.pk).update(created_at=when)
        return audit

    def _record_menu_migration(self, name, applied_at):
        from django.db.migrations.recorder import MigrationRecorder

        recorder = MigrationRecorder(connection)
        recorder.migration_qs.update_or_create(
            app='mzs', name=name, defaults={'applied': applied_at}
        )

    def test_menu_directory_migration_is_idempotent_and_preserves_existing_rows(self):
        from mzs.access.models import Menu

        legacy = self._legacy_0017_module()
        rows = self._seed_legacy_builtin_rows(self.org)
        # Emulate the pre-0016 flat page shape for this test's existing rows.
        for key in ('home', 'projects', 'models', 'deliveries', 'system_users', 'system_roles', 'system_menus'):
            row = rows[key]
            row.parent = None
            row.system = True
            row.save(update_fields=['parent', 'system'])

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        self.assertEqual(Menu.objects.filter(organization_id=self.org.pk).count(), 11)
        nodes = {node.key: node for node in Menu.objects.filter(organization_id=self.org.pk)}
        self.assertEqual(nodes['data'].type, 'directory')
        self.assertIsNone(nodes['data'].parent_id)
        self.assertEqual(nodes['projects'].parent_id, nodes['data'].pk)
        self.assertEqual(nodes['model_management'].type, 'directory')
        self.assertEqual(nodes['models'].parent_id, nodes['model_management'].pk)
        self.assertEqual(nodes['delivery_management'].type, 'directory')
        self.assertEqual(nodes['deliveries'].parent_id, nodes['delivery_management'].pk)
        self.assertEqual(nodes['system_users'].parent_id, nodes['system'].pk)
        self.assertEqual(nodes['system_roles'].parent_id, nodes['system'].pk)
        self.assertEqual(nodes['system_menus'].parent_id, nodes['system'].pk)
        self.assertEqual(nodes['projects'].title_zh, '项目')
        self.assertEqual(nodes['models'].title_zh, '模型')
        self.assertEqual(nodes['models'].route_key, 'models')
        # Legacy models.manage is preserved by 0017 itself; only 0018 audits it.
        self.assertEqual(nodes['models'].permission, 'models.manage')
        self.assertEqual(nodes['projects'].permission, 'projects.view')
        for spec in legacy.BUILTIN_MENUS:
            if spec['key'] == 'models':
                continue
            self.assertEqual(nodes[spec['key']].route_key, spec['route_key'])

        snapshots = {node.pk: self._menu_snapshot(node) for node in Menu.objects.filter(organization_id=self.org.pk)}
        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')
        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')
        current = {node.pk: self._menu_snapshot(node) for node in Menu.objects.filter(organization_id=self.org.pk)}
        self.assertEqual(current, snapshots)

    def test_menu_migration_never_adopts_same_key_custom_rows(self):
        from mzs.access.models import Menu

        from mzs.access.models import Menu

        Menu.objects.filter(organization_id=self.org.pk).delete()
        legacy = self._legacy_0017_module()
        custom_titles = {
            'data': '客户数据',
            'projects': '客户项目',
            'models': '客户模型',
            'deliveries': '客户交付',
            'system': '客户系统',
        }
        for key, title in custom_titles.items():
            Menu.objects.create(
                organization_id=self.org.pk,
                key=key,
                type='directory' if key in {'data', 'system'} else 'page',
                title_zh=title,
                title_en='Customer',
                route_key=None if key in {'data', 'system'} else key,
                permission='custom.menu',
                order=77,
                enabled=False,
                system=False,
                version=5,
            )

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        for key, title in custom_titles.items():
            with self.subTest(key=key):
                row = Menu.objects.get(organization_id=self.org.pk, key=key)
                self.assertEqual(row.title_zh, title)
                self.assertEqual(row.permission, 'custom.menu')
                self.assertEqual(row.order, 77)
                self.assertFalse(row.enabled)
                self.assertFalse(row.system)
                self.assertEqual(row.version, 5)
        builtins = Menu.objects.filter(organization_id=self.org.pk, system=True)
        self.assertEqual(builtins.count(), 11)
        builtin_nodes = {}
        for spec in legacy.BUILTIN_MENUS:
            candidates = [
                row for row in builtins
                if row.key == spec['key'] or row.key.startswith(f"{spec['key']}__mzs_builtin")
            ]
            self.assertEqual(len(candidates), 1, spec['key'])
            builtin_nodes[spec['key']] = candidates[0]
        for spec in legacy.BUILTIN_MENUS:
            with self.subTest(spec=spec['key']):
                row = builtin_nodes[spec['key']]
                self.assertEqual(row.type, spec['menu_type'])
                self.assertEqual(
                    row.parent_id,
                    builtin_nodes[spec['parent_key']].pk if spec['parent_key'] else None,
                )
                self.assertEqual(row.order, spec['order'])
                self.assertEqual(row.title_zh, spec['title_zh'])
                self.assertEqual(row.route_key, spec['route_key'])
                expected_permission = 'models.view' if spec['key'] == 'models' else spec['permission']
                self.assertEqual(row.permission, expected_permission)

    def test_menu_migration_preserves_existing_builtin_fields_permissions_and_enabled(self):
        from mzs.access.models import Menu

        rows = self._seed_legacy_builtin_rows(self.org)
        models_row = rows['models']
        models_row.title_zh = '模型中心'
        models_row.title_en = 'Model Center'
        models_row.permission = 'models.bind'
        models_row.enabled = False
        models_row.order = 31
        models_row.save()
        data_row = rows['data']
        data_row.title_zh = '数据接入'
        data_row.title_en = 'Data'
        data_row.permission = 'custom.data'
        data_row.enabled = False
        data_row.save()
        system_row = rows['system']
        system_row.title_zh = '系统设置'
        system_row.title_en = 'Settings'
        system_row.save()
        original_versions = {key: row.version for key, row in rows.items()}

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        for key in ('home', 'model_management', 'delivery_management', 'system'):
            row = Menu.objects.get(organization_id=self.org.pk, key=key)
            self.assertEqual(row.version, original_versions[key])
        models_row.refresh_from_db()
        self.assertEqual(models_row.title_zh, '模型中心')
        self.assertEqual(models_row.title_en, 'Model Center')
        self.assertEqual(models_row.route_key, 'models')
        self.assertEqual(models_row.permission, 'models.bind')
        self.assertFalse(models_row.enabled)
        self.assertTrue(models_row.system)
        self.assertEqual(models_row.parent_id, Menu.objects.get(organization_id=self.org.pk, key='model_management').pk)
        self.assertEqual(models_row.order, 31)
        data_row.refresh_from_db()
        self.assertEqual(data_row.type, 'directory')
        self.assertEqual(data_row.title_zh, '数据接入')
        self.assertEqual(data_row.route_key, None)
        self.assertEqual(data_row.permission, 'custom.data')
        self.assertFalse(data_row.enabled)
        self.assertEqual(data_row.order, 20)
        system_row.refresh_from_db()
        self.assertEqual(system_row.title_zh, '系统设置')
        self.assertEqual(system_row.title_en, 'Settings')
        self.assertEqual(system_row.route_key, None)
        self.assertEqual(system_row.order, 90)

    def test_menu_migration_preserves_restricted_parent_and_empty_permission_visibility(self):
        from mzs.access.models import Menu

        rows = self._seed_legacy_builtin_rows(self.org)
        rows['projects'].permission = None
        rows['projects'].save(update_fields=['permission'])
        rows['model_management'].permission = 'models.restricted'
        rows['model_management'].save(update_fields=['permission'])
        rows['models'].permission = None
        rows['models'].save(update_fields=['permission'])

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        projects = Menu.objects.get(organization_id=self.org.pk, key='projects')
        management = Menu.objects.get(organization_id=self.org.pk, key='model_management')
        models_row = Menu.objects.get(organization_id=self.org.pk, key='models')
        data_node = Menu.objects.get(organization_id=self.org.pk, key='data')
        self.assertEqual(projects.parent_id, data_node.pk)
        self.assertIsNone(projects.permission)
        self.assertEqual(management.permission, 'models.restricted')
        self.assertIsNone(models_row.permission)
        self.assertEqual(models_row.parent_id, management.pk)

        from mzs.access.models import Role

        access = self.grant()
        limited = Role.objects.create(
            organization=self.org,
            key='limited_menu_test',
            name='Limited',
            permission_codes=['projects.view'],
            system=False,
            enabled=True,
        )
        access.roles.set([limited])
        response = self.get('me/access')
        self.assertEqual(response.status_code, 200)
        menu_tree = response.json()['menu_tree']
        tree_titles = [item['title_zh'] for item in menu_tree]
        self.assertIn('数据接入', tree_titles)
        self.assertIn('项目', tree_titles)
        self.assertNotIn('模型管理', tree_titles)
        projects_node = next(item for item in menu_tree if item['title_zh'] == '项目')
        self.assertEqual(projects_node['id'], projects.pk)
        self.assertEqual(projects_node['parent_id'], data_node.pk)
        self.assertEqual(projects_node['permission'], None)

    def test_menu_migration_matches_changed_key_by_route_or_unique_directory_in_place(self):
        from mzs.access.models import Menu

        legacy = self._legacy_0017_module()
        rows = self._seed_legacy_builtin_rows(self.org)
        models_row = rows['models']
        models_row.key = 'legacy_models'
        models_row.title_zh = '旧模型菜单'
        models_row.permission = 'models.bind'
        models_row.save(update_fields=['key', 'title_zh', 'permission'])
        data_row = rows['data']
        data_row.key = 'legacy_data'
        data_row.title_zh = '旧数据目录'
        data_row.save(update_fields=['key', 'title_zh'])
        system_row = rows['system']
        system_row.title_zh = '旧系统目录'
        system_row.title_en = 'Legacy System'
        system_row.save(update_fields=['title_zh', 'title_en'])

        original_models_pk = models_row.pk
        original_data_pk = data_row.pk
        original_system_pk = system_row.pk
        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        models_row.refresh_from_db()
        data_row.refresh_from_db()
        system_row.refresh_from_db()
        self.assertEqual(models_row.pk, original_models_pk)
        self.assertEqual(models_row.key, 'legacy_models')
        self.assertEqual(models_row.title_zh, '旧模型菜单')
        self.assertEqual(models_row.route_key, 'models')
        self.assertEqual(models_row.permission, 'models.bind')
        self.assertEqual(models_row.parent_id, Menu.objects.get(organization_id=self.org.pk, key='model_management').pk)
        self.assertEqual(data_row.pk, original_data_pk)
        self.assertEqual(data_row.key, 'legacy_data')
        self.assertEqual(data_row.title_zh, '旧数据目录')
        self.assertEqual(data_row.type, 'directory')
        self.assertEqual(data_row.parent_id, None)
        self.assertEqual(data_row.order, 20)
        self.assertEqual(system_row.pk, original_system_pk)
        self.assertEqual(system_row.title_zh, '旧系统目录')
        self.assertEqual(system_row.title_en, 'Legacy System')
        self.assertEqual(system_row.type, 'directory')
        self.assertEqual(system_row.order, 90)
        self.assertEqual(Menu.objects.filter(organization_id=self.org.pk).count(), 11)

    def test_menu_migration_reports_key_route_conflicts_per_organization(self):
        from mzs.access.models import AccessAudit, Menu

        conflict_org = self._create_org('ConflictOrg')
        rows = self._seed_legacy_builtin_rows(conflict_org)
        projects = rows['projects']
        models_row = rows['models']
        projects.route_key, models_row.route_key = 'models', 'projects'
        projects.save(update_fields=['route_key'])
        models_row.save(update_fields=['route_key'])
        before_projects = self._menu_snapshot(projects)
        before_models = self._menu_snapshot(models_row)
        healthy_org = self._create_org('HealthyOrg')

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        projects.refresh_from_db()
        models_row.refresh_from_db()
        self.assertEqual(self._menu_snapshot(projects), before_projects)
        self.assertEqual(self._menu_snapshot(models_row), before_models)
        self.assertEqual(Menu.objects.filter(organization_id=conflict_org.pk).count(), 11)
        reviews = AccessAudit.objects.filter(
            organization_id=conflict_org.pk,
            action='menu.migration_review',
        )
        self.assertTrue(reviews.filter(object_id=projects.pk).exists())
        self.assertTrue(reviews.filter(object_id=models_row.pk).exists())
        review_text = ' '.join(str(item.after) for item in reviews)
        self.assertIn('key', review_text)
        self.assertIn('route', review_text)
        self.assertEqual(Menu.objects.filter(organization_id=healthy_org.pk, system=True).count(), 11)

    def test_menu_migration_duplicate_route_isolated_and_reports_all_row_ids(self):
        from mzs.access.models import AccessAudit, Menu

        first_org = self._create_org('DuplicateRouteA')
        second_org = self._create_org('DuplicateRouteB')
        first = Menu.objects.create(
            organization_id=first_org.pk,
            key='model_a',
            type='page',
            title_zh='模型甲',
            title_en='Model A',
            route_key='models',
            permission='models.view',
            order=31,
            enabled=True,
            system=True,
        )
        second = Menu.objects.create(
            organization_id=first_org.pk,
            key='model_b',
            type='page',
            title_zh='模型乙',
            title_en='Model B',
            route_key='models',
            permission='models.view',
            order=32,
            enabled=True,
            system=True,
        )
        single = Menu.objects.create(
            organization_id=second_org.pk,
            key='legacy_models',
            type='page',
            title_zh='模型',
            title_en='Models',
            route_key='models',
            permission='models.view',
            order=31,
            enabled=True,
            system=True,
        )
        before = {row.pk: self._menu_snapshot(row) for row in (first, second, single)}

        # Direct resolver is organization-scoped and reports both duplicate row IDs.
        m0017 = importlib.import_module('mzs.migrations.0017_menu_directories')
        with self.assertRaises(m0017.MenuIdentityConflict) as caught:
            m0017._resolve_builtin_identities(
                first_org.pk,
                list(Menu.objects.filter(organization_id=first_org.pk)),
                {},
            )
        message = str(caught.exception)
        self.assertIn(f'organization_id={first_org.pk}', message)
        self.assertIn(str(first.pk), message)
        self.assertIn(str(second.pk), message)
        mapping = m0017._resolve_builtin_identities(
            second_org.pk,
            list(Menu.objects.filter(organization_id=second_org.pk)),
            {},
        )
        self.assertEqual(mapping['models'].pk, single.pk)
        for row in (first, second, single):
            row.refresh_from_db()
            self.assertEqual(self._menu_snapshot(row), before[row.pk])

        # The migration skips the conflicted organization but still migrates others.
        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')
        for row in (first, second):
            row.refresh_from_db()
            self.assertEqual(self._menu_snapshot(row), before[row.pk])
        single.refresh_from_db()
        self.assertEqual(single.key, 'legacy_models')
        self.assertTrue(AccessAudit.objects.filter(organization_id=first_org.pk, action='menu.migration_review').exists())
        self.assertTrue(Menu.objects.filter(organization_id=second_org.pk, system=True).count() == 11)
        self.assertTrue(Menu.objects.filter(organization_id=second_org.pk, key='legacy_models', system=True).exists())

    def test_0018_restores_pre0017_audit_damage_and_preserves_unproven_rows(self):
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('LegacyRestore')
        custom_data = Menu.objects.create(
            organization_id=org.pk,
            key='data',
            type='directory',
            parent=None,
            title_zh='客户数据',
            title_en='Customer Data',
            route_key=None,
            permission='custom.data',
            order=7,
            enabled=False,
            system=False,
            version=4,
        )
        projects = Menu.objects.create(
            organization_id=org.pk,
            key='projects',
            type='page',
            parent=None,
            title_zh='项目',
            title_en='Projects',
            route_key='projects',
            permission=None,
            order=21,
            enabled=False,
            system=True,
            version=2,
        )
        system_row = Menu.objects.create(
            organization_id=org.pk,
            key='system',
            type='directory',
            parent=None,
            title_zh='客户系统',
            title_en='Customer System',
            route_key=None,
            permission='custom.system',
            order=5,
            enabled=True,
            system=True,
            version=3,
        )
        models_row = Menu.objects.create(
            organization_id=org.pk,
            key='models',
            type='page',
            parent=None,
            title_zh='客户模型',
            title_en='Customer Models',
            route_key='models',
            permission='models.manage',
            order=31,
            enabled=True,
            system=True,
            version=1,
        )
        cutoff = timezone.now() + timedelta(seconds=2)
        for row in (custom_data, projects, system_row):
            self._pre0017_audit(org, row, cutoff - timedelta(seconds=10))

        legacy = self._legacy_0017_module()
        legacy.upgrade_builtin_menus(global_apps, SimpleNamespace(connection=connection))

        custom_data.refresh_from_db()
        self.assertTrue(custom_data.system)
        self.assertEqual(custom_data.title_zh, '数据接入')
        projects.refresh_from_db()
        self.assertEqual(projects.permission, 'projects.view')
        system_row.refresh_from_db()
        self.assertEqual(system_row.title_zh, '系统管理')
        self.assertEqual(system_row.order, 90)
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.manage')

        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff,
        )

        custom_data.refresh_from_db()
        self.assertFalse(custom_data.system)
        self.assertEqual(custom_data.title_zh, '客户数据')
        self.assertEqual(custom_data.permission, 'custom.data')
        self.assertEqual(custom_data.order, 7)
        self.assertFalse(custom_data.enabled)
        projects.refresh_from_db()
        self.assertIsNone(projects.permission)
        self.assertFalse(projects.enabled)
        system_row.refresh_from_db()
        self.assertEqual(system_row.title_zh, '客户系统')
        self.assertEqual(system_row.title_en, 'Customer System')
        self.assertEqual(system_row.permission, 'custom.system')
        self.assertEqual(system_row.order, 5)
        models_row.refresh_from_db()
        self.assertEqual(models_row.title_zh, '客户模型')
        self.assertEqual(models_row.permission, 'models.manage')

        builtin_data = Menu.objects.get(organization_id=org.pk, key='data__mzs_builtin')
        self.assertTrue(builtin_data.system)
        projects.refresh_from_db()
        self.assertEqual(projects.parent_id, builtin_data.pk)
        journals = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_0018_repair',
        )
        self.assertGreaterEqual(journals.filter(object_id=custom_data.pk).count(), 1)
        self.assertGreaterEqual(journals.filter(object_id=projects.pk).count(), 1)
        self.assertGreaterEqual(journals.filter(object_id=system_row.pk).count(), 1)
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=models_row.pk,
            ).exists()
        )

        # Re-running the forward repair (0019) is idempotent, including restored order.
        before_repeat = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        journal_count = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_0019_repair',
        ).count()
        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        after_repeat = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self.assertEqual(after_repeat, before_repeat)
        self.assertEqual(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0019_repair',
            ).count(),
            journal_count,
        )

    def test_model_menu_permission_0018_requires_audited_default_seed_or_confirmation(self):
        from mzs.access.models import AccessAudit, Menu

        proven_org = self._create_org('ProvenDefault')
        proven_rows = self._seed_legacy_builtin_rows(proven_org)
        proven_models = proven_rows['models']
        AccessAudit.objects.create(
            organization_id=proven_org.pk,
            actor=None,
            action='menu.seed_default',
            object_id=proven_models.pk,
            before=None,
            after=self._menu_snapshot(proven_models),
            access_version=proven_models.version,
        )
        unknown_org = self._create_org('UnknownSource')
        unknown_rows = self._seed_legacy_builtin_rows(unknown_org)
        unknown_models = unknown_rows['models']
        AccessAudit.objects.create(
            organization_id=unknown_org.pk,
            actor=None,
            action='menu.create',
            object_id=unknown_models.pk,
            before=None,
            after=self._menu_snapshot(unknown_models),
            access_version=unknown_models.version,
        )
        custom_org = self._create_org('CustomPermission')
        custom_rows = self._seed_legacy_builtin_rows(custom_org)
        custom_models = custom_rows['models']
        AccessAudit.objects.create(
            organization_id=custom_org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=custom_models.pk,
            before={'permission': 'models.view'},
            after={'permission': 'models.manage'},
            access_version=custom_models.version,
        )

        self._run_menu_migration('0018_model_menu_permission', 'repair_existing_builtin_menus')

        proven_models.refresh_from_db()
        self.assertEqual(proven_models.permission, 'models.view')
        unknown_models.refresh_from_db()
        self.assertEqual(unknown_models.permission, 'models.manage')
        custom_models.refresh_from_db()
        self.assertEqual(custom_models.permission, 'models.manage')
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=unknown_org.pk,
                action='menu.migration_review',
                object_id=unknown_models.pk,
            ).exists()
        )
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=custom_org.pk,
                action='menu.migration_review',
                object_id=custom_models.pk,
            ).exists()
        )

        # Explicit operator confirmation converts only the named row.
        m0017 = importlib.import_module('mzs.migrations.0017_menu_directories')
        m0017.upgrade_builtin_menus(
            global_apps,
            SimpleNamespace(connection=connection),
            model_permission_repair='audit',
            confirmed_model_permission_row_ids=[unknown_models.pk],
        )
        unknown_models.refresh_from_db()
        self.assertEqual(unknown_models.permission, 'models.view')
        custom_models.refresh_from_db()
        self.assertEqual(custom_models.permission, 'models.manage')

    def test_menu_legacy_repair_audit_plan_and_rollback_are_journaled(self):
        import tempfile
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('ManualPlan')
        custom_data = Menu.objects.create(
            organization_id=org.pk,
            key='data',
            type='directory',
            parent=None,
            title_zh='客户数据',
            title_en='Customer Data',
            route_key=None,
            permission='custom.data',
            order=7,
            enabled=False,
            system=False,
            version=4,
        )
        cutoff = timezone.now() + timedelta(seconds=2)
        self._pre0017_audit(org, custom_data, cutoff - timedelta(seconds=10))
        legacy = self._legacy_0017_module()
        legacy.upgrade_builtin_menus(global_apps, SimpleNamespace(connection=connection))
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff,
        )
        custom_data.refresh_from_db()
        self.assertFalse(custom_data.system)
        journal = AccessAudit.objects.get(
            organization_id=org.pk,
            object_id=custom_data.pk,
            action='menu.migration_0018_repair',
        )

        audit_output = StringIO()
        call_command(
            'mzs_menu_legacy_repair',
            'audit',
            '--organization-id',
            str(org.pk),
            stdout=audit_output,
        )
        audit_result = json.loads(audit_output.getvalue())
        self.assertEqual(audit_result['organizations'][0]['organization_id'], org.pk)
        self.assertIn('damaged_rows', audit_result['organizations'][0])
        self.assertIn('journals', audit_result['organizations'][0])

        # Dry-run rollback leaves the repaired row in place.
        rollback_dry = StringIO()
        call_command(
            'mzs_menu_legacy_repair',
            'rollback',
            '--journal-id',
            str(journal.pk),
            '--dry-run',
            stdout=rollback_dry,
        )
        custom_data.refresh_from_db()
        self.assertFalse(custom_data.system)

        rollback_real = StringIO()
        call_command(
            'mzs_menu_legacy_repair',
            'rollback',
            '--journal-id',
            str(journal.pk),
            stdout=rollback_real,
        )
        custom_data.refresh_from_db()
        self.assertTrue(custom_data.system)
        self.assertEqual(custom_data.title_zh, '数据接入')

        # Explicit plan repairs a single row and writes a rollback journal.
        plan = {
            'repairs': [
                {
                    'organization_id': org.pk,
                    'row_id': custom_data.pk,
                    'expected_version': custom_data.version,
                    'expected_after': {'system': True, 'title_zh': '数据接入'},
                    'fields': {'title_zh': '客户数据', 'system': False, 'permission': 'custom.data'},
                }
            ]
        }
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as handle:
            json.dump(plan, handle)
            plan_path = handle.name
        try:
            repair_dry = StringIO()
            call_command(
                'mzs_menu_legacy_repair',
                'repair',
                '--plan-file',
                plan_path,
                '--dry-run',
                stdout=repair_dry,
            )
            custom_data.refresh_from_db()
            self.assertTrue(custom_data.system)

            repair_out = StringIO()
            call_command(
                'mzs_menu_legacy_repair',
                'repair',
                '--plan-file',
                plan_path,
                stdout=repair_out,
            )
        finally:
            os.unlink(plan_path)
        custom_data.refresh_from_db()
        self.assertFalse(custom_data.system)
        self.assertEqual(custom_data.title_zh, '客户数据')
        self.assertEqual(custom_data.permission, 'custom.data')
        manual_journal = AccessAudit.objects.filter(
            organization_id=org.pk,
            object_id=custom_data.pk,
            action='menu.migration_manual_repair',
        ).latest('pk')
        call_command(
            'mzs_menu_legacy_repair',
            'rollback',
            '--journal-id',
            str(manual_journal.pk),
            stdout=StringIO(),
        )
        custom_data.refresh_from_db()
        self.assertTrue(custom_data.system)
        self.assertEqual(custom_data.title_zh, '数据接入')

    def test_model_menu_permission_forward_migration_0018(self):
        from mzs.access.models import Menu

        # The original 0017 is forward-only on an existing database; emulate that
        # state by seeding the pre-0018 built-in rows, then run 0018's function.
        rows = self._seed_legacy_builtin_rows(self.org)
        models_row = rows['models']
        self.assertEqual(models_row.permission, 'models.manage')
        self._run_menu_migration('0018_model_menu_permission', 'repair_existing_builtin_menus')
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.manage')

        custom_org = self._create_org('CustomMenuModel')
        Menu.objects.filter(organization_id=custom_org.pk).delete()
        custom_models = Menu.objects.create(
            organization_id=custom_org.pk,
            key='models',
            type='page',
            title_zh='客户模型',
            title_en='Customer Models',
            route_key='models',
            permission='models.bind',
            order=31,
            enabled=True,
            system=True,
            version=2,
        )
        same_key_org = self._create_org('CustomSameKey')
        Menu.objects.filter(organization_id=same_key_org.pk).delete()
        custom_same_key = Menu.objects.create(
            organization_id=same_key_org.pk,
            key='models',
            type='page',
            title_zh='客户同名菜单',
            title_en='Customer Same Key',
            route_key='custom_models',
            permission='models.bind',
            order=77,
            enabled=False,
            system=False,
            version=4,
        )
        self._run_menu_migration('0018_model_menu_permission', 'repair_existing_builtin_menus')
        custom_models.refresh_from_db()
        self.assertEqual(custom_models.permission, 'models.bind')
        self.assertEqual(custom_models.title_zh, '客户模型')
        builtin_models = Menu.objects.get(organization_id=custom_org.pk, key='models', system=True)
        self.assertEqual(builtin_models.pk, custom_models.pk)
        custom_same_key.refresh_from_db()
        self.assertEqual(custom_same_key.key, 'models')
        self.assertEqual(custom_same_key.permission, 'models.bind')
        self.assertEqual(custom_same_key.order, 77)
        self.assertFalse(custom_same_key.system)
        self.assertEqual(custom_same_key.version, 4)
        created_builtin = Menu.objects.get(
            organization_id=same_key_org.pk,
            key='models__mzs_builtin',
            system=True,
        )
        self.assertEqual(created_builtin.permission, 'models.view')

        # Idempotence: repeating 0018 leaves rows unchanged.
        snapshots = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(
                organization_id__in=[custom_org.pk, same_key_org.pk]
            )
        }
        self._run_menu_migration('0018_model_menu_permission', 'repair_existing_builtin_menus')
        current = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(
                organization_id__in=[custom_org.pk, same_key_org.pk]
            )
        }
        self.assertEqual(current, snapshots)

    def _make_custom_data_row(self, org, **overrides):
        from mzs.access.models import Menu

        values = dict(
            organization_id=org.pk,
            key='data',
            type='directory',
            parent=None,
            title_zh='客户数据',
            title_en='Customer Data',
            route_key=None,
            permission='custom.data',
            order=7,
            enabled=False,
            system=False,
            version=4,
        )
        values.update(overrides)
        return Menu.objects.create(**values)

    def _call_repair_plan(self, plan):
        import tempfile
        from django.core.management import call_command
        from django.core.management.base import CommandError

        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as handle:
            json.dump(plan, handle)
            path = handle.name
        try:
            out = StringIO()
            call_command('mzs_menu_legacy_repair', 'repair', '--plan-file', path, stdout=out)
            return json.loads(out.getvalue())
        finally:
            os.unlink(path)

    def test_0018_missing_cutoff_incomplete_later_write_and_shape_are_review_only(self):
        from django.db.migrations.recorder import MigrationRecorder
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()

        # Missing reliable cutoff: audit and write paths agree on pending only.
        org1 = self._create_org('NoCutoff')
        row1 = self._make_custom_data_row(org1)
        self._pre0017_audit(org1, row1, timezone.now() - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org1.pk]
        )
        MigrationRecorder(connection).migration_qs.filter(
            app='mzs', name='0017_menu_directories'
        ).delete()
        before1 = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org1.pk)
        }
        audit_out = StringIO()
        call_command(
            'mzs_menu_legacy_repair',
            'audit',
            '--organization-id',
            str(org1.pk),
            stdout=audit_out,
        )
        audit_result = json.loads(audit_out.getvalue())
        self.assertFalse(audit_result['organizations'][0]['would_auto_restore'])
        self.assertTrue(audit_result['organizations'][0]['pending_reviews'])
        self.assertIn('cutoff', audit_result['organizations'][0]['pending_reviews'][0]['reason'])
        self._run_menu_migration('0018_model_menu_permission', 'repair_existing_builtin_menus')
        after1 = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org1.pk)
        }
        self.assertEqual(after1, before1)
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org1.pk, action='menu.migration_0018_repair'
            ).exists()
        )
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org1.pk,
                action='menu.migration_review',
                object_id=row1.pk,
            ).exists()
        )

        # Incomplete pre-0017 evidence is never completed by guessing.
        org2 = self._create_org('IncompleteEvidence')
        row2 = self._make_custom_data_row(org2)
        partial = self._menu_snapshot(row2)
        partial.pop('permission')
        audit2 = AccessAudit.objects.create(
            organization_id=org2.pk,
            actor=None,
            action='menu.update',
            object_id=row2.pk,
            before=None,
            after=partial,
            access_version=row2.version,
        )
        AccessAudit.objects.filter(pk=audit2.pk).update(
            created_at=timezone.now() - timedelta(seconds=10)
        )
        cutoff2 = timezone.now() + timedelta(seconds=2)
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org2.pk]
        )
        row2.refresh_from_db()
        before2 = self._menu_snapshot(row2)
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff2,
        )
        row2.refresh_from_db()
        self.assertEqual(self._menu_snapshot(row2), before2)
        self.assertTrue(row2.system)
        self.assertEqual(row2.title_zh, '数据接入')
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org2.pk,
                action='menu.migration_review',
                object_id=row2.pk,
            ).exists()
        )

        # A later write after the 0017 cutoff blocks restoration.
        org3 = self._create_org('LaterWrite')
        row3 = self._make_custom_data_row(org3)
        cutoff3 = timezone.now() + timedelta(seconds=2)
        self._pre0017_audit(org3, row3, cutoff3 - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org3.pk]
        )
        row3.refresh_from_db()
        post = AccessAudit.objects.create(
            organization_id=org3.pk,
            actor=self.admin,
            action='menu.update',
            object_id=row3.pk,
            before=self._menu_snapshot(row3),
            after=self._menu_snapshot(row3),
            access_version=row3.version,
        )
        AccessAudit.objects.filter(pk=post.pk).update(
            created_at=cutoff3 + timedelta(seconds=2)
        )
        before3 = self._menu_snapshot(row3)
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff3,
        )
        row3.refresh_from_db()
        self.assertEqual(self._menu_snapshot(row3), before3)
        self.assertTrue(row3.system)
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org3.pk,
                action='menu.migration_review',
                object_id=row3.pk,
            ).exists()
        )

        # A current row that is not the reproducible old-0017 field diff is
        # pending confirmation rather than overwritten.
        org4 = self._create_org('NonReproducible')
        row4 = self._make_custom_data_row(org4)
        cutoff4 = timezone.now() + timedelta(seconds=2)
        self._pre0017_audit(org4, row4, cutoff4 - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org4.pk]
        )
        row4.refresh_from_db()
        row4.title_zh = '后来手改'
        row4.save(update_fields=['title_zh'])
        before4 = self._menu_snapshot(row4)
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff4,
        )
        row4.refresh_from_db()
        self.assertEqual(self._menu_snapshot(row4), before4)
        self.assertEqual(row4.title_zh, '后来手改')
        self.assertTrue(row4.system)
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org4.pk,
                action='menu.migration_review',
                object_id=row4.pk,
            ).exists()
        )

    def test_0018_restores_null_model_permission_from_frozen_legacy_0017(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()
        org = self._create_org('NullModelRestore')
        rows = self._seed_legacy_builtin_rows(org, models_permission=None)
        models_row = rows['models']
        models_row.system = False
        models_row.title_zh = '客户模型'
        models_row.save(update_fields=['system', 'title_zh'])
        cutoff = timezone.now() + timedelta(seconds=2)
        self._pre0017_audit(org, models_row, cutoff - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org.pk]
        )
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.manage')
        self.assertTrue(models_row.system)

        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff,
        )
        models_row.refresh_from_db()
        self.assertIsNone(models_row.permission)
        self.assertFalse(models_row.system)
        self.assertEqual(models_row.title_zh, '客户模型')
        builtin_models = Menu.objects.get(
            organization_id=org.pk, key='models__mzs_builtin', system=True
        )
        self.assertEqual(builtin_models.permission, 'models.view')
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                object_id=models_row.pk,
                action='menu.migration_0018_repair',
            ).exists()
        )

        # Incomplete evidence still cannot infer the missing NULL permission.
        org2 = self._create_org('NullModelIncomplete')
        rows2 = self._seed_legacy_builtin_rows(org2, models_permission=None)
        models2 = rows2['models']
        partial = self._menu_snapshot(models2)
        partial.pop('permission')
        audit2 = AccessAudit.objects.create(
            organization_id=org2.pk,
            actor=None,
            action='menu.update',
            object_id=models2.pk,
            before=None,
            after=partial,
            access_version=models2.version,
        )
        cutoff2 = timezone.now() + timedelta(seconds=2)
        AccessAudit.objects.filter(pk=audit2.pk).update(
            created_at=cutoff2 - timedelta(seconds=10)
        )
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org2.pk]
        )
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff2,
        )
        models2.refresh_from_db()
        self.assertEqual(models2.permission, 'models.manage')
        self.assertTrue(models2.system)
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org2.pk,
                action='menu.migration_review',
                object_id=models2.pk,
            ).exists()
        )

    def test_0018_post0017_write_without_pre_audit_is_review_only(self):
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('Post0017NoPreAudit')
        rows = self._seed_legacy_builtin_rows(org)
        projects = rows['projects']
        cutoff = timezone.now() - timedelta(seconds=5)
        projects.order = 78
        projects.version += 1
        projects.save(update_fields=['order', 'version'])
        AccessAudit.objects.create(
            organization_id=org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=projects.pk,
            before={'order': 21},
            after=self._menu_snapshot(projects),
            access_version=projects.version,
        )
        before = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff,
        )
        after = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self.assertEqual(after, before)
        projects.refresh_from_db()
        self.assertEqual(projects.order, 78)
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=projects.pk,
            ).exists()
        )
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0018_repair',
            ).exists()
        )

    def test_0018_renamed_builtin_later_sort_write_is_review_only_and_zero_write(self):
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('RenamedBuiltinLaterSort')
        rows = self._seed_legacy_builtin_rows(org)
        projects = rows['projects']
        projects.key = 'renamed_projects'
        projects.version += 1
        projects.save(update_fields=['key', 'version'])
        cutoff = timezone.now() + timedelta(seconds=2)
        self._pre0017_audit(org, projects, cutoff - timedelta(seconds=10))

        # The route still identifies this as the built-in projects row, even
        # though its key was renamed before the old 0017 cutoff.
        m0017 = importlib.import_module('mzs.migrations.0017_menu_directories')
        mapping = m0017._resolve_builtin_identities(
            org.pk,
            list(Menu.objects.filter(organization_id=org.pk)),
            {},
        )
        self.assertEqual(mapping['projects'].pk, projects.pk)
        m0018 = importlib.import_module('mzs.migrations.0018_model_menu_permission')
        self.assertEqual(
            m0018._builtin_spec_for_evidence(self._menu_snapshot(projects))['key'],
            'projects',
        )

        before_order = self._menu_snapshot(projects)
        projects.order = 78
        projects.version += 1
        projects.save(update_fields=['order', 'version'])
        later = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=projects.pk,
            before=before_order,
            after=self._menu_snapshot(projects),
            access_version=projects.version,
        )
        AccessAudit.objects.filter(pk=later.pk).update(
            created_at=cutoff + timedelta(seconds=2)
        )
        before = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff,
        )
        after = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self.assertEqual(after, before)
        projects.refresh_from_db()
        self.assertEqual(projects.key, 'renamed_projects')
        self.assertEqual(projects.order, 78)
        self.assertTrue(projects.system)
        review = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_review',
            object_id=projects.pk,
        ).first()
        self.assertIsNotNone(review)
        self.assertIn('subsequent', review.after['reason'])
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0018_repair',
            ).exists()
        )

    def test_0018_renamed_directory_later_sort_write_is_review_only_and_zero_write(self):
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('RenamedDirectoryLaterSort')
        rows = self._seed_legacy_builtin_rows(org)
        data = rows['data']
        data.key = 'renamed_data'
        data.version += 1
        data.save(update_fields=['key', 'version'])
        cutoff = timezone.now() + timedelta(seconds=2)
        self._pre0017_audit(org, data, cutoff - timedelta(seconds=10))

        # The default bilingual title identifies this as the built-in data
        # directory, even though its key was renamed before the old 0017 cutoff.
        m0017 = importlib.import_module('mzs.migrations.0017_menu_directories')
        mapping = m0017._resolve_builtin_identities(
            org.pk,
            list(Menu.objects.filter(organization_id=org.pk)),
            {},
        )
        self.assertEqual(mapping['data'].pk, data.pk)
        m0018 = importlib.import_module('mzs.migrations.0018_model_menu_permission')
        self.assertEqual(
            m0018._builtin_spec_for_evidence(self._menu_snapshot(data))['key'],
            'data',
        )

        before_order = self._menu_snapshot(data)
        data.order = 78
        data.version += 1
        data.save(update_fields=['order', 'version'])
        later = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=data.pk,
            before=before_order,
            after=self._menu_snapshot(data),
            access_version=data.version,
        )
        AccessAudit.objects.filter(pk=later.pk).update(
            created_at=cutoff + timedelta(seconds=2)
        )
        before = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff,
        )
        after = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self.assertEqual(after, before)
        data.refresh_from_db()
        self.assertEqual(data.key, 'renamed_data')
        self.assertEqual(data.order, 78)
        self.assertTrue(data.system)
        review = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_review',
            object_id=data.pk,
        ).first()
        self.assertIsNotNone(review)
        self.assertIn('subsequent', review.after['reason'])
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0018_repair',
            ).exists()
        )

    def test_0018_two_renamed_directories_later_restore_is_review_only_and_zero_write(self):
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('TwoRenamedDirsLaterRestore')
        rows = self._seed_legacy_builtin_rows(org)
        data_row = rows['data']
        management_row = rows['model_management']
        data_row.key = 'customer_data'
        data_row.title_zh = '客户数据'
        data_row.title_en = 'Customer Data'
        data_row.version += 1
        data_row.save(update_fields=['key', 'title_zh', 'title_en', 'version'])
        management_row.key = 'customer_models'
        management_row.title_zh = '客户模型目录'
        management_row.title_en = 'Customer Model Management'
        management_row.version += 1
        management_row.save(update_fields=['key', 'title_zh', 'title_en', 'version'])

        cutoff = timezone.now() + timedelta(seconds=2)
        self._pre0017_audit(org, data_row, cutoff - timedelta(seconds=10))
        self._pre0017_audit(org, management_row, cutoff - timedelta(seconds=10))

        data_row.refresh_from_db()
        before_post = self._menu_snapshot(data_row)
        data_row.title_zh = '数据接入'
        data_row.title_en = 'Data'
        data_row.order = 78
        data_row.version += 1
        data_row.save(update_fields=['title_zh', 'title_en', 'order', 'version'])
        post = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=data_row.pk,
            before=before_post,
            after=self._menu_snapshot(data_row),
            access_version=data_row.version,
        )
        AccessAudit.objects.filter(pk=post.pk).update(
            created_at=cutoff + timedelta(seconds=1)
        )

        before = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff,
        )
        after = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self.assertEqual(after, before)
        data_row.refresh_from_db()
        self.assertEqual(data_row.order, 78)
        self.assertEqual(data_row.title_zh, '数据接入')
        self.assertEqual(data_row.title_en, 'Data')
        review = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_review',
            object_id=data_row.pk,
        ).first()
        self.assertIsNotNone(review)
        self.assertIn('subsequent', review.after['reason'])
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0018_repair',
            ).exists()
        )

    def test_0019_restores_r1_explicit_manage_and_replay_keeps_manual_decision(self):
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('R1ExplicitRestore')
        rows = self._seed_legacy_builtin_rows(org, models_permission='models.bind')
        models_row = rows['models']
        t0 = timezone.now() - timedelta(seconds=10)
        before_manage = self._menu_snapshot(models_row)
        models_row.permission = 'models.manage'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])
        audit = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=models_row.pk,
            before=before_manage,
            after=self._menu_snapshot(models_row),
            access_version=models_row.version,
        )
        AccessAudit.objects.filter(pk=audit.pk).update(created_at=t0)
        t1 = timezone.now() - timedelta(seconds=5)
        # R1's old 0018 blindly narrowed manage -> view without a journal.
        models_row.permission = 'models.view'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])
        self._record_menu_migration('0018_model_menu_permission', t1)
        cutoff = t0 - timedelta(seconds=5)
        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.manage')
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=models_row.pk,
            ).exists()
        )
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0019_repair',
                object_id=models_row.pk,
            ).exists()
        )

        # Replaying 0019 is stable and does not add journals.
        snapshot = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        journal_count = AccessAudit.objects.filter(
            organization_id=org.pk, action='menu.migration_0019_repair'
        ).count()
        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        self.assertEqual(
            {
                row.pk: self._menu_snapshot(row)
                for row in Menu.objects.filter(organization_id=org.pk)
            },
            snapshot,
        )
        self.assertEqual(
            AccessAudit.objects.filter(
                organization_id=org.pk, action='menu.migration_0019_repair'
            ).count(),
            journal_count,
        )

        # A later explicit manual decision to view is not reverted by replay.
        models_row.refresh_from_db()
        plan = {
            'repairs': [
                {
                    'organization_id': org.pk,
                    'row_id': models_row.pk,
                    'expected_version': models_row.version,
                    'expected_after': {'permission': 'models.manage'},
                    'fields': {'permission': 'models.view'},
                }
            ]
        }
        self._call_repair_plan(plan)
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.view')
        version_after_plan = models_row.version
        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.view')
        self.assertEqual(models_row.version, version_after_plan)

    def test_0019_restores_manage_and_cleans_review_with_old_structural_journal(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()
        org = self._create_org('R1StructuralJournalRestore')
        rows = self._seed_legacy_builtin_rows(org, models_permission='models.manage')
        models_row = rows['models']
        cutoff = timezone.now() - timedelta(seconds=20)
        self._pre0017_audit(org, models_row, cutoff - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org.pk]
        )
        models_row.refresh_from_db()

        # Old 0018 narrowed manage -> view without a permission journal and left
        # only a structural repair journal on the row.
        t1 = timezone.now() - timedelta(seconds=5)
        models_row.permission = 'models.view'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])
        self._record_menu_migration('0018_model_menu_permission', t1)
        structural = self._menu_snapshot(models_row)
        AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_0018_repair',
            object_id=models_row.pk,
            before=structural,
            after=structural,
            access_version=0,
        )
        AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_review',
            object_id=models_row.pk,
            before=structural,
            after={
                'reason': 'model permission has audit history; manual confirmation required',
                'row_id': models_row.pk,
                'key': models_row.key,
                'route_key': models_row.route_key,
            },
            access_version=0,
        )

        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.manage')
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=models_row.pk,
            ).exists()
        )
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0019_repair',
                object_id=models_row.pk,
            ).exists()
        )

    def test_0019_keeps_unresolved_permission_review_with_only_structural_journal(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()
        org = self._create_org('R1StructuralJournalUnresolved')
        rows = self._seed_legacy_builtin_rows(org, models_permission='models.view')
        models_row = rows['models']
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org.pk]
        )
        models_row.refresh_from_db()
        t1 = timezone.now() - timedelta(seconds=5)
        self._record_menu_migration('0018_model_menu_permission', t1)
        structural = self._menu_snapshot(models_row)
        AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_0018_repair',
            object_id=models_row.pk,
            before=structural,
            after=structural,
            access_version=0,
        )
        AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_review',
            object_id=models_row.pk,
            before=structural,
            after={
                'reason': 'model permission source unconfirmed; manual confirmation required',
                'row_id': models_row.pk,
                'key': models_row.key,
                'route_key': models_row.route_key,
            },
            access_version=0,
        )

        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=timezone.now() - timedelta(seconds=20),
        )
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.view')
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=models_row.pk,
            ).exists()
        )
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0019_repair',
                object_id=models_row.pk,
            ).exists()
        )

    def test_0019_incomplete_before_none_audit_keeps_review_without_menu_write(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()
        org = self._create_org('IncompleteBeforeNoneAudit')
        rows = self._seed_legacy_builtin_rows(org)
        models_row = rows['models']
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org.pk]
        )
        models_row.refresh_from_db()
        models_row.permission = 'models.view'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])

        cutoff = timezone.now() - timedelta(seconds=30)
        t1 = timezone.now() - timedelta(seconds=15)
        self._record_menu_migration('0018_model_menu_permission', t1)
        audit = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.update',
            object_id=models_row.pk,
            before=None,
            after={'permission': 'models.manage'},
            access_version=models_row.version,
        )
        AccessAudit.objects.filter(pk=audit.pk).update(
            created_at=cutoff + timedelta(seconds=5)
        )
        review = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_review',
            object_id=models_row.pk,
            before=None,
            after={
                'reason': 'model permission source unconfirmed; manual confirmation required',
                'row_id': models_row.pk,
                'key': models_row.key,
                'route_key': models_row.route_key,
            },
            access_version=models_row.version,
        )
        AccessAudit.objects.filter(pk=review.pk).update(
            created_at=t1 + timedelta(seconds=1)
        )
        models_row.refresh_from_db()
        before = self._menu_snapshot(models_row)

        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        models_row.refresh_from_db()
        self.assertEqual(self._menu_snapshot(models_row), before)
        self.assertEqual(models_row.permission, 'models.view')
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=models_row.pk,
            ).exists()
        )
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0019_repair',
                object_id=models_row.pk,
            ).exists()
        )

    def test_0019_partial_permission_update_audit_is_not_authorization(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()
        org = self._create_org('PartialPermissionUpdateAudit')
        rows = self._seed_legacy_builtin_rows(org)
        models_row = rows['models']
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org.pk]
        )
        models_row.refresh_from_db()
        models_row.permission = 'models.view'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])

        cutoff = timezone.now() - timedelta(seconds=30)
        t1 = timezone.now() - timedelta(seconds=15)
        self._record_menu_migration('0018_model_menu_permission', t1)
        audit = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=models_row.pk,
            before={'permission': 'models.view'},
            after={'permission': 'models.manage'},
            access_version=models_row.version,
        )
        AccessAudit.objects.filter(pk=audit.pk).update(
            created_at=cutoff + timedelta(seconds=5)
        )
        review = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_review',
            object_id=models_row.pk,
            before=None,
            after={
                'reason': 'model permission source unconfirmed; manual confirmation required',
                'row_id': models_row.pk,
                'key': models_row.key,
                'route_key': models_row.route_key,
            },
            access_version=models_row.version,
        )
        AccessAudit.objects.filter(pk=review.pk).update(created_at=t1 + timedelta(seconds=1))
        models_row.refresh_from_db()
        before = self._menu_snapshot(models_row)

        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        models_row.refresh_from_db()
        self.assertEqual(self._menu_snapshot(models_row), before)
        self.assertEqual(models_row.permission, 'models.view')
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=models_row.pk,
            ).exists()
        )
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0019_repair',
                object_id=models_row.pk,
            ).exists()
        )

    def test_0019_before_none_audit_requires_matching_row_id_and_field_types(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()
        for title, mutate in (
            ('WrongSnapshotRowId', lambda snap, rows: snap.update(id=rows['model_management'].pk)),
            ('WrongSnapshotFieldType', lambda snap, rows: snap.update(order=str(snap['order']))),
        ):
            with self.subTest(title=title):
                org = self._create_org(title)
                rows = self._seed_legacy_builtin_rows(org)
                models_row = rows['models']
                legacy.upgrade_builtin_menus(
                    global_apps, SimpleNamespace(connection=connection),
                    organization_ids=[org.pk],
                )
                models_row.refresh_from_db()
                models_row.permission = 'models.view'
                models_row.version += 1
                models_row.save(update_fields=['permission', 'version'])

                cutoff = timezone.now() - timedelta(seconds=30)
                t1 = timezone.now() - timedelta(seconds=15)
                self._record_menu_migration('0018_model_menu_permission', t1)
                snapshot = self._menu_snapshot(models_row)
                snapshot['permission'] = 'models.manage'
                mutate(snapshot, rows)
                audit = AccessAudit.objects.create(
                    organization_id=org.pk,
                    actor=None,
                    action='menu.update',
                    object_id=models_row.pk,
                    before=None,
                    after=snapshot,
                    access_version=models_row.version,
                )
                AccessAudit.objects.filter(pk=audit.pk).update(
                    created_at=cutoff + timedelta(seconds=5)
                )
                review = AccessAudit.objects.create(
                    organization_id=org.pk,
                    actor=None,
                    action='menu.migration_review',
                    object_id=models_row.pk,
                    before=None,
                    after={
                        'reason': 'model permission source unconfirmed; manual confirmation required',
                        'row_id': models_row.pk,
                        'key': models_row.key,
                        'route_key': models_row.route_key,
                    },
                    access_version=models_row.version,
                )
                AccessAudit.objects.filter(pk=review.pk).update(
                    created_at=t1 + timedelta(seconds=1)
                )
                models_row.refresh_from_db()
                before = self._menu_snapshot(models_row)

                self._run_menu_migration(
                    '0019_menu_legacy_repair',
                    'repair_legacy_0017_damage',
                    legacy_applied_at=cutoff,
                )
                models_row.refresh_from_db()
                self.assertEqual(self._menu_snapshot(models_row), before)
                self.assertEqual(models_row.permission, 'models.view')
                self.assertTrue(
                    AccessAudit.objects.filter(
                        organization_id=org.pk,
                        action='menu.migration_review',
                        object_id=models_row.pk,
                    ).exists()
                )
                self.assertFalse(
                    AccessAudit.objects.filter(
                        organization_id=org.pk,
                        action='menu.migration_0019_repair',
                        object_id=models_row.pk,
                    ).exists()
                )

    def test_0019_r1_restores_permission_and_preserves_journal_repaired_order(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()
        org = self._create_org('R1StructuralJournalOrder')
        rows = self._seed_legacy_builtin_rows(org)
        models_row = rows['models']
        management_row = rows['model_management']
        cutoff = timezone.now() - timedelta(seconds=30)
        self._pre0017_audit(org, models_row, cutoff - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org.pk]
        )
        models_row.refresh_from_db()
        models_row.permission = 'models.view'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])
        t1 = timezone.now() - timedelta(seconds=15)
        self._record_menu_migration('0018_model_menu_permission', t1)
        review_at = timezone.now() - timedelta(seconds=10)
        review = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_review',
            object_id=models_row.pk,
            before=None,
            after={
                'reason': 'model permission has audit history; manual confirmation required',
                'row_id': models_row.pk,
                'key': models_row.key,
                'route_key': models_row.route_key,
            },
            access_version=models_row.version,
        )
        AccessAudit.objects.filter(pk=review.pk).update(created_at=review_at)

        # A previous automatic repair changed only ordering 31 -> 78.
        before_journal = self._menu_snapshot(models_row)
        models_row.order = 78
        models_row.version += 1
        models_row.save(update_fields=['order', 'version'])
        after_journal = self._menu_snapshot(models_row)
        journal = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_0018_repair',
            object_id=models_row.pk,
            before=before_journal,
            after=after_journal,
            access_version=models_row.version,
        )
        AccessAudit.objects.filter(pk=journal.pk).update(
            created_at=review_at + timedelta(seconds=1)
        )
        models_row.refresh_from_db()

        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.manage')
        self.assertEqual(models_row.order, 78)
        self.assertEqual(models_row.parent_id, management_row.pk)
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=models_row.pk,
            ).exists()
        )
        repair_journal = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_0019_repair',
            object_id=models_row.pk,
        ).latest('pk')
        self.assertEqual(repair_journal.before['order'], 78)
        self.assertEqual(repair_journal.after['order'], 78)
        self.assertEqual(repair_journal.before['permission'], 'models.view')
        self.assertEqual(repair_journal.after['permission'], 'models.manage')

    def test_0019_r1_default_seed_stays_view_and_later_write_needs_review(self):
        from mzs.access.models import AccessAudit, Menu

        # Default-seed manage narrowed by R1 is the intended conversion.
        org = self._create_org('R1DefaultKeep')
        rows = self._seed_legacy_builtin_rows(org)
        models_row = rows['models']
        t0 = timezone.now() - timedelta(seconds=10)
        seed_audit = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.seed_default',
            object_id=models_row.pk,
            before=None,
            after=self._menu_snapshot(models_row),
            access_version=models_row.version,
        )
        AccessAudit.objects.filter(pk=seed_audit.pk).update(created_at=t0)
        t1 = timezone.now() - timedelta(seconds=5)
        models_row.permission = 'models.view'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])
        self._record_menu_migration('0018_model_menu_permission', t1)
        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=t0 + timedelta(seconds=2),
        )
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.view')
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=models_row.pk,
            ).exists()
        )

        # A later write after an explicit manage -> R1 narrowing is review-only.
        org2 = self._create_org('R1LaterWrite')
        rows2 = self._seed_legacy_builtin_rows(org2, models_permission='models.bind')
        models2 = rows2['models']
        t2 = timezone.now() - timedelta(seconds=10)
        audit = AccessAudit.objects.create(
            organization_id=org2.pk,
            actor=self.admin,
            action='menu.update',
            object_id=models2.pk,
            before={'permission': 'models.bind'},
            after={'permission': 'models.manage'},
            access_version=models2.version,
        )
        AccessAudit.objects.filter(pk=audit.pk).update(created_at=t2)
        models2.permission = 'models.manage'
        models2.version += 1
        models2.save(update_fields=['permission', 'version'])
        t3 = timezone.now() - timedelta(seconds=5)
        models2.permission = 'models.view'
        models2.version += 1
        models2.save(update_fields=['permission', 'version'])
        self._record_menu_migration('0018_model_menu_permission', t3)
        later = AccessAudit.objects.create(
            organization_id=org2.pk,
            actor=self.admin,
            action='menu.update',
            object_id=models2.pk,
            before=self._menu_snapshot(models2),
            after=self._menu_snapshot(models2),
            access_version=models2.version,
        )
        AccessAudit.objects.filter(pk=later.pk).update(
            created_at=timezone.now() - timedelta(seconds=1)
        )
        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=t2 - timedelta(seconds=5),
        )
        models2.refresh_from_db()
        self.assertEqual(models2.permission, 'models.view')
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org2.pk,
                action='menu.migration_review',
                object_id=models2.pk,
            ).exists()
        )
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org2.pk,
                action='menu.migration_0019_repair',
                object_id=models2.pk,
            ).exists()
        )

    def test_0019_r1_full_pre_evidence_restores_manage_and_ignores_trusted_event(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()
        org = self._create_org('R1FullEvidence')
        rows = self._seed_legacy_builtin_rows(org, models_permission='models.bind')
        models_row = rows['models']
        cutoff = timezone.now() - timedelta(seconds=20)
        self._pre0017_audit(org, models_row, cutoff - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org.pk]
        )
        models_row.refresh_from_db()

        # A full pre-0017 snapshot exists, then the admin explicitly changes
        # bind -> manage after the 0017 cutoff but before R1's old 0018 narrows it.
        t0 = cutoff + timedelta(seconds=5)
        before_manage = self._menu_snapshot(models_row)
        models_row.permission = 'models.manage'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])
        audit = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=models_row.pk,
            before=before_manage,
            after=self._menu_snapshot(models_row),
            access_version=models_row.version,
        )
        AccessAudit.objects.filter(pk=audit.pk).update(created_at=t0)
        t1 = cutoff + timedelta(seconds=10)
        models_row.permission = 'models.view'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])
        self._record_menu_migration('0018_model_menu_permission', t1)

        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff,
        )
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.manage')
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=models_row.pk,
            ).exists()
        )
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0019_repair',
                object_id=models_row.pk,
            ).exists()
        )

    def test_0019_r1_permission_event_after_recorded_migration_is_review_only(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()
        org = self._create_org('R1TimeInversion')
        rows = self._seed_legacy_builtin_rows(org, models_permission='models.bind')
        models_row = rows['models']
        cutoff = timezone.now() - timedelta(seconds=30)
        self._pre0017_audit(org, models_row, cutoff - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org.pk]
        )
        models_row.refresh_from_db()

        t_event = timezone.now() - timedelta(seconds=5)
        before_manage = self._menu_snapshot(models_row)
        models_row.permission = 'models.manage'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])
        audit = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=models_row.pk,
            before=before_manage,
            after=self._menu_snapshot(models_row),
            access_version=models_row.version,
        )
        AccessAudit.objects.filter(pk=audit.pk).update(created_at=t_event)
        # The recorder timestamp is earlier than the latest permission event
        # (clock rollback / bad historical data): do not relax causality.
        t_r1 = timezone.now() - timedelta(seconds=10)
        models_row.permission = 'models.view'
        models_row.version += 1
        models_row.save(update_fields=['permission', 'version'])
        self._record_menu_migration('0018_model_menu_permission', t_r1)
        before = self._menu_snapshot(models_row)

        with self.assertLogs('mzs.migrations.0018_model_menu_permission', level='WARNING') as logs:
            self._run_menu_migration(
                '0019_menu_legacy_repair',
                'repair_legacy_0017_damage',
                legacy_applied_at=cutoff,
            )
        self.assertTrue(any('timeline inversion' in output for output in logs.output))
        models_row.refresh_from_db()
        self.assertEqual(self._menu_snapshot(models_row), before)
        self.assertEqual(models_row.permission, 'models.view')
        review = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_review',
            object_id=models_row.pk,
        ).first()
        self.assertIsNotNone(review)
        self.assertIn('R1', review.after['reason'])
        self.assertIn('manual confirmation', review.after['reason'])
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0019_repair',
                object_id=models_row.pk,
            ).exists()
        )

    def test_0018_restores_custom_row_type_and_parent_atomically(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()

        # A customer-owned page under a customer directory is restored with its
        # original row ID, type and parent; normalization ignores it afterwards.
        org = self._create_org('CustomPageRestore')
        customer_dir = Menu.objects.create(
            organization_id=org.pk,
            key='customer_dir',
            type='directory',
            parent=None,
            title_zh='客户目录',
            title_en='Customer Dir',
            route_key=None,
            permission='custom.dir',
            order=5,
            enabled=True,
            system=False,
            version=1,
        )
        custom_page = Menu.objects.create(
            organization_id=org.pk,
            key='projects',
            type='page',
            parent=customer_dir,
            title_zh='客户项目',
            title_en='Customer Projects',
            route_key='customer_projects',
            permission='custom.projects',
            order=8,
            enabled=False,
            system=False,
            version=3,
        )
        cutoff = timezone.now() + timedelta(seconds=2)
        self._pre0017_audit(org, custom_page, cutoff - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org.pk]
        )
        custom_page.refresh_from_db()
        self.assertTrue(custom_page.system)
        self.assertEqual(custom_page.title_zh, '客户项目')
        self.assertEqual(custom_page.route_key, 'customer_projects')
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff,
        )
        custom_page.refresh_from_db()
        self.assertFalse(custom_page.system)
        self.assertEqual(custom_page.type, 'page')
        self.assertEqual(custom_page.parent_id, customer_dir.pk)
        self.assertEqual(custom_page.title_zh, '客户项目')
        self.assertEqual(custom_page.route_key, 'customer_projects')
        self.assertEqual(custom_page.permission, 'custom.projects')
        self.assertEqual(custom_page.order, 8)
        self.assertFalse(custom_page.enabled)
        builtin_projects = Menu.objects.get(
            organization_id=org.pk, key='projects__mzs_builtin', system=True
        )
        self.assertIsNotNone(builtin_projects.parent_id)
        self.assertEqual(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0018_repair',
                object_id=custom_page.pk,
            ).count(),
            1,
        )

        # Missing restored parent => whole row pending, no half restoration.
        org2 = self._create_org('MissingRestoreParent')
        row2 = self._make_custom_data_row(org2)
        cutoff2 = timezone.now() + timedelta(seconds=2)
        evidence2 = self._menu_snapshot(row2)
        evidence2['parent_id'] = 999999
        audit2 = AccessAudit.objects.create(
            organization_id=org2.pk,
            actor=None,
            action='menu.update',
            object_id=row2.pk,
            before=None,
            after=evidence2,
            access_version=row2.version,
        )
        AccessAudit.objects.filter(pk=audit2.pk).update(
            created_at=cutoff2 - timedelta(seconds=10)
        )
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org2.pk]
        )
        row2.refresh_from_db()
        before2 = self._menu_snapshot(row2)
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff2,
        )
        row2.refresh_from_db()
        self.assertEqual(self._menu_snapshot(row2), before2)
        self.assertTrue(row2.system)
        self.assertEqual(row2.title_zh, '数据接入')
        review2 = AccessAudit.objects.filter(
            organization_id=org2.pk,
            action='menu.migration_review',
            object_id=row2.pk,
        ).latest('pk')
        self.assertIn('parent', review2.after['reason'])

        # Restored parent cycle => both rows pending, neither partially restored.
        org3 = self._create_org('RestoreCycle')
        page_a = Menu.objects.create(
            organization_id=org3.pk,
            key='projects',
            type='page',
            parent=None,
            title_zh='客户项目',
            title_en='Customer Projects',
            route_key='customer_projects',
            permission='custom.projects',
            order=8,
            enabled=False,
            system=False,
            version=2,
        )
        page_b = Menu.objects.create(
            organization_id=org3.pk,
            key='models',
            type='page',
            parent=None,
            title_zh='客户模型',
            title_en='Customer Models',
            route_key='customer_models',
            permission='custom.models',
            order=9,
            enabled=False,
            system=False,
            version=2,
        )
        page_a.parent = page_b
        page_a.save(update_fields=['parent'])
        page_b.parent = page_a
        page_b.save(update_fields=['parent'])
        cutoff3 = timezone.now() + timedelta(seconds=2)
        self._pre0017_audit(org3, page_a, cutoff3 - timedelta(seconds=10))
        self._pre0017_audit(org3, page_b, cutoff3 - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org3.pk]
        )
        page_a.refresh_from_db()
        page_b.refresh_from_db()
        before_a = self._menu_snapshot(page_a)
        before_b = self._menu_snapshot(page_b)
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff3,
        )
        page_a.refresh_from_db()
        page_b.refresh_from_db()
        self.assertEqual(self._menu_snapshot(page_a), before_a)
        self.assertEqual(self._menu_snapshot(page_b), before_b)
        self.assertTrue(page_a.system and page_b.system)
        reviews3 = AccessAudit.objects.filter(
            organization_id=org3.pk,
            action='menu.migration_review',
            object_id__in=[page_a.pk, page_b.pk],
        )
        self.assertEqual(reviews3.count(), 2)
        self.assertTrue(all('cycle' in item.after['reason'] for item in reviews3))

    def test_0018_identity_conflict_reports_all_ids_and_skips_org_writes(self):
        from mzs.access.models import AccessAudit, Menu

        legacy = self._legacy_0017_module()
        org = self._create_org('OrgConflictAtomic')
        custom_data = self._make_custom_data_row(org)
        cutoff = timezone.now() + timedelta(seconds=2)
        self._pre0017_audit(org, custom_data, cutoff - timedelta(seconds=10))
        legacy.upgrade_builtin_menus(
            global_apps, SimpleNamespace(connection=connection), organization_ids=[org.pk]
        )
        custom_data.refresh_from_db()
        standard_models = Menu.objects.get(organization_id=org.pk, key='models')
        extra_models = Menu.objects.create(
            organization_id=org.pk,
            key='custom_models',
            type='page',
            parent=None,
            title_zh='冲突模型',
            title_en='Conflict Models',
            route_key='models',
            permission='models.view',
            order=99,
            enabled=True,
            system=True,
            version=1,
        )
        before = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff,
        )
        after = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org.pk)
        }
        self.assertEqual(after, before)
        self.assertTrue(custom_data.system)
        self.assertEqual(custom_data.title_zh, '数据接入')
        reviews = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_review',
            object_id__in=[standard_models.pk, extra_models.pk],
        )
        self.assertEqual(reviews.count(), 2)
        reasons = ' '.join(item.after['reason'] for item in reviews)
        self.assertIn(str(standard_models.pk), reasons)
        self.assertIn(str(extra_models.pk), reasons)
        self.assertFalse(
            AccessAudit.objects.filter(
                organization_id=org.pk, action='menu.migration_0018_repair'
            ).exists()
        )

    def test_0018_permission_source_is_chronological_and_manual_replay_does_not_revert(self):
        from mzs.access.models import AccessAudit, Menu

        # Default seed followed by explicit edits away and back to manage is
        # explicit history, not still-default provenance.
        org = self._create_org('ExplicitBackToManage')
        rows = self._seed_legacy_builtin_rows(org)
        models_row = rows['models']
        AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.seed_default',
            object_id=models_row.pk,
            before=None,
            after=self._menu_snapshot(models_row),
            access_version=models_row.version,
        )
        AccessAudit.objects.create(
            organization_id=org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=models_row.pk,
            before={'permission': 'models.manage'},
            after={'permission': 'models.bind'},
            access_version=models_row.version,
        )
        AccessAudit.objects.create(
            organization_id=org.pk,
            actor=self.admin,
            action='menu.update',
            object_id=models_row.pk,
            before={'permission': 'models.bind'},
            after={'permission': 'models.manage'},
            access_version=models_row.version,
        )
        cutoff = timezone.now() + timedelta(seconds=2)
        self._run_menu_migration(
            '0018_model_menu_permission',
            'repair_existing_builtin_menus',
            legacy_applied_at=cutoff,
        )
        models_row.refresh_from_db()
        self.assertEqual(models_row.permission, 'models.manage')
        self.assertTrue(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_review',
                object_id=models_row.pk,
            ).exists()
        )

        # A manual confirmation to view wins over the historical default seed;
        # replaying 0019 later must not revert it or write another journal.
        org2 = self._create_org('ManualReplay')
        rows2 = self._seed_legacy_builtin_rows(org2)
        models2 = rows2['models']
        seed_audit = AccessAudit.objects.create(
            organization_id=org2.pk,
            actor=None,
            action='menu.seed_default',
            object_id=models2.pk,
            before=None,
            after=self._menu_snapshot(models2),
            access_version=models2.version,
        )
        AccessAudit.objects.filter(pk=seed_audit.pk).update(
            created_at=timezone.now() - timedelta(seconds=10)
        )
        cutoff2 = timezone.now() + timedelta(seconds=2)
        plan = {
            'repairs': [
                {
                    'organization_id': org2.pk,
                    'row_id': models2.pk,
                    'expected_version': models2.version,
                    'expected_after': {'permission': 'models.manage'},
                    'fields': {'permission': 'models.view'},
                }
            ]
        }
        self._call_repair_plan(plan)
        models2.refresh_from_db()
        self.assertEqual(models2.permission, 'models.view')
        version_after_plan = models2.version
        manual_journal = AccessAudit.objects.filter(
            organization_id=org2.pk,
            object_id=models2.pk,
            action='menu.migration_manual_repair',
        ).latest('pk')
        AccessAudit.objects.filter(pk=manual_journal.pk).update(
            created_at=cutoff2 + timedelta(seconds=2)
        )
        snapshot_before_replay = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org2.pk)
        }
        journal_count = AccessAudit.objects.filter(
            organization_id=org2.pk, action='menu.migration_0019_repair'
        ).count()
        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff2,
        )
        snapshot_after_replay = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org2.pk)
        }
        self.assertEqual(snapshot_after_replay, snapshot_before_replay)
        models2.refresh_from_db()
        self.assertEqual(models2.permission, 'models.view')
        self.assertEqual(models2.version, version_after_plan)
        self.assertEqual(
            AccessAudit.objects.filter(
                organization_id=org2.pk, action='menu.migration_0019_repair'
            ).count(),
            journal_count,
        )

        # A no-op manual plan explicitly confirming models.manage also beats a
        # historical default seed on a later 0019 replay.
        org3 = self._create_org('ConfirmKeepManage')
        rows3 = self._seed_legacy_builtin_rows(org3)
        models3 = rows3['models']
        seed3 = AccessAudit.objects.create(
            organization_id=org3.pk,
            actor=None,
            action='menu.seed_default',
            object_id=models3.pk,
            before=None,
            after=self._menu_snapshot(models3),
            access_version=models3.version,
        )
        AccessAudit.objects.filter(pk=seed3.pk).update(
            created_at=timezone.now() - timedelta(seconds=10)
        )
        cutoff3 = timezone.now() + timedelta(seconds=2)
        confirm_result = self._call_repair_plan(
            {
                'repairs': [
                    {
                        'organization_id': org3.pk,
                        'row_id': models3.pk,
                        'expected_version': models3.version,
                        'expected_after': {'permission': 'models.manage'},
                        'fields': {'permission': 'models.manage'},
                    }
                ]
            }
        )
        self.assertEqual(confirm_result['changed'][0]['action'], 'confirmed_noop')
        self._run_menu_migration(
            '0019_menu_legacy_repair',
            'repair_legacy_0017_damage',
            legacy_applied_at=cutoff3,
        )
        models3.refresh_from_db()
        self.assertEqual(models3.permission, 'models.manage')

    def test_menu_repair_plan_validates_version_after_and_stale_rollback(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('PlanValidation')
        row = Menu.objects.create(
            organization_id=org.pk,
            key='custom',
            type='page',
            parent=None,
            title_zh='原',
            title_en='Orig',
            route_key='custom',
            permission='custom.view',
            order=5,
            enabled=True,
            system=False,
            version=3,
        )
        base = {
            'organization_id': org.pk,
            'row_id': row.pk,
            'fields': {'title_zh': '新'},
        }
        with self.assertRaises(CommandError):
            self._call_repair_plan({'repairs': [base]})
        with self.assertRaises(CommandError):
            self._call_repair_plan(
                {'repairs': [{**base, 'expected_version': row.version + 1}]}
            )
        with self.assertRaises(CommandError):
            self._call_repair_plan(
                {
                    'repairs': [
                        {
                            **base,
                            'expected_version': row.version,
                            'expected_after': {'title_zh': '不对'},
                        }
                    ]
                }
            )
        row.refresh_from_db()
        self.assertEqual(row.title_zh, '原')
        self.assertEqual(row.version, 3)
        result = self._call_repair_plan(
            {
                'repairs': [
                    {
                        **base,
                        'expected_version': row.version,
                        'expected_after': {'title_zh': '原'},
                    }
                ]
            }
        )
        self.assertEqual(len(result['changed']), 1)
        row.refresh_from_db()
        self.assertEqual(row.title_zh, '新')
        self.assertEqual(row.version, 4)
        journal = AccessAudit.objects.get(
            organization_id=org.pk,
            object_id=row.pk,
            action='menu.migration_manual_repair',
        )
        # A later write makes rollback reject rather than overwrite it.
        row.title_zh = '后续手改'
        row.version += 1
        row.save(update_fields=['title_zh', 'version'])
        with self.assertRaises(CommandError):
            call_command(
                'mzs_menu_legacy_repair',
                'rollback',
                '--journal-id',
                str(journal.pk),
                stdout=StringIO(),
            )
        row.refresh_from_db()
        self.assertEqual(row.title_zh, '后续手改')
        self.assertEqual(row.version, 5)

        # Two journals on one row roll back in reverse order and only deltas.
        org2 = self._create_org('ReverseRollback')
        row2 = Menu.objects.create(
            organization_id=org2.pk,
            key='custom2',
            type='page',
            parent=None,
            title_zh='A',
            title_en='A',
            route_key='custom2',
            permission='p1',
            order=1,
            enabled=True,
            system=False,
            version=1,
        )
        j1_before = self._menu_snapshot(row2)
        j1_after = {**j1_before, 'permission': 'p2', 'version': 2}
        j1 = AccessAudit.objects.create(
            organization_id=org2.pk,
            actor=None,
            action='menu.migration_manual_repair',
            object_id=row2.pk,
            before=j1_before,
            after=j1_after,
            access_version=0,
        )
        j2_before = dict(j1_after)
        j2_after = {**j2_before, 'title_zh': 'B', 'version': 3}
        j2 = AccessAudit.objects.create(
            organization_id=org2.pk,
            actor=None,
            action='menu.migration_manual_repair',
            object_id=row2.pk,
            before=j2_before,
            after=j2_after,
            access_version=0,
        )
        for field, value in j2_after.items():
            setattr(row2, field, value)
        row2.save()
        call_command(
            'mzs_menu_legacy_repair',
            'rollback',
            '--journal-id',
            str(j1.pk),
            '--journal-id',
            str(j2.pk),
            stdout=StringIO(),
        )
        row2.refresh_from_db()
        self.assertEqual(row2.title_zh, 'A')
        self.assertEqual(row2.permission, 'p1')
        self.assertEqual(row2.version, 4)

    def test_menu_repair_plan_conflict_and_cycle_fail_without_partial_changes(self):
        from django.core.management.base import CommandError
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('PlanConflictAtomic')
        row1 = Menu.objects.create(
            organization_id=org.pk,
            key='models',
            type='page',
            parent=None,
            title_zh='模型',
            title_en='Models',
            route_key='models',
            permission='models.view',
            order=31,
            enabled=True,
            system=True,
            version=1,
        )
        row2 = Menu.objects.create(
            organization_id=org.pk,
            key='custom_models',
            type='page',
            parent=None,
            title_zh='冲突',
            title_en='Conflict',
            route_key='models',
            permission='models.view',
            order=32,
            enabled=True,
            system=True,
            version=1,
        )
        row3 = Menu.objects.create(
            organization_id=org.pk,
            key='custom_note',
            type='page',
            parent=None,
            title_zh='原',
            title_en='Orig',
            route_key='custom_note',
            permission=None,
            order=50,
            enabled=True,
            system=False,
            version=2,
        )
        before_conflicts = {
            row.pk: self._menu_snapshot(row)
            for row in (row1, row2)
        }
        result = self._call_repair_plan(
            {
                'repairs': [
                    {
                        'organization_id': org.pk,
                        'row_id': row3.pk,
                        'expected_version': row3.version,
                        'expected_after': {'title_zh': '原'},
                        'fields': {'title_zh': '显式修复'},
                    }
                ]
            }
        )
        self.assertEqual(result['changed'][0]['action'], 'direct_repair')
        row3.refresh_from_db()
        self.assertEqual(row3.title_zh, '显式修复')
        row1.refresh_from_db()
        row2.refresh_from_db()
        self.assertEqual(
            {
                row.pk: self._menu_snapshot(row)
                for row in (row1, row2)
            },
            before_conflicts,
        )

        org2 = self._create_org('PlanCycleAtomic')
        parent = Menu.objects.create(
            organization_id=org2.pk,
            key='parent',
            type='directory',
            parent=None,
            title_zh='父',
            title_en='Parent',
            route_key=None,
            permission=None,
            order=1,
            enabled=True,
            system=False,
            version=1,
        )
        child = Menu.objects.create(
            organization_id=org2.pk,
            key='child',
            type='page',
            parent=parent,
            title_zh='子',
            title_en='Child',
            route_key='child',
            permission=None,
            order=2,
            enabled=True,
            system=False,
            version=1,
        )
        before2 = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org2.pk)
        }
        with self.assertRaises(CommandError):
            self._call_repair_plan(
                {
                    'repairs': [
                        {
                            'organization_id': org2.pk,
                            'row_id': parent.pk,
                            'expected_version': parent.version,
                            'expected_after': {'parent_id': None},
                            'fields': {'parent_id': child.pk},
                        }
                    ]
                }
            )
        after2 = {
            row.pk: self._menu_snapshot(row)
            for row in Menu.objects.filter(organization_id=org2.pk)
        }
        self.assertEqual(after2, before2)

    def test_menu_rollback_created_row_consumed_and_rejects_cycle(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('CreatedRowRollback')
        m0017 = importlib.import_module('mzs.migrations.0017_menu_directories')
        m0017.upgrade_builtin_menus(
            global_apps,
            SimpleNamespace(connection=connection),
            journal_action='menu.migration_0018_repair',
            organization_ids=[org.pk],
        )
        data_row = Menu.objects.get(organization_id=org.pk, key='data')
        data_journal = AccessAudit.objects.filter(
            organization_id=org.pk,
            object_id=data_row.pk,
            action='menu.migration_0018_repair',
        ).first()
        with self.assertRaises(CommandError):
            call_command(
                'mzs_menu_legacy_repair',
                'rollback',
                '--journal-id',
                str(data_journal.pk),
                stdout=StringIO(),
            )
        self.assertTrue(Menu.objects.filter(pk=data_row.pk).exists())

        home_row = Menu.objects.get(organization_id=org.pk, key='home')
        home_journal = AccessAudit.objects.filter(
            organization_id=org.pk,
            object_id=home_row.pk,
            action='menu.migration_0018_repair',
        ).first()
        call_command(
            'mzs_menu_legacy_repair',
            'rollback',
            '--journal-id',
            str(home_journal.pk),
            stdout=StringIO(),
        )
        self.assertFalse(Menu.objects.filter(pk=home_row.pk).exists())
        consumed = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_rollback',
            object_id=home_row.pk,
        ).latest('pk')
        self.assertEqual(consumed.after['consumed_journal_id'], home_journal.pk)
        with self.assertRaises(CommandError):
            call_command(
                'mzs_menu_legacy_repair',
                'rollback',
                '--journal-id',
                str(home_journal.pk),
                stdout=StringIO(),
            )

        # Rollback validates the final candidate graph before committing.
        org2 = self._create_org('RollbackCycle')
        parent = Menu.objects.create(
            organization_id=org2.pk,
            key='parent',
            type='directory',
            parent=None,
            title_zh='父',
            title_en='Parent',
            route_key=None,
            permission=None,
            order=1,
            enabled=True,
            system=False,
            version=2,
        )
        child = Menu.objects.create(
            organization_id=org2.pk,
            key='child',
            type='page',
            parent=parent,
            title_zh='子',
            title_en='Child',
            route_key='child',
            permission=None,
            order=2,
            enabled=True,
            system=False,
            version=1,
        )
        before_journal = {**self._menu_snapshot(parent), 'parent_id': child.pk, 'version': 1}
        after_journal = {**self._menu_snapshot(parent), 'parent_id': None, 'version': 2}
        journal = AccessAudit.objects.create(
            organization_id=org2.pk,
            actor=None,
            action='menu.migration_manual_repair',
            object_id=parent.pk,
            before=before_journal,
            after=after_journal,
            access_version=0,
        )
        with self.assertRaises(CommandError):
            call_command(
                'mzs_menu_legacy_repair',
                'rollback',
                '--journal-id',
                str(journal.pk),
                stdout=StringIO(),
            )
        parent.refresh_from_db()
        self.assertIsNone(parent.parent_id)
        self.assertEqual(parent.version, 2)

    def test_menu_repair_plan_does_not_normalize_unlisted_rows(self):
        from mzs.access.models import Menu

        self.grant()
        menus = {node['key']: node for node in self.get('system/menus').json()['results']}
        projects_id = menus['projects']['id']
        models_id = menus['models']['id']
        response = self.client.patch(
            f'/api/mzs/v1/system/menus/{projects_id}',
            {'order': 777},
            format='json',
            HTTP_IF_MATCH=f'"{menus["projects"]["version"]}"',
        )
        self.assertEqual(response.status_code, 200)
        projects = Menu.objects.get(pk=projects_id)
        models_row = Menu.objects.get(pk=models_id)
        projects_version = projects.version
        result = self._call_repair_plan(
            {
                'repairs': [
                    {
                        'organization_id': self.org.pk,
                        'row_id': models_row.pk,
                        'expected_version': models_row.version,
                        'expected_after': {'permission': 'models.view'},
                        'fields': {'permission': 'models.manage'},
                    }
                ]
            }
        )
        self.assertEqual(result['changed'][0]['action'], 'direct_repair')
        projects.refresh_from_db()
        models_row.refresh_from_db()
        self.assertEqual(projects.order, 777)
        self.assertEqual(projects.version, projects_version)
        self.assertEqual(models_row.permission, 'models.manage')

    def test_menu_rollback_versions_only_increase_and_old_if_match_is_rejected(self):
        from django.core.management import call_command
        from mzs.access.models import AccessAudit, Menu

        self.grant()
        row = Menu.objects.create(
            organization_id=self.org.pk,
            key='rollback_if_match',
            type='page',
            parent=None,
            title_zh='A',
            title_en='A',
            route_key=None,
            permission=None,
            order=77,
            enabled=True,
            system=False,
            version=1,
        )
        before = self._menu_snapshot(row)
        after = {**before, 'title_zh': 'B', 'version': 2}
        journal = AccessAudit.objects.create(
            organization_id=self.org.pk,
            actor=None,
            action='menu.migration_manual_repair',
            object_id=row.pk,
            before=before,
            after=after,
            access_version=0,
        )
        row.title_zh = 'B'
        row.version = 2
        row.save(update_fields=['title_zh', 'version'])
        call_command(
            'mzs_menu_legacy_repair',
            'rollback',
            '--journal-id',
            str(journal.pk),
            stdout=StringIO(),
        )
        row.refresh_from_db()
        self.assertEqual(row.title_zh, 'A')
        self.assertEqual(row.version, 3)

        stale = self.client.patch(
            f'/api/mzs/v1/system/menus/{row.pk}',
            {'title_zh': 'Stale'},
            format='json',
            HTTP_IF_MATCH='"2"',
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()['error']['code'], 'VERSION_CONFLICT')
        ok = self.client.patch(
            f'/api/mzs/v1/system/menus/{row.pk}',
            {'title_zh': 'C'},
            format='json',
            HTTP_IF_MATCH='"3"',
        )
        self.assertEqual(ok.status_code, 200)
        row.refresh_from_db()
        self.assertEqual(row.title_zh, 'C')
        self.assertEqual(row.version, 4)

    def test_menu_rollback_rejects_bypassing_later_noop_confirmation(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('NoopConfirmRollback')
        row = Menu.objects.create(
            organization_id=org.pk,
            key='noop_confirm',
            type='page',
            parent=None,
            title_zh='N',
            title_en='N',
            route_key=None,
            permission='p1',
            order=1,
            enabled=True,
            system=False,
            version=1,
        )
        before = self._menu_snapshot(row)
        after = {**before, 'permission': 'p2', 'version': 2}
        journal = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_manual_repair',
            object_id=row.pk,
            before=before,
            after=after,
            access_version=0,
        )
        row.permission = 'p2'
        row.version = 2
        row.save(update_fields=['permission', 'version'])
        result = self._call_repair_plan(
            {
                'repairs': [
                    {
                        'organization_id': org.pk,
                        'row_id': row.pk,
                        'expected_version': 2,
                        'expected_after': {'permission': 'p2'},
                        'fields': {'permission': 'p2'},
                    }
                ]
            }
        )
        self.assertEqual(result['changed'][0]['action'], 'confirmed_noop')
        with self.assertRaises(CommandError):
            call_command(
                'mzs_menu_legacy_repair',
                'rollback',
                '--journal-id',
                str(journal.pk),
                stdout=StringIO(),
            )
        row.refresh_from_db()
        self.assertEqual(row.permission, 'p2')
        self.assertEqual(row.version, 2)

        noop_journal = AccessAudit.objects.filter(
            organization_id=org.pk,
            object_id=row.pk,
            action='menu.migration_manual_repair',
        ).latest('pk')
        call_command(
            'mzs_menu_legacy_repair',
            'rollback',
            '--journal-id',
            str(journal.pk),
            '--journal-id',
            str(noop_journal.pk),
            stdout=StringIO(),
        )
        row.refresh_from_db()
        self.assertEqual(row.permission, 'p1')
        self.assertEqual(row.version, 3)
        with self.assertRaises(CommandError):
            call_command(
                'mzs_menu_legacy_repair',
                'rollback',
                '--journal-id',
                str(journal.pk),
                stdout=StringIO(),
            )

    def test_menu_rollback_created_and_update_same_batch_and_external_change(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('CreatedUpdateBatch')
        row = Menu.objects.create(
            organization_id=org.pk,
            key='created_batch',
            type='page',
            parent=None,
            title_zh='A',
            title_en='A',
            route_key=None,
            permission=None,
            order=1,
            enabled=True,
            system=False,
            version=1,
        )
        created = self._menu_snapshot(row)
        j1 = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_0018_repair',
            object_id=row.pk,
            before=None,
            after=created,
            access_version=0,
        )
        j2_after = {**created, 'title_zh': 'B', 'version': 2}
        j2 = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_manual_repair',
            object_id=row.pk,
            before=created,
            after=j2_after,
            access_version=0,
        )
        row.title_zh = 'B'
        row.version = 2
        row.save(update_fields=['title_zh', 'version'])
        call_command(
            'mzs_menu_legacy_repair',
            'rollback',
            '--journal-id',
            str(j1.pk),
            '--journal-id',
            str(j2.pk),
            stdout=StringIO(),
        )
        self.assertFalse(Menu.objects.filter(pk=row.pk).exists())
        consumed = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_rollback',
            object_id=row.pk,
        )
        self.assertEqual(
            {item.after['consumed_journal_id'] for item in consumed},
            {j1.pk, j2.pk},
        )

        # An external confirmation between create and update blocks the batch.
        row2 = Menu.objects.create(
            organization_id=org.pk,
            key='created_batch_external',
            type='page',
            parent=None,
            title_zh='A',
            title_en='A',
            route_key=None,
            permission=None,
            order=2,
            enabled=True,
            system=False,
            version=1,
        )
        created2 = self._menu_snapshot(row2)
        k1 = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_0018_repair',
            object_id=row2.pk,
            before=None,
            after=created2,
            access_version=0,
        )
        k2_after = {**created2, 'title_zh': 'B', 'version': 2}
        k2 = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_manual_repair',
            object_id=row2.pk,
            before=created2,
            after=k2_after,
            access_version=0,
        )
        row2.title_zh = 'B'
        row2.version = 2
        row2.save(update_fields=['title_zh', 'version'])
        AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_manual_repair',
            object_id=row2.pk,
            before=k2_after,
            after=k2_after,
            access_version=0,
        )
        with self.assertRaises(CommandError):
            call_command(
                'mzs_menu_legacy_repair',
                'rollback',
                '--journal-id',
                str(k1.pk),
                '--journal-id',
                str(k2.pk),
                stdout=StringIO(),
            )
        row2.refresh_from_db()
        self.assertEqual(row2.title_zh, 'B')
        self.assertEqual(row2.version, 2)

    def test_menu_rollback_created_parent_with_existing_child_moved_in_same_batch(self):
        from django.core.management import call_command
        from mzs.access.models import AccessAudit, Menu

        org = self._create_org('CreatedParentBatch')
        page = Menu.objects.create(
            organization_id=org.pk,
            key='existing_page',
            type='page',
            parent=None,
            title_zh='已有页面',
            title_en='Existing Page',
            route_key=None,
            permission=None,
            order=5,
            enabled=True,
            system=False,
            version=1,
        )
        created_dir = Menu.objects.create(
            organization_id=org.pk,
            key='created_dir',
            type='directory',
            parent=None,
            title_zh='新建目录',
            title_en='Created Dir',
            route_key=None,
            permission=None,
            order=6,
            enabled=True,
            system=False,
            version=1,
        )
        j1 = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_0018_repair',
            object_id=created_dir.pk,
            before=None,
            after=self._menu_snapshot(created_dir),
            access_version=0,
        )
        before_page = self._menu_snapshot(page)
        page.parent_id = created_dir.pk
        page.version = 2
        page.save(update_fields=['parent', 'version'])
        after_page = self._menu_snapshot(page)
        j2 = AccessAudit.objects.create(
            organization_id=org.pk,
            actor=None,
            action='menu.migration_manual_repair',
            object_id=page.pk,
            before=before_page,
            after=after_page,
            access_version=0,
        )
        call_command(
            'mzs_menu_legacy_repair',
            'rollback',
            '--journal-id',
            str(j1.pk),
            '--journal-id',
            str(j2.pk),
            stdout=StringIO(),
        )
        self.assertFalse(Menu.objects.filter(pk=created_dir.pk).exists())
        page.refresh_from_db()
        self.assertIsNone(page.parent_id)
        self.assertEqual(page.version, 3)
        consumed = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_rollback',
        )
        self.assertEqual(
            {item.after['consumed_journal_id'] for item in consumed},
            {j1.pk, j2.pk},
        )

    def test_menu_repair_plan_normalizes_and_validates_confirmed_mappings(self):
        from django.core.management.base import CommandError
        from mzs.access.models import Menu

        org = self._create_org('MappingJson')
        row = Menu.objects.create(
            organization_id=org.pk,
            key='legacy_models',
            type='page',
            parent=None,
            title_zh='旧',
            title_en='Old',
            route_key='models',
            permission='models.view',
            order=31,
            enabled=True,
            system=True,
            version=3,
        )
        result = self._call_repair_plan(
            {
                'confirmed_mappings': {str(org.pk): {'models': row.pk}},
                'repairs': [
                    {
                        'organization_id': org.pk,
                        'row_id': row.pk,
                        'expected_version': 3,
                        'expected_after': {'key': 'legacy_models'},
                        'fields': {'title_zh': '确认模型'},
                    }
                ],
            }
        )
        self.assertEqual(result['changed'][0]['action'], 'direct_repair')
        row.refresh_from_db()
        self.assertEqual(row.title_zh, '确认模型')
        self.assertEqual(row.key, 'models')
        self.assertTrue(row.system)

        other = Menu.objects.create(
            organization_id=org.pk,
            key='other_row',
            type='page',
            parent=None,
            title_zh='其他',
            title_en='Other',
            route_key=None,
            permission=None,
            order=50,
            enabled=True,
            system=False,
            version=1,
        )
        with self.assertRaises(CommandError):
            self._call_repair_plan(
                {
                    'confirmed_mappings': {str(org.pk): {'models': row.pk}},
                    'repairs': [
                        {
                            'organization_id': org.pk,
                            'row_id': other.pk,
                            'expected_version': other.version,
                            'fields': {'title_zh': '不应提交'},
                        }
                    ],
                }
            )
        with self.assertRaises(CommandError):
            self._call_repair_plan(
                {
                    'confirmed_mappings': {str(org.pk): {'models': row.pk}},
                    'repairs': [
                        {
                            'organization_id': org.pk,
                            'row_id': row.pk,
                            'expected_version': row.version + 1,
                            'fields': {'title_zh': '不应提交'},
                        }
                    ],
                }
            )
        with self.assertRaises(CommandError):
            self._call_repair_plan(
                {
                    'confirmed_mappings': {
                        str(org.pk): {'models': row.pk, 'projects': row.pk}
                    },
                    'repairs': [
                        {
                            'organization_id': org.pk,
                            'row_id': row.pk,
                            'expected_version': row.version,
                            'fields': {'title_zh': '不应提交'},
                        }
                    ],
                }
            )
        other.refresh_from_db()
        self.assertEqual(other.title_zh, '其他')

    def test_builtin_upgrade_net_parent_restore_does_not_bump_or_journal(self):
        from mzs.access.models import AccessAudit, Menu

        m0017 = importlib.import_module('mzs.migrations.0017_menu_directories')
        org = self._create_org('NetParentNoop')
        m0017.upgrade_builtin_menus(
            global_apps,
            SimpleNamespace(connection=connection),
            organization_ids=[org.pk],
        )
        projects = Menu.objects.get(organization_id=org.pk, key='projects')
        data = Menu.objects.get(organization_id=org.pk, key='data')
        custom_dir = Menu.objects.create(
            organization_id=org.pk,
            key='customer_dir',
            type='directory',
            parent=None,
            title_zh='客户目录',
            title_en='Customer',
            route_key=None,
            permission=None,
            order=5,
            enabled=True,
            system=False,
            version=1,
        )
        rows = list(Menu.objects.filter(organization_id=org.pk))
        mapping = m0017._resolve_builtin_identities(org.pk, rows, {})
        before_version = projects.version
        before_journals = AccessAudit.objects.filter(
            organization_id=org.pk,
            action='menu.migration_0018_repair',
        ).count()
        m0017._apply_builtin_upgrade_for_org(
            global_apps,
            SimpleNamespace(connection=connection),
            org.pk,
            mapping,
            model_permission_repair='none',
            journal_action='menu.migration_0018_repair',
            restoration_targets={projects.pk: {'parent_id': custom_dir.pk}},
        )
        projects.refresh_from_db()
        self.assertEqual(projects.parent_id, data.pk)
        self.assertEqual(projects.version, before_version)
        self.assertEqual(
            AccessAudit.objects.filter(
                organization_id=org.pk,
                action='menu.migration_0018_repair',
            ).count(),
            before_journals,
        )

    def test_task_admin_sees_model_menu_and_can_read_but_not_create_models(self):
        from mzs.access.models import MemberAccess, Role

        self.grant()
        user = get_user_model().objects.create_user(
            email='task-admin@example.test', password='password', active_organization=self.org
        )
        member = OrganizationMember.objects.create(organization=self.org, user=user)
        access, _ = MemberAccess.objects.get_or_create(member=member)
        access.roles.add(Role.objects.get(organization=self.org, key='manager'))

        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get('/api/mzs/v1/me/access')
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        keys = [node['key'] for node in payload['menu_tree']]
        self.assertIn('model_management', keys)
        self.assertIn('models', keys)
        self.assertIn('models.view', payload['permissions'])
        self.assertNotIn('models.manage', payload['permissions'])
        self.assertEqual(client.get('/api/mzs/v1/models').status_code, 200)
        self.assertEqual(client.post('/api/mzs/v1/models', {}, format='json').status_code, 403)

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

    @override_settings(MZS_ACCESS_ENFORCED=True)
    def test_project_detail_hides_foreign_organization_projects(self):
        from projects.tests.factories import ProjectFactory

        self.grant()
        project = ProjectFactory(organization=self.org, created_by=self.admin)
        foreign = ProjectFactory(organization=Organization.objects.create(title='Foreign'), created_by=self.admin)
        self.assertEqual(self.get(f'projects/{project.pk}').status_code, 200)
        response = self.get(f'projects/{foreign.pk}')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['error']['code'], 'NOT_FOUND')

    def test_mapping_dry_run_orders_roles_and_marks_unmapped_without_writes(self):
        from mzs.access.models import MemberAccess
        from projects.tests.factories import ProjectFactory

        self.grant()
        creator = get_user_model().objects.create_user(
            'creator@example.test', 'password', active_organization=self.org
        )
        creator_member = OrganizationMember.objects.create(organization=self.org, user=creator)
        other = get_user_model().objects.create_user('other@example.test', 'password', active_organization=self.org)
        other_member = OrganizationMember.objects.create(organization=self.org, user=other)
        revoked = get_user_model().objects.create_user(
            'revoked@example.test', 'password', active_organization=self.org
        )
        revoked_member = OrganizationMember.objects.create(
            organization=self.org, user=revoked, deleted_at=timezone.now()
        )
        disabled = get_user_model().objects.create_user(
            'disabled@example.test', 'password', active_organization=self.org
        )
        disabled_member = OrganizationMember.objects.create(organization=self.org, user=disabled)
        MemberAccess.objects.create(member=disabled_member, enabled=False)
        inactive = get_user_model().objects.create_user(
            'inactive@example.test', 'password', active_organization=self.org, is_active=False
        )
        inactive_member = OrganizationMember.objects.create(organization=self.org, user=inactive)
        ProjectFactory(organization=self.org, created_by=creator)

        output = StringIO()
        call_command('mzs_role_mapping', '--dry-run', '--organization-id', str(self.org.pk), stdout=output)
        rows = {row['member_id']: row for row in (json.loads(line) for line in output.getvalue().splitlines())}
        self.assertEqual(
            (rows[self.member.pk]['basis'], rows[self.member.pk]['proposed_role']), ('organization_admin', 'admin')
        )
        self.assertEqual(
            (rows[creator_member.pk]['basis'], rows[creator_member.pk]['proposed_role']),
            ('project_creator_or_manager', 'manager'),
        )
        self.assertEqual(
            (rows[other_member.pk]['basis'], rows[other_member.pk]['proposed_role']), ('other_member', 'annotator')
        )
        for member in (revoked_member, disabled_member, inactive_member):
            self.assertEqual((rows[member.pk]['basis'], rows[member.pk]['proposed_role']), ('unmapped', 'no_role'))
        for member in (creator_member, other_member, revoked_member, inactive_member):
            self.assertFalse(MemberAccess.objects.filter(member=member).exists())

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


@override_settings(MZS_ACCESS_ENFORCED=True)
class AnnotationWriteScopeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from mzs.access.models import MemberAccess, Role
        from mzs.access.services import seed_organization
        from projects.tests.factories import ProjectFactory
        from tasks.tests.factories import AnnotationFactory, TaskFactory

        cls.org = Organization.objects.create(title='Annotation scope')
        seed_organization(cls.org.pk)
        cls.users = {}
        for name, role_key in (('author', 'annotator'), ('peer', 'annotator'), ('manager', 'manager')):
            user = get_user_model().objects.create_user(
                f'{name}@example.test', 'password', active_organization=cls.org
            )
            member = OrganizationMember.objects.create(organization=cls.org, user=user)
            access = MemberAccess.objects.create(member=member)
            access.roles.add(Role.objects.get(organization=cls.org, key=role_key))
            cls.users[name] = user
        cls.project = ProjectFactory(organization=cls.org, created_by=cls.users['manager'])
        cls.task = TaskFactory(project=cls.project)
        cls.annotation = AnnotationFactory(
            task=cls.task, project=cls.project, completed_by=cls.users['author'], result=[]
        )

    def client_for(self, name):
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(self.users[name])
        return client

    def test_annotator_writes_only_own_annotations_and_manager_can_edit_others(self):
        path = f'/api/annotations/{self.annotation.pk}/'
        author = self.client_for('author')
        peer = self.client_for('peer')
        manager = self.client_for('manager')

        self.assertEqual(author.patch(path, {'result': []}, format='json').status_code, 200)
        denied = peer.patch(path, {'result': []}, format='json')
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(peer.delete(path).status_code, 403)
        self.assertEqual(manager.patch(path, {'result': []}, format='json').status_code, 200)

    def test_peer_cannot_impersonate_the_author_when_creating(self):
        peer = self.client_for('peer')
        response = peer.post(
            f'/api/tasks/{self.task.pk}/annotations/',
            {'result': [], 'completed_by': self.users['author'].pk},
            format='json',
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.task.annotations.count(), 1)
