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

    def test_menu_directory_migration_is_idempotent_and_preserves_existing_rows(self):
        import importlib
        from types import SimpleNamespace

        from django.apps import apps as global_apps
        from django.db import connection

        from mzs.access.models import Menu

        migration = importlib.import_module('mzs.migrations.0017_menu_directories')
        org = Organization.objects.create(title='Legacy menu org')
        Menu.objects.filter(organization=org, parent__isnull=False).delete()
        Menu.objects.filter(organization=org).delete()

        old_nodes = {}
        old_specs = (
            ('home', '首页', 'Home', 'dashboard.view', None, 'home', 10),
            ('projects', '项目', 'Projects', 'projects.view', None, 'projects', 20),
            ('models', '模型', 'Models', 'models.manage', None, 'models', 30),
            ('deliveries', '交付', 'Deliveries', 'deliveries.view', None, 'deliveries', 40),
            ('system', '系统管理', 'System', None, None, None, 50),
            ('system_users', '用户管理', 'Users', 'system.users.manage', 'system', 'system_users', 60),
            ('system_roles', '角色管理', 'Roles', 'system.roles.manage', 'system', 'system_roles', 70),
            ('system_menus', '菜单管理', 'Menus', 'system.menus.manage', 'system', 'system_menus', 80),
        )
        for key, zh, en, permission, parent_key, route_key, order in old_specs:
            old_nodes[key] = Menu.objects.create(
                organization=org,
                type='directory' if key == 'system' else 'page',
                key=key,
                title_zh=zh,
                title_en=en,
                permission=permission,
                parent=old_nodes.get(parent_key) if parent_key else None,
                route_key=route_key,
                order=order,
                enabled=True,
                system=True,
                version=1,
            )
        custom = Menu.objects.create(
            organization=org,
            type='page',
            key='custom_report',
            title_zh='自定义报表',
            title_en='Custom report',
            permission='projects.view',
            parent=None,
            route_key='projects',
            order=500,
            enabled=False,
            system=False,
            version=7,
        )
        old_ids = {key: node.pk for key, node in old_nodes.items()}
        custom_id, custom_version = custom.pk, custom.version

        migration.upgrade_builtin_menus(global_apps, SimpleNamespace(connection=connection))

        self.assertEqual(Menu.objects.filter(organization=org).count(), 12)
        for key, node_id in old_ids.items():
            self.assertEqual(Menu.objects.get(organization=org, key=key).pk, node_id)
        by_key = {node.key: node for node in Menu.objects.filter(organization=org)}
        self.assertEqual(by_key['projects'].parent_id, by_key['data'].pk)
        self.assertEqual(by_key['models'].parent_id, by_key['model_management'].pk)
        self.assertEqual(by_key['deliveries'].parent_id, by_key['delivery_management'].pk)
        self.assertEqual(by_key['system_users'].parent_id, by_key['system'].pk)
        self.assertEqual(by_key['system_roles'].parent_id, by_key['system'].pk)
        self.assertEqual(by_key['system_menus'].parent_id, by_key['system'].pk)
        self.assertEqual(by_key['projects'].order, 21)
        self.assertEqual(by_key['models'].order, 31)
        self.assertEqual(by_key['deliveries'].order, 41)
        self.assertEqual(by_key['system'].order, 90)
        for key in ('data', 'model_management', 'delivery_management'):
            directory = by_key[key]
            self.assertEqual(directory.type, 'directory')
            self.assertIsNone(directory.parent_id)
            self.assertIsNone(directory.route_key)
            self.assertIsNone(directory.permission)
            self.assertTrue(directory.system)
            self.assertTrue(directory.enabled)
        self.assertEqual(by_key['models'].permission, 'models.manage')
        self.assertEqual(by_key['models'].route_key, 'models')
        preserved = Menu.objects.get(pk=custom_id)
        self.assertEqual(preserved.version, custom_version)
        self.assertFalse(preserved.enabled)
        self.assertFalse(preserved.system)

        snapshot = list(Menu.objects.filter(organization=org).order_by('pk').values())
        migration.upgrade_builtin_menus(global_apps, SimpleNamespace(connection=connection))
        self.assertEqual(list(Menu.objects.filter(organization=org).order_by('pk').values()), snapshot)

    @staticmethod
    def _seed_legacy_builtins(org, *, key_overrides=None, field_overrides=None):
        from mzs.access.models import Menu

        Menu.objects.filter(organization=org, parent__isnull=False).delete()
        Menu.objects.filter(organization=org).delete()
        key_overrides = key_overrides or {}
        field_overrides = field_overrides or {}
        old_specs = (
            ('home', '首页', 'Home', 'dashboard.view', None, 'home', 10),
            ('projects', '项目', 'Projects', 'projects.view', None, 'projects', 20),
            ('models', '模型', 'Models', 'models.manage', None, 'models', 30),
            ('deliveries', '交付', 'Deliveries', 'deliveries.view', None, 'deliveries', 40),
            ('system', '系统管理', 'System', None, None, None, 50),
            ('system_users', '用户管理', 'Users', 'system.users.manage', 'system', 'system_users', 60),
            ('system_roles', '角色管理', 'Roles', 'system.roles.manage', 'system', 'system_roles', 70),
            ('system_menus', '菜单管理', 'Menus', 'system.menus.manage', 'system', 'system_menus', 80),
        )
        old_nodes = {}
        for key, zh, en, permission, parent_key, route_key, order in old_specs:
            fields = dict(
                type='directory' if key == 'system' else 'page',
                key=key_overrides.get(key, key),
                title_zh=zh,
                title_en=en,
                permission=permission,
                parent=old_nodes.get(parent_key) if parent_key else None,
                route_key=route_key,
                order=order,
                enabled=True,
                system=True,
                version=1,
            )
            fields.update(field_overrides.get(key, {}))
            old_nodes[key] = Menu.objects.create(organization=org, **fields)
        return old_nodes

    @staticmethod
    def _run_menu_migration(module_name, function_name, **kwargs):
        import importlib
        from types import SimpleNamespace

        from django.apps import apps as global_apps
        from django.db import connection

        migration = importlib.import_module(f'mzs.migrations.{module_name}')
        getattr(migration, function_name)(global_apps, SimpleNamespace(connection=connection), **kwargs)

    @staticmethod
    def _create_member_with_role(org, email, codes, role_key='role'):
        from mzs.access.models import MemberAccess, Role

        user = get_user_model().objects.create_user(email=email, password='password', active_organization=org)
        member = OrganizationMember.objects.create(organization=org, user=user)
        role = Role.objects.create(
            organization=org, key=role_key, name=role_key, permission_codes=codes
        )
        access, _ = MemberAccess.objects.get_or_create(member=member)
        access.roles.add(role)
        return user

    def _menu_keys_for(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get('/api/mzs/v1/me/access')
        self.assertEqual(response.status_code, 200, response.content)
        return [node['key'] for node in response.json()['menu_tree']]

    def test_menu_migration_never_adopts_same_key_custom_rows(self):
        from mzs.access.models import Menu

        org = Organization.objects.create(title='Same-key custom org')
        self._seed_legacy_builtins(org)
        custom_data = Menu.objects.create(
            organization=org,
            type='directory',
            key='data',
            title_zh='客户数据',
            title_en='Custom Data',
            permission='system.menus.manage',
            parent=None,
            route_key=None,
            order=500,
            enabled=False,
            system=False,
            version=9,
        )
        custom_child = Menu.objects.create(
            organization=org,
            type='page',
            key='custom_child',
            title_zh='客户子页',
            title_en='Custom Child',
            permission='projects.view',
            parent=custom_data,
            route_key='custom_child',
            order=501,
            enabled=True,
            system=False,
            version=3,
        )
        custom_model_dir = Menu.objects.create(
            organization=org,
            type='directory',
            key='model_management',
            title_zh='客户模型目录',
            title_en='Custom Model Dir',
            permission=None,
            parent=None,
            route_key=None,
            order=502,
            enabled=False,
            system=False,
            version=4,
        )
        custom_data_id, custom_child_id, custom_model_dir_id = (
            custom_data.pk,
            custom_child.pk,
            custom_model_dir.pk,
        )

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        custom_data = Menu.objects.get(pk=custom_data_id)
        self.assertEqual(custom_data.key, 'data')
        self.assertEqual(custom_data.title_zh, '客户数据')
        self.assertEqual(custom_data.title_en, 'Custom Data')
        self.assertEqual(custom_data.permission, 'system.menus.manage')
        self.assertEqual(custom_data.order, 500)
        self.assertFalse(custom_data.enabled)
        self.assertFalse(custom_data.system)
        self.assertEqual(custom_data.version, 9)

        custom_child = Menu.objects.get(pk=custom_child_id)
        self.assertEqual(custom_child.parent_id, custom_data_id)
        self.assertFalse(custom_child.system)
        self.assertEqual(custom_child.version, 3)

        custom_model_dir = Menu.objects.get(pk=custom_model_dir_id)
        self.assertEqual(custom_model_dir.key, 'model_management')
        self.assertEqual(custom_model_dir.title_zh, '客户模型目录')
        self.assertFalse(custom_model_dir.enabled)
        self.assertFalse(custom_model_dir.system)
        self.assertEqual(custom_model_dir.version, 4)

        builtin_data = Menu.objects.get(organization=org, key='data__mzs_builtin')
        self.assertTrue(builtin_data.system)
        self.assertTrue(builtin_data.enabled)
        self.assertEqual(builtin_data.type, 'directory')
        self.assertEqual(builtin_data.title_zh, '数据接入')
        self.assertIsNone(builtin_data.route_key)
        self.assertIsNone(builtin_data.permission)
        self.assertEqual(builtin_data.order, 20)

        builtin_model_dir = Menu.objects.get(
            organization=org, key='model_management__mzs_builtin', type='directory'
        )
        self.assertTrue(builtin_model_dir.system)
        self.assertTrue(builtin_model_dir.enabled)
        self.assertEqual(builtin_model_dir.title_zh, '模型管理')

        projects = Menu.objects.get(organization=org, key='projects')
        models = Menu.objects.get(organization=org, key='models')
        deliveries = Menu.objects.get(organization=org, key='deliveries')
        self.assertEqual(projects.parent_id, builtin_data.pk)
        self.assertEqual(models.parent_id, builtin_model_dir.pk)
        self.assertEqual(deliveries.parent_id, Menu.objects.get(organization=org, key='delivery_management').pk)
        self.assertEqual(Menu.objects.filter(organization=org, key='data').count(), 1)
        self.assertEqual(Menu.objects.filter(organization=org, system=True).count(), 11)
        self.assertEqual(Menu.objects.filter(organization=org).count(), 14)

        snapshot = list(Menu.objects.filter(organization=org).order_by('pk').values())
        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')
        self.assertEqual(list(Menu.objects.filter(organization=org).order_by('pk').values()), snapshot)

    def test_menu_migration_preserves_existing_builtin_fields_permissions_and_enabled(self):
        from mzs.access.models import Menu

        org = Organization.objects.create(title='Preserve built-in org')
        old = self._seed_legacy_builtins(
            org,
            field_overrides={
                'home': {'title_zh': '定制首页', 'permission': None, 'enabled': False},
                'models': {
                    'title_zh': '定制模型',
                    'route_key': 'legacy_models',
                    'permission': 'models.bind',
                    'enabled': False,
                },
                'system': {
                    'title_zh': '定制系统',
                    'title_en': 'Custom System',
                    'permission': 'system.users.manage',
                    'enabled': False,
                },
                'system_users': {'title_zh': '定制用户', 'permission': None, 'enabled': False},
                'system_roles': {'title_zh': '定制角色', 'permission': 'models.bind'},
            },
        )
        old_ids = {key: node.pk for key, node in old.items()}

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        home = Menu.objects.get(pk=old_ids['home'])
        self.assertEqual(home.title_zh, '定制首页')
        self.assertIsNone(home.permission)
        self.assertFalse(home.enabled)
        self.assertEqual(home.order, 10)
        self.assertEqual(home.version, 1)

        models = Menu.objects.get(pk=old_ids['models'])
        self.assertEqual(models.title_zh, '定制模型')
        self.assertEqual(models.route_key, 'legacy_models')
        self.assertEqual(models.permission, 'models.bind')
        self.assertFalse(models.enabled)
        self.assertEqual(models.parent_id, Menu.objects.get(organization=org, key='model_management').pk)
        self.assertEqual(models.order, 31)
        self.assertEqual(models.version, 2)

        system = Menu.objects.get(pk=old_ids['system'])
        self.assertEqual(system.title_zh, '定制系统')
        self.assertEqual(system.title_en, 'Custom System')
        self.assertEqual(system.permission, 'system.users.manage')
        self.assertFalse(system.enabled)
        self.assertEqual(system.order, 90)
        self.assertEqual(system.version, 2)

        system_users = Menu.objects.get(pk=old_ids['system_users'])
        self.assertEqual(system_users.title_zh, '定制用户')
        self.assertIsNone(system_users.permission)
        self.assertFalse(system_users.enabled)
        self.assertEqual(system_users.parent_id, system.pk)
        self.assertEqual(system_users.order, 91)
        self.assertEqual(system_users.version, 2)

        system_roles = Menu.objects.get(pk=old_ids['system_roles'])
        self.assertEqual(system_roles.title_zh, '定制角色')
        self.assertEqual(system_roles.permission, 'models.bind')
        self.assertEqual(system_roles.parent_id, system.pk)
        self.assertEqual(system_roles.order, 92)

    def test_menu_migration_preserves_restricted_parent_and_empty_permission_visibility(self):
        from mzs.access.models import Menu

        restricted_org = Organization.objects.create(title='Restricted parent org')
        self._seed_legacy_builtins(
            restricted_org,
            field_overrides={
                'system': {'permission': 'system.users.manage'},
                'system_users': {'permission': None},
                'system_roles': {'permission': 'system.roles.manage'},
                'system_menus': {'permission': 'system.menus.manage'},
            },
        )
        restricted_user = self._create_member_with_role(
            restricted_org, 'restricted@example.test', ['system.menus.manage'], role_key='limited'
        )
        self.assertEqual(self._menu_keys_for(restricted_user), [])

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        self.assertEqual(self._menu_keys_for(restricted_user), [])
        system = Menu.objects.get(organization=restricted_org, key='system')
        self.assertEqual(system.permission, 'system.users.manage')
        self.assertEqual(system.order, 90)
        self.assertEqual(system.version, 2)

        empty_org = Organization.objects.create(title='Empty permission org')
        self._seed_legacy_builtins(
            empty_org,
            field_overrides={
                'system': {'permission': None},
                'system_users': {'permission': None},
                'system_roles': {'permission': 'system.roles.manage'},
                'system_menus': {'permission': 'system.menus.manage'},
            },
        )
        empty_user = self._create_member_with_role(
            empty_org, 'empty@example.test', ['models.bind'], role_key='empty-role'
        )
        self.assertEqual(self._menu_keys_for(empty_user), ['system', 'system_users'])

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        self.assertEqual(self._menu_keys_for(empty_user), ['system', 'system_users'])
        self.assertIsNone(Menu.objects.get(organization=empty_org, key='system_users').permission)

    def test_menu_migration_matches_changed_key_by_route_or_unique_directory_in_place(self):
        from mzs.access.models import Menu

        page_org = Organization.objects.create(title='Changed page key org')
        old = self._seed_legacy_builtins(page_org, key_overrides={'models': 'model_registry'})
        old_model_id = old['models'].pk
        custom_models = Menu.objects.create(
            organization=page_org,
            type='page',
            key='models',
            title_zh='客户模型入口',
            title_en='Custom Model Entry',
            permission='projects.view',
            parent=None,
            route_key='custom_models',
            order=500,
            enabled=False,
            system=False,
            version=8,
        )

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        row = Menu.objects.get(pk=old_model_id)
        self.assertEqual(row.key, 'model_registry')
        self.assertEqual(row.route_key, 'models')
        self.assertEqual(row.title_zh, '模型')
        self.assertEqual(row.permission, 'models.manage')
        self.assertEqual(row.parent_id, Menu.objects.get(organization=page_org, key='model_management').pk)
        self.assertEqual(row.order, 31)
        self.assertEqual(Menu.objects.filter(organization=page_org, route_key='models').count(), 1)
        self.assertEqual(Menu.objects.filter(organization=page_org, system=True, key='models').count(), 0)
        custom_models.refresh_from_db()
        self.assertEqual(custom_models.key, 'models')
        self.assertEqual(custom_models.route_key, 'custom_models')
        self.assertEqual(custom_models.version, 8)
        self.assertFalse(custom_models.system)

        snapshot = list(Menu.objects.filter(organization=page_org).order_by('pk').values())
        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')
        self.assertEqual(list(Menu.objects.filter(organization=page_org).order_by('pk').values()), snapshot)

        directory_org = Organization.objects.create(title='Changed directory key org')
        old = self._seed_legacy_builtins(directory_org, key_overrides={'system': 'renamed_system'})
        old_system_id = old['system'].pk
        child_ids = {key: old[key].pk for key in ('system_users', 'system_roles', 'system_menus')}

        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        system = Menu.objects.get(pk=old_system_id)
        self.assertEqual(system.key, 'renamed_system')
        self.assertEqual(system.order, 90)
        for key, child_id in child_ids.items():
            self.assertEqual(Menu.objects.get(pk=child_id).parent_id, old_system_id, key)
        self.assertFalse(Menu.objects.filter(organization=directory_org, system=True, key='system').exists())

    def test_menu_migration_reports_ambiguous_identity_instead_of_guessing(self):
        from mzs.access.models import Menu

        page_org = Organization.objects.create(title='Ambiguous page org')
        Menu.objects.filter(organization=page_org, parent__isnull=False).delete()
        Menu.objects.filter(organization=page_org).delete()
        for key in ('model_a', 'model_b'):
            Menu.objects.create(
                organization=page_org,
                type='page',
                key=key,
                title_zh=key,
                title_en=key,
                route_key='models',
                permission='models.view',
                order=1,
                enabled=True,
                system=True,
            )
        with self.assertRaisesRegex(RuntimeError, r'Ambiguous built-in menu identity.*organization'):
            self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        directory_org = Organization.objects.create(title='Ambiguous directory org')
        Menu.objects.filter(organization=directory_org, parent__isnull=False).delete()
        Menu.objects.filter(organization=directory_org).delete()
        for key in ('data_a', 'data_b'):
            Menu.objects.create(
                organization=directory_org,
                type='directory',
                key=key,
                title_zh='数据接入',
                title_en='Data',
                route_key=None,
                permission=None,
                order=1,
                enabled=True,
                system=True,
            )
        with self.assertRaisesRegex(RuntimeError, r'Ambiguous built-in menu identity.*organization'):
            self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

        unknown_org = Organization.objects.create(title='Unidentifiable builtin org')
        Menu.objects.create(
            organization=unknown_org,
            type='page',
            key='mystery_model',
            title_zh='旧模型',
            title_en='Old Model',
            route_key='mystery_model_route',
            permission='models.view',
            order=31,
            enabled=True,
            system=True,
        )
        with self.assertRaisesRegex(RuntimeError, r'Ambiguous built-in menu identity.*organization'):
            self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')

    def test_model_menu_permission_forward_migration_0018(self):
        from mzs.access.models import Menu

        default_org = Organization.objects.create(title='Default model permission org')
        old = self._seed_legacy_builtins(default_org)
        old_model_id = old['models'].pk
        self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')
        self.assertEqual(Menu.objects.get(pk=old_model_id).permission, 'models.manage')

        self._run_menu_migration('0018_model_menu_permission', 'repair_existing_builtin_menus')
        model = Menu.objects.get(pk=old_model_id)
        self.assertEqual(model.permission, 'models.view')
        self.assertEqual(model.title_zh, '模型')
        self.assertEqual(model.route_key, 'models')
        self.assertTrue(model.enabled)
        self.assertTrue(model.system)
        self.assertEqual(model.parent_id, Menu.objects.get(organization=default_org, key='model_management').pk)
        self.assertEqual(model.order, 31)
        snapshot = list(Menu.objects.filter(organization=default_org).order_by('pk').values())
        self._run_menu_migration('0018_model_menu_permission', 'repair_existing_builtin_menus')
        self.assertEqual(list(Menu.objects.filter(organization=default_org).order_by('pk').values()), snapshot)

        for title, permission_override, expected in (
            ('Custom model permission org', 'models.bind', 'models.bind'),
            ('Null model permission org', None, None),
        ):
            with self.subTest(title=title):
                org = Organization.objects.create(title=title)
                old = self._seed_legacy_builtins(
                    org, field_overrides={'models': {'permission': permission_override}}
                )
                old_model_id = old['models'].pk
                self._run_menu_migration('0017_menu_directories', 'upgrade_builtin_menus')
                self._run_menu_migration('0018_model_menu_permission', 'repair_existing_builtin_menus')
                self.assertEqual(Menu.objects.get(pk=old_model_id).permission, expected)
                self.assertEqual(Menu.objects.get(pk=old_model_id).pk, old_model_id)

        custom_org = Organization.objects.create(title='Custom same-key model org')
        Menu.objects.filter(organization=custom_org, parent__isnull=False).delete()
        Menu.objects.filter(organization=custom_org).delete()
        custom = Menu.objects.create(
            organization=custom_org,
            type='page',
            key='models',
            title_zh='客户模型',
            title_en='Custom Models',
            route_key='custom_models',
            permission='models.manage',
            order=7,
            enabled=False,
            system=False,
            version=6,
        )
        self._run_menu_migration('0018_model_menu_permission', 'repair_existing_builtin_menus')
        custom.refresh_from_db()
        self.assertEqual(custom.permission, 'models.manage')
        self.assertFalse(custom.system)
        self.assertEqual(custom.version, 6)
        builtin_models = Menu.objects.get(organization=custom_org, system=True, type='page', route_key='models')
        self.assertEqual(builtin_models.key, 'models__mzs_builtin')
        self.assertEqual(builtin_models.permission, 'models.view')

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
