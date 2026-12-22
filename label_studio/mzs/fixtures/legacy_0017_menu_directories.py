"""Exact baseline 0017 migration used by tests to simulate a legacy upgrade.

This is a test fixture only; Django does not discover it because it lives under
``mzs/fixtures`` rather than ``mzs/migrations``.
"""
from django.db import migrations

BUILTIN_MENUS = (
    dict(key='home', menu_type='page', route_key='home', permission='dashboard.view',
         title_zh='首页', title_en='Home', order=10, parent_key=None),
    dict(key='data', menu_type='directory', route_key=None, permission=None,
         title_zh='数据接入', title_en='Data', order=20, parent_key=None),
    dict(key='projects', menu_type='page', route_key='projects', permission='projects.view',
         title_zh='项目', title_en='Projects', order=21, parent_key='data'),
    dict(key='model_management', menu_type='directory', route_key=None, permission=None,
         title_zh='模型管理', title_en='Models', order=30, parent_key=None),
    dict(key='models', menu_type='page', route_key='models', permission='models.manage',
         title_zh='模型', title_en='Models', order=31, parent_key='model_management'),
    dict(key='delivery_management', menu_type='directory', route_key=None, permission=None,
         title_zh='数据集交付', title_en='Delivery', order=40, parent_key=None),
    dict(key='deliveries', menu_type='page', route_key='deliveries', permission='deliveries.view',
         title_zh='交付', title_en='Deliveries', order=41, parent_key='delivery_management'),
    dict(key='system', menu_type='directory', route_key=None, permission=None,
         title_zh='系统管理', title_en='System', order=90, parent_key=None),
    dict(key='system_users', menu_type='page', route_key='system_users', permission='system.users.manage',
         title_zh='用户管理', title_en='Users', order=91, parent_key='system'),
    dict(key='system_roles', menu_type='page', route_key='system_roles', permission='system.roles.manage',
         title_zh='角色管理', title_en='Roles', order=92, parent_key='system'),
    dict(key='system_menus', menu_type='page', route_key='system_menus', permission='system.menus.manage',
         title_zh='菜单管理', title_en='Menus', order=93, parent_key='system'),
)

def upgrade_builtin_menus(apps, schema_editor):
    using = schema_editor.connection.alias
    Organization = apps.get_model('organizations', 'Organization')
    Menu = apps.get_model('mzs', 'Menu')
    organization_ids = list(Organization.objects.using(using).values_list('pk', flat=True))

    for organization_id in organization_ids:
        nodes = {}
        for spec in BUILTIN_MENUS:
            node = Menu.objects.using(using).filter(
                organization_id=organization_id, key=spec['key']
            ).first()
            if node is None:
                node = Menu.objects.using(using).create(
                    organization_id=organization_id,
                    key=spec['key'],
                    type=spec['menu_type'],
                    title_zh=spec['title_zh'],
                    title_en=spec['title_en'],
                    route_key=spec['route_key'],
                    permission=spec['permission'],
                    order=spec['order'],
                    enabled=True,
                    system=True,
                    version=1,
                )
            else:
                node.type = spec['menu_type']
                node.title_zh = spec['title_zh']
                node.title_en = spec['title_en']
                node.route_key = spec['route_key']
                node.permission = node.permission if node.permission is not None else spec['permission']
                node.order = spec['order']
                node.enabled = True
                node.system = True
                node.version += 1
                node.save()
            nodes[spec['key']] = node

        for spec in BUILTIN_MENUS:
            node = nodes[spec['key']]
            parent = nodes.get(spec['parent_key']) if spec['parent_key'] else None
            if node.parent_id != (parent.pk if parent else None):
                node.parent = parent
                node.version += 1
                node.save(update_fields=['parent', 'version'])

class Migration(migrations.Migration):
    dependencies = [('mzs', '0016_demo_seed_row')]
    operations = [
        migrations.RunPython(upgrade_builtin_menus, migrations.RunPython.noop),
    ]
