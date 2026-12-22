from django.db import migrations


# Built-in menu layout after the hierarchy migration.  ``system=True`` is the
# durable built-in identity; rows with ``system=False`` are always treated as
# customer-owned and are never adopted by this migration.
BUILTIN_MENUS = (
    dict(key='home', menu_type='page', route_key='home', permission='dashboard.view',
         title_zh='首页', title_en='Home', order=10, parent_key=None),
    dict(key='data', menu_type='directory', route_key=None, permission=None,
         title_zh='数据接入', title_en='Data', order=20, parent_key=None),
    dict(key='projects', menu_type='page', route_key='projects', permission='projects.view',
         title_zh='项目', title_en='Projects', order=21, parent_key='data'),
    dict(key='model_management', menu_type='directory', route_key=None, permission=None,
         title_zh='模型管理', title_en='Models', order=30, parent_key=None),
    dict(key='models', menu_type='page', route_key='models', permission='models.view',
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
LEGACY_MODEL_PERMISSION = 'models.manage'
MODEL_PERMISSION = 'models.view'


def _raise_conflict(organization_id, spec, rows):
    rendered = ', '.join(f'pk={row.pk} key={row.key!r} route={row.route_key!r}' for row in rows)
    raise RuntimeError(
        'Ambiguous built-in menu identity for organization '
        f'{organization_id}, builtin key {spec["key"]!r}, route {spec["route_key"]!r}: {rendered}'
    )


def _available_key(Menu, organization_id, using, desired):
    key = desired
    if not Menu.objects.using(using).filter(organization_id=organization_id, key=key).exists():
        return key
    key = f'{desired}__mzs_builtin'
    suffix = 2
    while Menu.objects.using(using).filter(organization_id=organization_id, key=key).exists():
        key = f'{desired}__mzs_builtin_{suffix}'
        suffix += 1
    return key


def _find_renamed_builtin(Menu, organization_id, using, spec, available_rows):
    """Find an existing built-in page whose key was changed by an operator.

    Exact key matches are resolved by the caller before this fallback runs.
    Pages have a stable route_key; renamed built-in directories are resolved
    before the main loop.
    """
    if spec['menu_type'] == 'page' and spec['route_key']:
        candidates = [row for row in available_rows if row.route_key == spec['route_key']]
        if len(candidates) > 1:
            _raise_conflict(organization_id, spec, candidates)
        return candidates[0] if len(candidates) == 1 else None

    return None


def upgrade_builtin_menus(apps, schema_editor, *, repair_legacy_model_permission=False):
    """Add/repair the built-in hierarchy without adopting or rewriting customer data.

    Existing built-in rows are matched by ``system=True`` + key first, then by
    the immutable route_key for pages, then by the unique built-in directory.
    Only hierarchy fields (parent, order, type) are changed on existing rows;
    title, route, permission (including NULL), key, and enabled state survive.
    When ``repair_legacy_model_permission`` is set, an existing built-in model
    page still carrying the old default ``models.manage`` is narrowed to
    ``models.view``; customized permissions are left untouched.
    """
    using = schema_editor.connection.alias
    Organization = apps.get_model('organizations', 'Organization')
    Menu = apps.get_model('mzs', 'Menu')
    for organization_id in Organization.objects.using(using).values_list('pk', flat=True).iterator():
        system_rows = list(Menu.objects.using(using).filter(organization_id=organization_id, system=True))
        exact_by_key = {row.key: row for row in system_rows}
        matched_ids = set()
        nodes = {}

        # Reserve exact built-in key matches before any fallback matching so
        # the existing system directory cannot be mistaken for a new directory.
        for spec in BUILTIN_MENUS:
            row = exact_by_key.get(spec['key'])
            if row is not None and row.pk not in matched_ids:
                nodes[spec['key']] = row
                matched_ids.add(row.pk)

        # Resolve renamed built-in directories before creating any new
        # directories.  Default titles identify the common key-rename case;
        # a single leftover system directory is safely the old system
        # directory.  Anything still ambiguous is reported, never guessed.
        for spec in BUILTIN_MENUS:
            if spec['menu_type'] != 'directory' or spec['key'] in nodes:
                continue
            available = [row for row in system_rows if row.pk not in matched_ids]
            directories = [
                row for row in available
                if row.type == 'directory' and not row.route_key
            ]
            title_matches = [
                row for row in directories
                if row.title_zh == spec['title_zh'] and row.title_en == spec['title_en']
            ]
            if len(title_matches) > 1:
                _raise_conflict(organization_id, spec, title_matches)
            if len(title_matches) == 1:
                nodes[spec['key']] = title_matches[0]
                matched_ids.add(title_matches[0].pk)
        if 'system' not in nodes:
            available = [row for row in system_rows if row.pk not in matched_ids]
            directories = [
                row for row in available
                if row.type == 'directory' and not row.route_key
            ]
            if len(directories) == 1:
                nodes['system'] = directories[0]
                matched_ids.add(directories[0].pk)
            elif len(directories) > 1:
                system_spec = next(spec for spec in BUILTIN_MENUS if spec['key'] == 'system')
                _raise_conflict(organization_id, system_spec, directories)
        unassigned_directories = [
            spec for spec in BUILTIN_MENUS
            if spec['menu_type'] == 'directory' and spec['key'] not in nodes
        ]
        available = [row for row in system_rows if row.pk not in matched_ids]
        leftover_directories = [
            row for row in available
            if row.type == 'directory' and not row.route_key
        ]
        if leftover_directories and unassigned_directories:
            if len(leftover_directories) == 1 and len(unassigned_directories) == 1:
                nodes[unassigned_directories[0]['key']] = leftover_directories[0]
                matched_ids.add(leftover_directories[0].pk)
            else:
                _raise_conflict(organization_id, unassigned_directories[0], leftover_directories)

        for spec in BUILTIN_MENUS:
            key = spec['key']
            node = nodes.get(key)
            if node is None:
                available_rows = [row for row in system_rows if row.pk not in matched_ids]
                node = _find_renamed_builtin(Menu, organization_id, using, spec, available_rows)
                if node is not None:
                    nodes[key] = node
                    matched_ids.add(node.pk)

            parent = None
            if spec['parent_key'] is not None:
                parent = nodes.get(spec['parent_key'])
                if parent is None:
                    raise RuntimeError(
                        f'Built-in menu parent {spec["parent_key"]!r} missing for organization {organization_id}'
                    )

            if node is None:
                node = Menu.objects.using(using).create(
                    organization_id=organization_id,
                    key=_available_key(Menu, organization_id, using, key),
                    type=spec['menu_type'],
                    parent=parent,
                    title_zh=spec['title_zh'],
                    title_en=spec['title_en'],
                    route_key=spec['route_key'],
                    permission=spec['permission'],
                    order=spec['order'],
                    enabled=True,
                    system=True,
                    version=1,
                )
                nodes[key] = node
                continue

            updates = []
            if node.type != spec['menu_type']:
                node.type = spec['menu_type']
                updates.append('type')
            if node.parent_id != (parent.pk if parent is not None else None):
                node.parent_id = parent.pk if parent is not None else None
                updates.append('parent')
            if node.order != spec['order']:
                node.order = spec['order']
                updates.append('order')
            if (
                repair_legacy_model_permission
                and key == 'models'
                and node.permission == LEGACY_MODEL_PERMISSION
            ):
                node.permission = MODEL_PERMISSION
                updates.append('permission')
            if updates:
                node.version += 1
                node.save(update_fields=[*updates, 'version'])

        leftover_system = [row for row in system_rows if row.pk not in matched_ids]
        if leftover_system:
            _raise_conflict(
                organization_id,
                {'key': '<unmatched-builtin>', 'route_key': None},
                leftover_system,
            )


class Migration(migrations.Migration):
    dependencies = [('mzs', '0016_demo_seed_row')]
    operations = [
        migrations.RunPython(upgrade_builtin_menus, migrations.RunPython.noop),
    ]
