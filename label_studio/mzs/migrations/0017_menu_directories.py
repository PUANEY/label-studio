from django.db import migrations
from django.utils import timezone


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
BUILTIN_SPECS_BY_KEY = {spec['key']: spec for spec in BUILTIN_MENUS}

# Values written by the original 0017 migration.  Kept separately so a later
# forward migration can recognise the exact old damage shape without treating
# ``system=True`` alone as proof of provenance.
LEGACY_0017_DEFAULTS = {
    spec['key']: {
        'type': spec['menu_type'],
        'title_zh': spec['title_zh'],
        'title_en': spec['title_en'],
        'route_key': spec['route_key'],
        'permission': 'models.manage' if spec['key'] == 'models' else spec['permission'],
        'order': spec['order'],
        'enabled': True,
        'system': True,
    }
    for spec in BUILTIN_MENUS
}
SNAPSHOT_FIELDS = (
    'id', 'type', 'key', 'parent_id', 'title_zh', 'title_en', 'route_key',
    'permission', 'order', 'enabled', 'system', 'version',
)
RESTORABLE_FIELDS = (
    'type', 'parent_id', 'title_zh', 'title_en', 'route_key',
    'permission', 'order', 'enabled', 'system',
)
MUTABLE_SNAPSHOT_FIELDS = (
    'key', 'type', 'parent_id', 'title_zh', 'title_en', 'route_key',
    'permission', 'order', 'enabled', 'system',
)


def snapshot_menu(row):
    return {field: getattr(row, field) for field in SNAPSHOT_FIELDS}


class MenuIdentityConflict(RuntimeError):
    def __init__(self, organization_id, conflicts):
        self.organization_id = organization_id
        self.conflicts = conflicts
        rendered = '; '.join(
            f"row_id={item['row_id']} key={item.get('key')!r} route={item.get('route_key')!r}: {item['reason']}"
            for item in conflicts
        )
        super().__init__(
            f'Menu identity conflict for organization_id={organization_id}: {rendered}'
        )


def _raise_conflicts(organization_id, conflicts):
    raise MenuIdentityConflict(organization_id, conflicts)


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


def _resolve_builtin_identities(organization_id, rows, confirmed_for_org, *, excluded_row_ids=None):
    """Resolve every built-in identity before any write.

    Exact key matches are only accepted when their type/route evidence does not
    contradict the built-in spec.  Route fallback is only used for a unique
    unclaimed row.  Duplicate routes, swapped key/route rows, and unmatched
    system rows are all reported with organization and row IDs.
    """
    excluded_row_ids = set(excluded_row_ids or [])
    specs_by_key = {spec['key']: spec for spec in BUILTIN_MENUS}
    page_specs_by_route = {
        spec['route_key']: spec for spec in BUILTIN_MENUS if spec['menu_type'] == 'page'
    }
    rows_by_pk = {row.pk: row for row in rows}
    rows_by_key = {
        row.key: row for row in rows if row.system and row.pk not in excluded_row_ids
    }
    system_rows = [
        row for row in rows if row.system and row.pk not in excluded_row_ids
    ]
    conflicts = []
    conflict_seen = set()
    claimed = {}
    mapping = {}

    def add_conflict(row, reason):
        marker = (row.pk, reason)
        if marker in conflict_seen:
            return
        conflict_seen.add(marker)
        conflicts.append({
            'row_id': row.pk,
            'key': row.key,
            'route_key': row.route_key,
            'reason': reason,
        })

    confirmed_rows = []
    for spec_key, row_id in (confirmed_for_org or {}).items():
        spec = specs_by_key.get(spec_key)
        row = rows_by_pk.get(row_id)
        if spec is None or row is None:
            if row is not None:
                add_conflict(row, f'invalid confirmed mapping for builtin {spec_key!r}')
            continue
        if row.pk in claimed:
            add_conflict(row, f'row confirmed for both {claimed[row.pk]!r} and {spec_key!r}')
            continue
        claimed[row.pk] = spec_key
        mapping[spec_key] = row
        confirmed_rows.append(row)

    candidate_rows = list(system_rows)
    for row in confirmed_rows:
        if not row.system:
            candidate_rows.append(row)

    # Exact key matches, with key/route/type contradiction checks.
    for spec in BUILTIN_MENUS:
        if spec['key'] in mapping:
            continue
        row = rows_by_key.get(spec['key'])
        if row is None or row.pk in claimed:
            continue
        reasons = []
        if row.type != spec['menu_type']:
            reasons.append(
                f"key {spec['key']!r} is a {spec['menu_type']} but row type is {row.type!r}"
            )
        if spec['menu_type'] == 'page':
            if row.route_key is not None and row.route_key != spec['route_key']:
                reasons.append(
                    f"key {spec['key']!r} expects route {spec['route_key']!r} but row route is {row.route_key!r}"
                )
        elif row.route_key is not None:
            reasons.append(
                f"directory builtin {spec['key']!r} cannot have route {row.route_key!r}"
            )
        if reasons:
            for reason in reasons:
                add_conflict(row, reason)
            continue
        claimed[row.pk] = spec['key']
        mapping[spec['key']] = row

    # Duplicate page routes are an organization-level conflict even when one of
    # the rows already claimed the standard key.  Report every related row ID.
    for spec in BUILTIN_MENUS:
        if spec['menu_type'] != 'page':
            continue
        route_rows = []
        seen_route_ids = set()
        for row in candidate_rows:
            if row.route_key == spec['route_key'] and row.pk not in seen_route_ids:
                seen_route_ids.add(row.pk)
                route_rows.append(row)
        if len(route_rows) > 1:
            ids = sorted(row.pk for row in route_rows)
            for row in route_rows:
                add_conflict(
                    row,
                    f"duplicate route {spec['route_key']!r} for builtin {spec['key']!r}; related row IDs={ids}",
                )

    # Route evidence.  Do not let a route silently steal a row whose key belongs
    # to another builtin; that is the swapped key/route corruption case.
    for row in candidate_rows:
        if row.pk in claimed or not row.route_key:
            continue
        route_spec = page_specs_by_route.get(row.route_key)
        if route_spec is None:
            continue
        key_spec = specs_by_key.get(row.key)
        if key_spec is not None and key_spec['key'] != route_spec['key']:
            add_conflict(
                row,
                f"key {row.key!r} belongs to builtin {key_spec['key']!r} but route {row.route_key!r} belongs to {route_spec['key']!r}",
            )

    for spec in BUILTIN_MENUS:
        if spec['menu_type'] != 'page' or spec['key'] in mapping:
            continue
        candidates = [
            row for row in candidate_rows
            if row.pk not in claimed and row.route_key == spec['route_key']
        ]
        if len(candidates) > 1:
            for row in candidates:
                add_conflict(row, f"duplicate route {spec['route_key']!r} for builtin {spec['key']!r}")
            continue
        if len(candidates) == 1:
            row = candidates[0]
            key_spec = specs_by_key.get(row.key)
            if key_spec is not None and key_spec['key'] != spec['key']:
                add_conflict(
                    row,
                    f"route {spec['route_key']!r} belongs to builtin {spec['key']!r} but row key is {row.key!r}",
                )
                continue
            if row.type != 'page':
                add_conflict(row, f"route {spec['route_key']!r} row type is {row.type!r}, expected 'page'")
                continue
            claimed[row.pk] = spec['key']
            mapping[spec['key']] = row

    # Directory fallback by default title, then unique leftover directory.
    directory_specs = [spec for spec in BUILTIN_MENUS if spec['menu_type'] == 'directory']
    for spec in directory_specs:
        if spec['key'] in mapping:
            continue
        available = [
            row for row in candidate_rows
            if row.pk not in claimed and row.type == 'directory' and not row.route_key
        ]
        title_matches = [
            row for row in available
            if row.title_zh == spec['title_zh'] and row.title_en == spec['title_en']
        ]
        if len(title_matches) > 1:
            for row in title_matches:
                add_conflict(row, f"duplicate default title for builtin directory {spec['key']!r}")
            continue
        if len(title_matches) == 1:
            row = title_matches[0]
            claimed[row.pk] = spec['key']
            mapping[spec['key']] = row

    if 'system' not in mapping:
        available = [
            row for row in candidate_rows
            if row.pk not in claimed and row.type == 'directory' and not row.route_key
        ]
        if len(available) == 1:
            row = available[0]
            claimed[row.pk] = 'system'
            mapping['system'] = row
        elif len(available) > 1:
            for row in available:
                add_conflict(row, 'multiple unassigned system directories; manual confirmation required')

    unassigned_directories = [spec for spec in directory_specs if spec['key'] not in mapping]
    available = [
        row for row in candidate_rows
        if row.pk not in claimed and row.type == 'directory' and not row.route_key
    ]
    if unassigned_directories and available:
        if len(unassigned_directories) == 1 and len(available) == 1:
            row = available[0]
            claimed[row.pk] = unassigned_directories[0]['key']
            mapping[unassigned_directories[0]['key']] = row
        else:
            for row in available:
                add_conflict(row, 'unassigned builtin directories; manual confirmation required')

    for row in system_rows:
        if row.pk not in claimed:
            add_conflict(row, 'unmatched system=True row; manual confirmation required')

    if conflicts:
        _raise_conflicts(organization_id, conflicts)
    return mapping


DEFAULT_SEED_ACTIONS = ('menu.seed_default', 'menu.migration_default_seed')
AUTO_MIGRATION_ACTIONS = (
    'menu.migration_0018_repair',
    'menu.migration_0019_repair',
)
EXPLICIT_PERMISSION_ACTIONS = (
    'menu.create',
    'menu.update',
    'menu.migration_manual_repair',
    'menu.migration_rollback',
)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_optional_int(value):
    return value is None or _is_int(value)


def _is_optional_str(value):
    return value is None or isinstance(value, str)


def _is_valid_menu_snapshot(value, *, menu_id=None):
    """Return True only for a complete menu snapshot with valid field types."""
    if not isinstance(value, dict):
        return False
    if any(field not in value for field in SNAPSHOT_FIELDS):
        return False
    if not _is_int(value.get('id')) or value.get('id') <= 0:
        return False
    if menu_id is not None and value.get('id') != menu_id:
        return False
    if value.get('type') not in ('page', 'directory'):
        return False
    if not isinstance(value.get('key'), str) or not value.get('key'):
        return False
    if not _is_optional_int(value.get('parent_id')):
        return False
    if not isinstance(value.get('title_zh'), str):
        return False
    if not isinstance(value.get('title_en'), str):
        return False
    if not _is_optional_str(value.get('route_key')):
        return False
    if not _is_optional_str(value.get('permission')):
        return False
    if not _is_int(value.get('order')):
        return False
    if not isinstance(value.get('enabled'), bool):
        return False
    if not isinstance(value.get('system'), bool):
        return False
    if not _is_int(value.get('version')) or value.get('version') <= 0:
        return False
    return True


def _model_permission_source_at(AccessAudit, organization_id, menu_id, using, *, at_time=None):
    """Return (source, permission, audit) for the authoritative permission event.

    When ``at_time`` is supplied only events at or before that timestamp are
    considered.  Historical default seeds are only trusted while no later
    explicit edit, manual confirmation, or rollback has superseded them.
    """
    cutoff = _as_aware(at_time) if at_time is not None else None
    audits = AccessAudit.objects.using(using).filter(
        organization_id=organization_id,
        object_id=menu_id,
        action__startswith='menu.',
    ).order_by('created_at', 'pk')
    latest = ('unknown', None, None)
    for audit in audits:
        created_at = _as_aware(audit.created_at)
        if cutoff is not None and (created_at is None or created_at > cutoff):
            continue
        before = audit.before if isinstance(audit.before, dict) else {}
        after = audit.after if isinstance(audit.after, dict) else {}
        action = audit.action
        if action in DEFAULT_SEED_ACTIONS:
            if (
                after.get('key') == 'models'
                and after.get('route_key') == 'models'
                and after.get('type') == 'page'
                and after.get('permission') == LEGACY_MODEL_PERMISSION
                and after.get('system') is True
            ):
                latest = ('default_seed', after.get('permission'), audit)
            continue
        if action in ('menu.migration_manual_repair', 'menu.migration_rollback'):
            if 'permission' in after:
                latest = ('explicit', after.get('permission'), audit)
            continue
        if action in AUTO_MIGRATION_ACTIONS:
            if (
                'permission' in after
                and before.get('permission') != after.get('permission')
            ):
                latest = ('auto_migration', after.get('permission'), audit)
            continue
        if action in ('menu.create',):
            if (
                'permission' in after
                and _is_valid_menu_snapshot(after, menu_id=menu_id)
            ):
                latest = ('explicit', after.get('permission'), audit)
            continue
        if action == 'menu.update':
            if (
                _is_valid_menu_snapshot(before, menu_id=menu_id)
                and _is_valid_menu_snapshot(after, menu_id=menu_id)
            ):
                if before.get('permission') != after.get('permission'):
                    latest = ('explicit', after.get('permission'), audit)
            elif (
                audit.before is None
                and 'permission' in after
                and _is_valid_menu_snapshot(after, menu_id=menu_id)
            ):
                # A full pre-migration snapshot recorded as menu.update with no
                # prior value is authoritative permission evidence, not an
                # unknown source.  Incomplete records are never authorization
                # evidence.
                latest = ('explicit', after.get('permission'), audit)
            continue
        if action == 'menu.migration_review':
            continue
        if 'permission' in before or 'permission' in after:
            if before.get('permission') != after.get('permission'):
                latest = ('explicit', after.get('permission'), audit)
    return latest


def _model_permission_source(AccessAudit, organization_id, menu_id, using):
    source, permission, _audit = _model_permission_source_at(
        AccessAudit, organization_id, menu_id, using
    )
    return source, permission


def _as_aware(value):
    if value is None:
        return None
    if timezone.is_naive(value):
        return timezone.make_aware(value, timezone.get_current_timezone())
    return value


def _audit_permission_changed(AccessAudit, organization_id, menu_id, using):
    source, _permission = _model_permission_source(
        AccessAudit, organization_id, menu_id, using
    )
    return source == 'explicit'


def _has_default_seed_audit(AccessAudit, organization_id, menu_id, using):
    """True only while the latest authoritative event is the default model seed."""
    source, permission = _model_permission_source(
        AccessAudit, organization_id, menu_id, using
    )
    return source == 'default_seed' and permission == LEGACY_MODEL_PERMISSION


def validate_menu_graph(organization_id, rows):
    """Validate that every parent exists in the organization and graph is acyclic."""
    rows_by_pk = {row.pk: row for row in rows}
    for row in rows:
        seen = set()
        current = row
        while current.parent_id is not None:
            if current.pk in seen:
                raise ValueError(
                    f'Menu parent cycle for organization_id={organization_id} at row_id={current.pk}'
                )
            seen.add(current.pk)
            parent = rows_by_pk.get(current.parent_id)
            if parent is None:
                raise ValueError(
                    f'Menu parent {current.parent_id} missing in organization_id={organization_id} '
                    f'for row_id={current.pk}'
                )
            current = parent


def _record_migration_review(AccessAudit, organization_id, row, using, reason):
    before = snapshot_menu(row)
    existing = AccessAudit.objects.using(using).filter(
        organization_id=organization_id,
        object_id=row.pk,
        action='menu.migration_review',
    ).order_by('pk')
    for audit in existing:
        if audit.before == before:
            return
    AccessAudit.objects.using(using).create(
        organization_id=organization_id,
        actor=None,
        action='menu.migration_review',
        object_id=row.pk,
        before=before,
        after={
            'reason': reason,
            'row_id': row.pk,
            'key': row.key,
            'route_key': row.route_key,
        },
        access_version=0,
    )


def _write_journal(AccessAudit, organization_id, row, before, after, using, action):
    AccessAudit.objects.using(using).create(
        organization_id=organization_id,
        actor=None,
        action=action,
        object_id=row.pk,
        before=before,
        after=after,
        access_version=0,
    )


def _apply_builtin_upgrade_for_org(
    apps,
    schema_editor,
    organization_id,
    mapping,
    *,
    confirmed_for_org=None,
    model_permission_repair='none',
    journal_action=None,
    preserve_order_row_ids=None,
    confirmed_model_permission_row_ids=None,
    restoration_targets=None,
    skip_model_permission_audit_row_ids=None,
):
    """Apply a pre-resolved built-in mapping for one organization.

    ``restoration_targets`` contains trusted pre-0017 row snapshots.  They are
    merged with hierarchy/permission normalization into one net update and one
    journal entry per row; when the net diff is empty no write/version bump is
    performed.
    """
    using = schema_editor.connection.alias
    Menu = apps.get_model('mzs', 'Menu')
    AccessAudit = apps.get_model('mzs', 'AccessAudit')
    confirmed_for_org = confirmed_for_org or {}
    preserve_order_row_ids = set(preserve_order_row_ids or [])
    confirmed_model_permission_row_ids = set(confirmed_model_permission_row_ids or [])
    restoration_targets = restoration_targets or {}
    skip_model_permission_audit_row_ids = set(skip_model_permission_audit_row_ids or [])
    nodes = dict(mapping)
    handled_target_ids = set()
    resolved_model_permission_row_ids = set()

    def apply_target(node, target):
        for field in RESTORABLE_FIELDS:
            if field in target and getattr(node, field) != target[field]:
                setattr(node, field, target[field])

    for spec in BUILTIN_MENUS:
        key = spec['key']
        node = nodes.get(key)
        parent = nodes.get(spec['parent_key']) if spec['parent_key'] else None
        if spec['parent_key'] is not None and parent is None:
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
            if journal_action:
                AccessAudit.objects.using(using).create(
                    organization_id=organization_id,
                    actor=None,
                    action=journal_action,
                    object_id=node.pk,
                    before=None,
                    after=snapshot_menu(node),
                    access_version=0,
                )
            continue

        before = snapshot_menu(node)
        target = restoration_targets.get(node.pk)
        if target is not None:
            handled_target_ids.add(node.pk)
            apply_target(node, target)
        if key in confirmed_for_org:
            # Confirmed duplicate/double-renamed rows keep their row ID but
            # are normalised onto the built-in identity.
            if node.type != spec['menu_type']:
                node.type = spec['menu_type']
            if node.key != key:
                desired = _available_key(Menu, organization_id, using, key)
                if desired == key and Menu.objects.using(using).filter(
                    organization_id=organization_id, key=key
                ).exclude(pk=node.pk).exists():
                    desired = f'{key}__mzs_builtin'
                node.key = desired
            if node.route_key != spec['route_key']:
                node.route_key = spec['route_key']
            if not node.system:
                node.system = True
        if node.type != spec['menu_type']:
            node.type = spec['menu_type']
        expected_parent_id = parent.pk if parent is not None else None
        if node.parent_id != expected_parent_id:
            node.parent_id = expected_parent_id
        if node.pk not in preserve_order_row_ids and node.order != spec['order']:
            node.order = spec['order']
        if model_permission_repair == 'audit' and key == 'models':
            source, permission = _model_permission_source(
                AccessAudit, organization_id, node.pk, using
            )
            proven_default = (
                node.pk in confirmed_model_permission_row_ids
                or (source == 'default_seed' and permission == LEGACY_MODEL_PERMISSION)
            )
            if node.permission == LEGACY_MODEL_PERMISSION:
                if node.pk in skip_model_permission_audit_row_ids:
                    resolved_model_permission_row_ids.add(node.pk)
                elif proven_default:
                    node.permission = MODEL_PERMISSION
                    resolved_model_permission_row_ids.add(node.pk)
                else:
                    reason = (
                        'model permission has explicit edit/confirmation/rollback history; manual confirmation required'
                        if source == 'explicit'
                        else 'model permission source unconfirmed; manual confirmation required'
                    )
                    _record_migration_review(
                        AccessAudit,
                        organization_id,
                        node,
                        using,
                        reason,
                    )
            elif node.permission == MODEL_PERMISSION and proven_default:
                resolved_model_permission_row_ids.add(node.pk)
        changed_fields = [
            field for field in MUTABLE_SNAPSHOT_FIELDS
            if before.get(field) != snapshot_menu(node).get(field)
        ]
        if changed_fields:
            save_fields = ['parent' if field == 'parent_id' else field for field in changed_fields]
            node.version += 1
            node.save(update_fields=[*save_fields, 'version'])
            if journal_action:
                _write_journal(
                    AccessAudit,
                    organization_id,
                    node,
                    before,
                    snapshot_menu(node),
                    using,
                    journal_action,
                )

    for row_id, target in restoration_targets.items():
        if row_id in handled_target_ids:
            continue
        node = Menu.objects.using(using).filter(
            pk=row_id, organization_id=organization_id
        ).first()
        if node is None:
            continue
        before = snapshot_menu(node)
        apply_target(node, target)
        changed_fields = [
            field for field in MUTABLE_SNAPSHOT_FIELDS
            if before.get(field) != snapshot_menu(node).get(field)
        ]
        if changed_fields:
            save_fields = ['parent' if field == 'parent_id' else field for field in changed_fields]
            node.version += 1
            node.save(update_fields=[*save_fields, 'version'])
            if journal_action:
                _write_journal(
                    AccessAudit,
                    organization_id,
                    node,
                    before,
                    snapshot_menu(node),
                    using,
                    journal_action,
                )

    rows = list(Menu.objects.using(using).filter(organization_id=organization_id))
    validate_menu_graph(organization_id, rows)
    return resolved_model_permission_row_ids


def upgrade_builtin_menus(
    apps,
    schema_editor,
    *,
    model_permission_repair='none',
    confirmed_mappings=None,
    journal_action=None,
    preserve_order_row_ids=None,
    confirmed_model_permission_row_ids=None,
    organization_ids=None,
    excluded_row_ids_by_organization=None,
    skip_model_permission_audit_row_ids=None,
):
    """Add/repair the built-in hierarchy without adopting or rewriting customer data.

    Existing built-in rows are matched by ``system=True`` + key first, then by
    the immutable route_key for pages, then by the unique built-in directory.
    Only hierarchy fields (parent, order, type) are changed on existing rows;
    title, route, permission (including NULL), key, and enabled state survive.
    ``confirmed_mappings`` is an optional ``{organization_id: {builtin_key: row_pk}}``
    map for duplicate/double-renamed rows whose identity was confirmed by an operator.
    """
    using = schema_editor.connection.alias
    Organization = apps.get_model('organizations', 'Organization')
    Menu = apps.get_model('mzs', 'Menu')
    AccessAudit = apps.get_model('mzs', 'AccessAudit')
    confirmed_mappings = confirmed_mappings or {}
    preserve_order_row_ids = set(preserve_order_row_ids or [])
    confirmed_model_permission_row_ids = set(confirmed_model_permission_row_ids or [])
    excluded_row_ids_by_organization = excluded_row_ids_by_organization or {}
    if organization_ids is None:
        organization_ids = list(
            Organization.objects.using(using).values_list('pk', flat=True).order_by('pk')
        )
    else:
        organization_ids = list(organization_ids)

    # Resolve organizations independently: a conflict in one organization is
    # reported and skipped so it never blocks migration of other organizations.
    plans = {}
    skipped = []
    for organization_id in organization_ids:
        rows = list(Menu.objects.using(using).filter(organization_id=organization_id))
        try:
            plans[organization_id] = _resolve_builtin_identities(
                organization_id,
                rows,
                confirmed_mappings.get(organization_id) or {},
                excluded_row_ids=excluded_row_ids_by_organization.get(organization_id) or (),
            )
        except MenuIdentityConflict as exc:
            rows_by_pk = {row.pk: row for row in rows}
            reported = set()
            for conflict in exc.conflicts:
                if conflict['row_id'] in reported:
                    continue
                reported.add(conflict['row_id'])
                row = rows_by_pk.get(conflict['row_id'])
                if row is not None:
                    _record_migration_review(
                        AccessAudit,
                        organization_id,
                        row,
                        using,
                        conflict['reason'],
                    )
            skipped.append({
                'organization_id': organization_id,
                'conflicts': exc.conflicts,
            })

    for organization_id in organization_ids:
        if organization_id not in plans:
            continue
        _apply_builtin_upgrade_for_org(
            apps,
            schema_editor,
            organization_id,
            plans[organization_id],
            confirmed_for_org=confirmed_mappings.get(organization_id) or {},
            model_permission_repair=model_permission_repair,
            journal_action=journal_action,
            preserve_order_row_ids=preserve_order_row_ids,
            confirmed_model_permission_row_ids=confirmed_model_permission_row_ids,
            skip_model_permission_audit_row_ids=skip_model_permission_audit_row_ids,
        )
    return {'skipped_organizations': skipped}


class Migration(migrations.Migration):
    dependencies = [('mzs', '0016_demo_seed_row')]
    operations = [
        migrations.RunPython(upgrade_builtin_menus, migrations.RunPython.noop),
    ]
