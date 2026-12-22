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


def upgrade_builtin_menus(apps, schema_editor, *, organization_ids=None):
    using = schema_editor.connection.alias
    Organization = apps.get_model('organizations', 'Organization')
    Menu = apps.get_model('mzs', 'Menu')
    if organization_ids is None:
        organization_ids = list(
            Organization.objects.using(using).values_list('pk', flat=True)
        )
    for organization_id in organization_ids:
        nodes = {}
        for spec in BUILTIN_MENUS:
            key = spec['key']
            menu_type = spec['menu_type']
            title_zh = spec['title_zh']
            title_en = spec['title_en']
            permission = spec['permission']
            parent_key = spec['parent_key']
            route_key = spec['route_key']
            order = spec['order']
            parent = nodes.get(parent_key) if parent_key else None
            parent_id = parent.pk if parent is not None else None
            node, created = Menu.objects.using(using).get_or_create(
                organization_id=organization_id,
                key=key,
                defaults={
                    'type': menu_type,
                    'parent': parent,
                    'title_zh': title_zh,
                    'title_en': title_en,
                    'route_key': route_key,
                    'permission': permission,
                    'order': order,
                    'enabled': True,
                    'system': True,
                },
            )
            if not created:
                if menu_type == 'directory':
                    updates = {
                        'type': 'directory',
                        'parent_id': parent_id,
                        'title_zh': title_zh,
                        'title_en': title_en,
                        'route_key': None,
                        'permission': None,
                        'order': order,
                        'enabled': True,
                    }
                else:
                    # Preserve existing page titles and access-control fields; only
                    # repair the built-in structure and ordering in place.
                    updates = {
                        'type': 'page',
                        'parent_id': parent_id,
                        'order': order,
                        'route_key': node.route_key or route_key,
                        'permission': node.permission if node.permission is not None else permission,
                    }
                updates['system'] = True
                changed = []
                for field, value in updates.items():
                    if getattr(node, field) != value:
                        setattr(node, field, value)
                        changed.append(field)
                if changed:
                    node.version += 1
                    node.save(update_fields=[*changed, 'version'])
            nodes[key] = node


class Migration(migrations.Migration):
    dependencies = [('mzs', '0016_demo_seed_row')]
    operations = [migrations.RunPython(upgrade_builtin_menus, migrations.RunPython.noop)]
