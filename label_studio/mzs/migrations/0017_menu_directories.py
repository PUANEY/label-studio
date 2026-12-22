from django.db import migrations

# Built-in navigation tree. Parent keys are listed before their children so the
# migration can attach each node in one pass on both PostgreSQL and SQLite.
# (key, type, title_zh, title_en, permission, parent_key, route_key, order)
BUILTIN_MENUS = (
    ('home', 'page', '首页', 'Home', 'dashboard.view', None, 'home', 10),
    ('data', 'directory', '数据接入', 'Data', None, None, None, 20),
    ('projects', 'page', '项目', 'Projects', 'projects.view', 'data', 'projects', 21),
    ('model_management', 'directory', '模型管理', 'Models', None, None, None, 30),
    ('models', 'page', '模型', 'Models', 'models.manage', 'model_management', 'models', 31),
    ('delivery_management', 'directory', '数据集交付', 'Delivery', None, None, None, 40),
    ('deliveries', 'page', '交付', 'Deliveries', 'deliveries.view', 'delivery_management', 'deliveries', 41),
    ('system', 'directory', '系统管理', 'System', None, None, None, 90),
    ('system_users', 'page', '用户管理', 'Users', 'system.users.manage', 'system', 'system_users', 91),
    ('system_roles', 'page', '角色管理', 'Roles', 'system.roles.manage', 'system', 'system_roles', 92),
    ('system_menus', 'page', '菜单管理', 'Menus', 'system.menus.manage', 'system', 'system_menus', 93),
)


def upgrade_builtin_menus(apps, schema_editor):
    using = schema_editor.connection.alias
    Organization = apps.get_model('organizations', 'Organization')
    Menu = apps.get_model('mzs', 'Menu')
    organization_ids = Organization.objects.using(using).values_list('pk', flat=True)
    for organization_id in organization_ids.iterator():
        nodes = {}
        for key, menu_type, title_zh, title_en, permission, parent_key, route_key, order in BUILTIN_MENUS:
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
