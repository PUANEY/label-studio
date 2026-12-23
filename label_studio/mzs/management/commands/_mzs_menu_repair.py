"""Shared helpers for the menu legacy repair command and its tests."""
from importlib import import_module
from types import SimpleNamespace

from django.apps import apps as global_apps
from django.db import connections, transaction

from mzs.access.models import AccessAudit, Menu

_0017 = import_module('mzs.migrations.0017_menu_directories')
_0018 = import_module('mzs.migrations.0018_model_menu_permission')

JOURNAL_ACTIONS = (
    'menu.migration_0018_repair',
    'menu.migration_0019_repair',
    'menu.migration_manual_repair',
)
ALLOWED_PLAN_FIELDS = set(_0017.RESTORABLE_FIELDS) | {'key'}
ROLLBACK_FIELDS = ('key',) + tuple(_0017.RESTORABLE_FIELDS)
NON_WRITE_AUDIT_ACTIONS = ('menu.migration_review', 'menu.migration_rollback')


class _Rollback(Exception):
    pass


def _schema_editor(using):
    return SimpleNamespace(connection=connections[using])


def _organization_model():
    return global_apps.get_model('organizations', 'Organization')


def _lock_organizations(using, organization_ids):
    Organization = _organization_model()
    return list(
        Organization.objects.using(using)
        .select_for_update()
        .filter(pk__in=sorted(set(organization_ids)))
        .order_by('pk')
    )


def _menu_snapshot(row):
    return _0017.snapshot_menu(row)


def _field_value(row, field):
    if field == 'id':
        return row.pk
    return getattr(row, field)


def audit_legacy_menu_state(using='default', organization_id=None):
    """Report ambiguous legacy rows and journals without changing data."""
    connection = connections[using]
    Organization = _organization_model()
    org_qs = Organization.objects.using(using).order_by('pk')
    if organization_id is not None:
        org_qs = org_qs.filter(pk=organization_id)
    organizations = []
    for org in org_qs:
        rows = list(Menu.objects.using(using).filter(organization_id=org.pk))
        rows_by_pk = {row.pk: row for row in rows}
        evaluation = _0018.evaluate_legacy_restore_candidates(
            global_apps,
            _schema_editor(using),
            org.pk,
        )
        details_by_id = {item['row_id']: item for item in evaluation['details']}
        damaged_rows = []
        for row_id, detail in details_by_id.items():
            if detail.get('status') not in ('eligible', 'pending', 'already_repaired'):
                continue
            row = rows_by_pk.get(row_id)
            if row is None:
                continue
            damaged_rows.append({
                'row_id': row.pk,
                'key': row.key,
                'route_key': row.route_key,
                'status': detail.get('status'),
                'pending_confirmation': detail.get('status') == 'pending',
                'reasons': [detail.get('reason')] if detail.get('reason') else [],
                'evidence': detail.get('evidence'),
            })
        reviews = [
            {
                'row_id': item['row_id'],
                'reason': item['reason'],
            }
            for item in evaluation['reviews']
        ]
        journals = list(
            AccessAudit.objects.using(using)
            .filter(
                organization_id=org.pk,
                action__in=JOURNAL_ACTIONS,
            )
            .order_by('created_at', 'pk')
        )
        unverified_permissions = []
        for row in rows:
            if row.key != 'models' or row.permission != _0017.LEGACY_MODEL_PERMISSION:
                continue
            source, _permission = _0017._model_permission_source(
                AccessAudit, org.pk, row.pk, using
            )
            if source != 'default_seed':
                unverified_permissions.append({
                    'row_id': row.pk,
                    'key': row.key,
                    'reason': 'model permission source unconfirmed; manual confirmation required',
                    'source': source,
                })
        proposed_rows = []
        for row in rows:
            snapshot = _menu_snapshot(row)
            if row.pk in evaluation['targets']:
                snapshot.update(evaluation['targets'][row.pk])
            proposed_rows.append(_0018._proposed_row(snapshot))
        conflicts = []
        try:
            _0017._resolve_builtin_identities(
                org.pk,
                proposed_rows,
                {},
                excluded_row_ids=evaluation['excluded_row_ids'],
            )
        except _0017.MenuIdentityConflict as exc:
            conflicts = exc.conflicts
        organizations.append({
            'organization_id': org.pk,
            'legacy_0017_cutoff': evaluation['cutoff'],
            'would_auto_restore': bool(evaluation['targets']),
            'damaged_rows': damaged_rows,
            'pending_reviews': reviews,
            'unverified_model_permissions': unverified_permissions,
            'identity_conflicts': conflicts,
            'journals': [
                {
                    'id': audit.pk,
                    'action': audit.action,
                    'object_id': audit.object_id,
                    'before': audit.before,
                    'after': audit.after,
                    'created_at': audit.created_at,
                }
                for audit in journals
            ],
        })
    return {'organizations': organizations}


def _validate_plan_entries(plan):
    repairs = plan.get('repairs') if isinstance(plan, dict) else None
    if not isinstance(repairs, list) or not repairs:
        raise ValueError('plan must contain a non-empty repairs list')
    seen_rows = set()
    for entry in repairs:
        if not isinstance(entry, dict):
            raise ValueError('each repair entry must be an object')
        try:
            organization_id = int(entry['organization_id'])
            row_id = int(entry['row_id'])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError('each repair entry requires organization_id and row_id') from exc
        if (organization_id, row_id) in seen_rows:
            raise ValueError(
                f'duplicate repair entry for organization_id={organization_id}, row_id={row_id}'
            )
        seen_rows.add((organization_id, row_id))
        fields = entry.get('fields')
        if not isinstance(fields, dict) or not fields:
            raise ValueError('each repair entry requires a non-empty fields object')
        invalid = sorted(set(fields) - ALLOWED_PLAN_FIELDS)
        if invalid:
            raise ValueError(f'unsupported menu fields in repair plan: {invalid}')
        if 'expected_version' not in entry:
            raise ValueError(
                f'repair entry for row_id={row_id} requires expected_version'
            )
        try:
            int(entry['expected_version'])
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f'repair entry for row_id={row_id} has invalid expected_version'
            ) from exc
        expected_after = entry.get('expected_after')
        if expected_after is not None:
            if not isinstance(expected_after, dict) or not expected_after:
                raise ValueError(
                    f'repair entry for row_id={row_id} has invalid expected_after'
                )
            invalid_after = sorted(set(expected_after) - set(_0017.SNAPSHOT_FIELDS))
            if invalid_after:
                raise ValueError(
                    f'unsupported expected_after fields for row_id={row_id}: {invalid_after}'
                )
    return repairs


def _normalize_confirmed_mappings(plan, repairs):
    raw = plan.get('confirmed_mappings') if isinstance(plan, dict) else None
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError('confirmed_mappings must be an object')
    repair_rows = {
        (int(entry['organization_id']), int(entry['row_id']))
        for entry in repairs
    }
    normalized = {}
    for org_key, mapping in raw.items():
        try:
            organization_id = int(org_key)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f'invalid confirmed_mappings organization key: {org_key!r}'
            ) from exc
        if organization_id in normalized:
            raise ValueError(
                f'duplicate confirmed_mappings for organization_id={organization_id}'
            )
        if not isinstance(mapping, dict) or not mapping:
            raise ValueError(
                f'confirmed_mappings for organization_id={organization_id} '
                'must be a non-empty object'
            )
        org_map = {}
        mapped_rows = {}
        for spec_key, row_value in mapping.items():
            if spec_key not in _0017.BUILTIN_SPECS_BY_KEY:
                raise ValueError(
                    f'unknown builtin key in confirmed_mappings: {spec_key!r}'
                )
            if isinstance(row_value, bool):
                raise ValueError(
                    f'invalid row id for confirmed mapping {spec_key!r}: {row_value!r}'
                )
            try:
                row_id = int(row_value)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f'invalid row id for confirmed mapping {spec_key!r}: {row_value!r}'
                ) from exc
            if (organization_id, row_id) not in repair_rows:
                raise ValueError(
                    f'confirmed mapping for organization_id={organization_id} '
                    f'builtin {spec_key!r} row_id={row_id} is not consumed by a repair entry'
                )
            if row_id in mapped_rows:
                raise ValueError(
                    f'row_id={row_id} confirmed for multiple builtins in '
                    f'organization_id={organization_id}'
                )
            mapped_rows[row_id] = spec_key
            org_map[spec_key] = row_id
        normalized[organization_id] = org_map
    return normalized


def _apply_plan_fields(row, fields, *, using):
    updates = []
    for field, value in fields.items():
        if field == 'parent_id':
            if value is not None and not Menu.objects.using(using).filter(
                organization_id=row.organization_id, pk=value
            ).exists():
                raise ValueError(
                    f'parent_id={value} does not exist in organization_id={row.organization_id}'
                )
            if row.parent_id != value:
                row.parent_id = value
                updates.append('parent')
        elif field == 'key':
            if row.key != value:
                if Menu.objects.using(using).filter(
                    organization_id=row.organization_id, key=value
                ).exclude(pk=row.pk).exists():
                    raise ValueError(
                        f'key {value!r} already exists in organization_id={row.organization_id}'
                    )
                row.key = value
                updates.append('key')
        else:
            if getattr(row, field) != value:
                setattr(row, field, value)
                updates.append(field)
    return list(dict.fromkeys(updates))


def _apply_confirmed_mapping_identity(row, spec_key, *, using):
    """Apply only the explicitly confirmed built-in identity to one row."""
    spec = _0017.BUILTIN_SPECS_BY_KEY[spec_key]
    if row.type != spec['menu_type']:
        row.type = spec['menu_type']
    if row.key != spec['key']:
        row.key = _0017._available_key(
            Menu, row.organization_id, using, spec['key']
        )
    if row.route_key != spec['route_key']:
        row.route_key = spec['route_key']
    if not row.system:
        row.system = True


def run_menu_repair_plan(using, plan, *, dry_run=False):
    """Apply explicit row-ID repairs without implicit organization normalization."""
    connection = connections[using]
    repairs = _validate_plan_entries(plan)
    confirmed_mappings = _normalize_confirmed_mappings(plan, repairs)
    organization_ids = sorted({int(entry['organization_id']) for entry in repairs})
    mapping_by_row = {
        (organization_id, row_id): spec_key
        for organization_id, mapping in confirmed_mappings.items()
        for spec_key, row_id in mapping.items()
    }
    changed = []
    try:
        with transaction.atomic(using=using):
            _lock_organizations(using, organization_ids)
            rows_by_key = {}
            for entry in repairs:
                organization_id = int(entry['organization_id'])
                row_id = int(entry['row_id'])
                row = (
                    Menu.objects.using(using)
                    .filter(organization_id=organization_id, pk=row_id)
                    .first()
                )
                if row is None:
                    raise ValueError(
                        f'Menu row {row_id} not found in organization_id={organization_id}'
                    )
                rows_by_key[(organization_id, row_id)] = row
                expected_version = int(entry['expected_version'])
                if row.version != expected_version:
                    raise ValueError(
                        f'Menu row {row_id} version conflict: expected {expected_version}, '
                        f'current {row.version}'
                    )
                expected_after = entry.get('expected_after')
                if expected_after:
                    mismatched = {
                        field: {
                            'expected': value,
                            'current': _field_value(row, field),
                        }
                        for field, value in expected_after.items()
                        if _field_value(row, field) != value
                    }
                    if mismatched:
                        raise ValueError(
                            f'Menu row {row_id} after-image conflict: {mismatched}'
                        )
                parent_id = entry['fields'].get('parent_id')
                if parent_id is not None and parent_id != row.pk:
                    if not Menu.objects.using(using).filter(
                        organization_id=organization_id, pk=parent_id
                    ).exists():
                        raise ValueError(
                            f'parent_id={parent_id} does not exist in organization_id={organization_id}'
                        )
                if parent_id == row.pk:
                    raise ValueError(f'Menu row {row.pk} cannot be its own parent')

            # Confirmed mappings are explicit operator assertions.  Validate that
            # every mapping belongs to the same organization and consumes a
            # version-checked repair entry; never use it to normalize other rows.
            for organization_id, mapping in confirmed_mappings.items():
                for spec_key, row_id in mapping.items():
                    row = rows_by_key.get((organization_id, row_id))
                    if row is None:
                        raise ValueError(
                            f'confirmed mapping row {row_id} not found in '
                            f'organization_id={organization_id}'
                        )

            for entry in repairs:
                organization_id = int(entry['organization_id'])
                row_id = int(entry['row_id'])
                row = rows_by_key[(organization_id, row_id)]
                before = _menu_snapshot(row)
                _apply_plan_fields(row, entry['fields'], using=using)
                confirmed_spec = mapping_by_row.get((organization_id, row_id))
                if confirmed_spec is not None:
                    _apply_confirmed_mapping_identity(row, confirmed_spec, using=using)
                after_fields = _menu_snapshot(row)
                changed_fields = [
                    field for field in _0017.MUTABLE_SNAPSHOT_FIELDS
                    if before.get(field) != after_fields.get(field)
                ]
                if not changed_fields:
                    # An explicit no-op plan entry is still an operator
                    # confirmation (for example keeping models.manage).  Record
                    # it without bumping the menu row version.
                    after = _menu_snapshot(row)
                    AccessAudit.objects.using(using).create(
                        organization_id=organization_id,
                        actor=None,
                        action='menu.migration_manual_repair',
                        object_id=row.pk,
                        before=before,
                        after=after,
                        access_version=0,
                    )
                    changed.append({
                        'organization_id': organization_id,
                        'row_id': row.pk,
                        'action': 'confirmed_noop',
                        'before': before,
                        'after': after,
                    })
                    continue
                save_fields = [
                    'parent' if field == 'parent_id' else field
                    for field in changed_fields
                ]
                row.version += 1
                row.save(update_fields=[*dict.fromkeys(save_fields), 'version'])
                after = _menu_snapshot(row)
                AccessAudit.objects.using(using).create(
                    organization_id=organization_id,
                    actor=None,
                    action='menu.migration_manual_repair',
                    object_id=row.pk,
                    before=before,
                    after=after,
                    access_version=0,
                )
                changed.append({
                    'organization_id': organization_id,
                    'row_id': row.pk,
                    'action': 'direct_repair',
                    'before': before,
                    'after': after,
                })

            for organization_id in organization_ids:
                rows = list(Menu.objects.using(using).filter(organization_id=organization_id))
                _0017.validate_menu_graph(organization_id, rows)
            if dry_run:
                raise _Rollback()
    except _Rollback:
        return {
            'dry_run': True,
            'changed': changed,
            'confirmed_mappings': confirmed_mappings,
        }
    return {
        'dry_run': False,
        'changed': changed,
        'confirmed_mappings': confirmed_mappings,
    }


def _validate_rollback_row(row, journal, after, before):
    current = _menu_snapshot(row)
    if not isinstance(after, dict) or not isinstance(before, dict):
        raise ValueError(f'journal {journal.pk} has invalid before/after snapshots')
    expected_version = after.get('version')
    if expected_version is not None and current.get('version') != expected_version:
        raise ValueError(
            f'journal {journal.pk} version conflict: expected after version '
            f'{expected_version}, current {current.get("version")}'
        )
    mismatched = {
        field: {'expected': after.get(field), 'current': current.get(field)}
        for field in _0017.SNAPSHOT_FIELDS
        if current.get(field) != after.get(field)
    }
    if mismatched:
        raise ValueError(
            f'journal {journal.pk} after-image conflict; later change detected: {mismatched}'
        )
    return current


def _plan_row_rollback(using, organization_id, row_id, journals, selected_ids):
    journals = sorted(journals, key=lambda audit: audit.pk, reverse=True)
    earliest_pk = min(audit.pk for audit in journals)
    external = (
        AccessAudit.objects.using(using)
        .filter(
            organization_id=organization_id,
            object_id=row_id,
            pk__gt=earliest_pk,
        )
        .exclude(action='menu.migration_review')
        .exclude(pk__in=selected_ids)
        .exists()
    )
    if external:
        raise ValueError(
            f'row {row_id} has later audit references outside the rollback batch; '
            f'cannot roll back journal {journals[0].pk}'
        )
    row = (
        Menu.objects.using(using)
        .filter(organization_id=organization_id, pk=row_id)
        .first()
    )
    if row is None:
        raise ValueError(
            f'Menu row {row_id} for journal {journals[0].pk} no longer exists'
        )
    current = _menu_snapshot(row)
    simulated = dict(current)
    consumed = []
    delete_row = False
    first = True
    for journal in journals:
        before = journal.before if isinstance(journal.before, dict) else None
        after = journal.after if isinstance(journal.after, dict) else None
        if before is None:
            if not isinstance(after, dict):
                raise ValueError(f'journal {journal.pk} has invalid before/after snapshots')
            if delete_row or simulated is None:
                raise ValueError(
                    f'journal {journal.pk} has invalid creation order for row {row_id}'
                )
            mismatched = {
                field: {'expected': after.get(field), 'current': simulated.get(field)}
                for field in _0017.SNAPSHOT_FIELDS
                if field != 'version' and simulated.get(field) != after.get(field)
            }
            if mismatched:
                raise ValueError(
                    f'journal {journal.pk} after-image conflict; later change detected: {mismatched}'
                )
            delete_row = True
            simulated = None
            consumed.append(journal)
            first = False
            continue
        if not isinstance(after, dict) or simulated is None:
            raise ValueError(f'journal {journal.pk} has invalid before/after snapshots')
        mismatched = {}
        for field in _0017.SNAPSHOT_FIELDS:
            if field == 'version':
                if first and after.get('version') is not None and simulated.get('version') != after.get('version'):
                    mismatched[field] = {
                        'expected': after.get('version'),
                        'current': simulated.get('version'),
                    }
            elif simulated.get(field) != after.get(field):
                mismatched[field] = {
                    'expected': after.get(field),
                    'current': simulated.get(field),
                }
        if mismatched:
            raise ValueError(
                f'journal {journal.pk} after-image conflict; later change detected: {mismatched}'
            )
        for field in _0017.MUTABLE_SNAPSHOT_FIELDS:
            if before.get(field) != after.get(field):
                simulated[field] = before.get(field)
        consumed.append(journal)
        first = False
    if delete_row:
        return {
            'organization_id': organization_id,
            'row_id': row_id,
            'row': row,
            'delete': True,
            'consumed': consumed,
            'current': current,
            'final': None,
            'delta_fields': [],
        }
    delta_fields = [
        field for field in _0017.MUTABLE_SNAPSHOT_FIELDS
        if current.get(field) != simulated.get(field)
    ]
    return {
        'organization_id': organization_id,
        'row_id': row_id,
        'row': row,
        'delete': False,
        'consumed': consumed,
        'current': current,
        'final': simulated,
        'delta_fields': delta_fields,
    }


def rollback_menu_repair_journals(using, journal_ids, *, dry_run=False):
    """Roll back selected journals atomically in reverse application order."""
    connection = connections[using]
    ids = sorted(set(int(pk) for pk in journal_ids))
    if not ids:
        raise ValueError('at least one journal id is required')
    rolled_back = []
    try:
        with transaction.atomic(using=using):
            journals = list(
                AccessAudit.objects.using(using)
                .filter(action__in=JOURNAL_ACTIONS, pk__in=ids)
                .order_by('pk')
            )
            found = {audit.pk for audit in journals}
            missing = sorted(set(ids) - found)
            if missing:
                raise ValueError(f'not repairable rollback journals: {missing}')
            consumed_ids = set(
                AccessAudit.objects.using(using)
                .filter(
                    action='menu.migration_rollback',
                    after__consumed_journal_id__in=ids,
                )
                .values_list('after__consumed_journal_id', flat=True)
            )
            already = sorted(set(ids) & consumed_ids)
            if already:
                raise ValueError(f'journals already consumed by rollback: {already}')
            organization_ids = sorted({audit.organization_id for audit in journals})
            _lock_organizations(using, organization_ids)

            grouped = {}
            for journal in journals:
                grouped.setdefault((journal.organization_id, journal.object_id), []).append(journal)
            selected_ids = {journal.pk for journal in journals}
            plans = [
                _plan_row_rollback(using, org_id, row_id, group, selected_ids)
                for (org_id, row_id), group in grouped.items()
            ]

            plan_by_row = {
                (plan['organization_id'], plan['row_id']): plan
                for plan in plans
            }
            for organization_id in sorted({plan['organization_id'] for plan in plans if plan['delete']}):
                org_delete_plans = [
                    plan for plan in plans
                    if plan['delete'] and plan['organization_id'] == organization_id
                ]
                final_parent = {}
                deleted_rows = set()
                current_rows = list(
                    Menu.objects.using(using)
                    .filter(organization_id=organization_id)
                    .values('pk', 'parent_id')
                )
                for item in current_rows:
                    row_id = item['pk']
                    plan = plan_by_row.get((organization_id, row_id))
                    if plan is not None and plan['delete']:
                        deleted_rows.add(row_id)
                        final_parent[row_id] = None
                    elif plan is not None:
                        final_parent[row_id] = plan['final'].get('parent_id')
                    else:
                        final_parent[row_id] = item['parent_id']
                for plan in org_delete_plans:
                    row_id = plan['row_id']
                    outside_children = [
                        child_id for child_id, parent_id in final_parent.items()
                        if parent_id == row_id and child_id not in deleted_rows
                    ]
                    if outside_children:
                        raise ValueError(
                            f'journal {plan["consumed"][0].pk} row {row_id} still has children; cannot delete'
                        )

            # Apply updates first, then delete created rows deepest-first.
            for plan in plans:
                if plan['delete']:
                    continue
                row = plan['row']
                for field in plan['delta_fields']:
                    setattr(row, field, plan['final'].get(field))
                row.version = row.version + 1
                save_fields = [
                    'parent' if field == 'parent_id' else field
                    for field in plan['delta_fields']
                ]
                row.save(update_fields=[*dict.fromkeys(save_fields), 'version'])
                after_snapshot = _menu_snapshot(row)
                for journal in plan['consumed']:
                    AccessAudit.objects.using(using).create(
                        organization_id=plan['organization_id'],
                        actor=None,
                        action='menu.migration_rollback',
                        object_id=plan['row_id'],
                        before=plan['current'],
                        after={
                            **after_snapshot,
                            'consumed_journal_id': journal.pk,
                        },
                        access_version=0,
                    )
                    rolled_back.append({
                        'journal_id': journal.pk,
                        'organization_id': plan['organization_id'],
                        'row_id': plan['row_id'],
                        'action': 'restored_delta',
                        'fields': plan['delta_fields'],
                    })

            delete_plans = [plan for plan in plans if plan['delete']]
            for organization_id in sorted({plan['organization_id'] for plan in delete_plans}):
                parent_map = dict(
                    Menu.objects.using(using)
                    .filter(organization_id=organization_id)
                    .values_list('pk', 'parent_id')
                )

                def depth(row_id):
                    seen = set()
                    value = 0
                    current_id = row_id
                    while current_id is not None and current_id not in seen:
                        seen.add(current_id)
                        current_id = parent_map.get(current_id)
                        value += 1
                    return value

                for plan in sorted(
                    [item for item in delete_plans if item['organization_id'] == organization_id],
                    key=lambda item: depth(item['row_id']),
                    reverse=True,
                ):
                    row = plan['row']
                    current = _menu_snapshot(row)
                    row.delete()
                    for journal in plan['consumed']:
                        AccessAudit.objects.using(using).create(
                            organization_id=plan['organization_id'],
                            actor=None,
                            action='menu.migration_rollback',
                            object_id=plan['row_id'],
                            before=current,
                            after={
                                'consumed_journal_id': journal.pk,
                                'row_id': plan['row_id'],
                                'deleted': True,
                            },
                            access_version=0,
                        )
                        rolled_back.append({
                            'journal_id': journal.pk,
                            'organization_id': plan['organization_id'],
                            'row_id': plan['row_id'],
                            'action': 'deleted_created_row',
                        })

            for organization_id in organization_ids:
                rows = list(Menu.objects.using(using).filter(organization_id=organization_id))
                _0017.validate_menu_graph(organization_id, rows)
            if dry_run:
                raise _Rollback()
    except _Rollback:
        return {'dry_run': True, 'rolled_back': rolled_back}
    return {'dry_run': False, 'rolled_back': rolled_back}
