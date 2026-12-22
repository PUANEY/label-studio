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


def run_menu_repair_plan(using, plan, *, dry_run=False):
    """Apply an explicit row-ID plan with expected-version and after checks."""
    connection = connections[using]
    repairs = _validate_plan_entries(plan)
    organization_ids = sorted({int(entry['organization_id']) for entry in repairs})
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

            for entry in repairs:
                organization_id = int(entry['organization_id'])
                row_id = int(entry['row_id'])
                row = rows_by_key[(organization_id, row_id)]
                before = _menu_snapshot(row)
                updates = _apply_plan_fields(row, entry['fields'], using=using)
                if not updates:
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
                row.version += 1
                row.save(update_fields=[*updates, 'version'])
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

            schema_editor = _schema_editor(using)
            for organization_id in organization_ids:
                result = _0017.upgrade_builtin_menus(
                    global_apps,
                    schema_editor,
                    model_permission_repair='audit',
                    confirmed_mappings=plan.get('confirmed_mappings') or {},
                    journal_action='menu.migration_manual_repair',
                    organization_ids=[organization_id],
                )
                if result['skipped_organizations']:
                    skipped = result['skipped_organizations'][0]
                    details = '; '.join(
                        f"row_id={item['row_id']} key={item.get('key')!r} "
                        f"route={item.get('route_key')!r}: {item['reason']}"
                        for item in skipped['conflicts']
                    )
                    raise ValueError(
                        f'menu identity conflict for organization_id={organization_id}; '
                        f'plan aborted with no partial changes: {details}'
                    )
                rows = list(Menu.objects.using(using).filter(organization_id=organization_id))
                _0017.validate_menu_graph(organization_id, rows)
            if dry_run:
                raise _Rollback()
    except _Rollback:
        return {'dry_run': True, 'changed': changed}
    return {'dry_run': False, 'changed': changed}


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


def rollback_menu_repair_journals(using, journal_ids, *, dry_run=False):
    """Roll back journals in reverse order, validating versions and after-images."""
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
            organization_ids = sorted({audit.organization_id for audit in journals})
            _lock_organizations(using, organization_ids)

            # Apply in reverse application order so a chain of journals on the
            # same row can be unwound safely.
            for journal in sorted(journals, key=lambda audit: audit.pk, reverse=True):
                before = journal.before if isinstance(journal.before, dict) else None
                after = journal.after if isinstance(journal.after, dict) else None
                row = (
                    Menu.objects.using(using)
                    .filter(organization_id=journal.organization_id, pk=journal.object_id)
                    .first()
                )
                if before is None:
                    # Journal for a newly created row: delete only if it still
                    # matches the recorded after-image and has no later refs.
                    if row is None:
                        consumed = AccessAudit.objects.using(using).filter(
                            organization_id=journal.organization_id,
                            action='menu.migration_rollback',
                            object_id=journal.object_id,
                            after__consumed_journal_id=journal.pk,
                        ).exists()
                        if consumed:
                            raise ValueError(f'journal {journal.pk} was already consumed')
                        raise ValueError(
                            f'row {journal.object_id} for journal {journal.pk} no longer exists'
                        )
                    current = _validate_rollback_row(row, journal, after, before or {})
                    if AccessAudit.objects.using(using).filter(
                        organization_id=journal.organization_id,
                        object_id=row.pk,
                        pk__gt=journal.pk,
                    ).exclude(action__in=NON_WRITE_AUDIT_ACTIONS).exists():
                        raise ValueError(
                            f'journal {journal.pk} has later audit references; cannot delete row'
                        )
                    if Menu.objects.using(using).filter(
                        organization_id=journal.organization_id, parent_id=row.pk
                    ).exists():
                        raise ValueError(
                            f'journal {journal.pk} row {row.pk} still has children; cannot delete'
                        )
                    row.delete()
                    AccessAudit.objects.using(using).create(
                        organization_id=journal.organization_id,
                        actor=None,
                        action='menu.migration_rollback',
                        object_id=journal.object_id,
                        before=current,
                        after={
                            'consumed_journal_id': journal.pk,
                            'row_id': journal.object_id,
                            'deleted': True,
                        },
                        access_version=0,
                    )
                    rolled_back.append({
                        'journal_id': journal.pk,
                        'organization_id': journal.organization_id,
                        'row_id': journal.object_id,
                        'action': 'deleted_created_row',
                    })
                    continue

                if row is None:
                    raise ValueError(
                        f'Menu row {journal.object_id} for journal {journal.pk} no longer exists'
                    )
                current = _validate_rollback_row(row, journal, after, before)
                delta_fields = [
                    field for field in ROLLBACK_FIELDS
                    if before.get(field) != after.get(field)
                ]
                if delta_fields:
                    for field in delta_fields:
                        if field == 'parent_id':
                            row.parent_id = before.get(field)
                        elif field == 'key':
                            row.key = before.get(field)
                        else:
                            setattr(row, field, before.get(field))
                    if before.get('version') is not None:
                        row.version = before.get('version')
                    save_fields = [
                        'parent' if field == 'parent_id' else field
                        for field in delta_fields
                    ]
                    row.save(update_fields=[*dict.fromkeys(save_fields), 'version'])
                rolled_back.append({
                    'journal_id': journal.pk,
                    'organization_id': journal.organization_id,
                    'row_id': row.pk,
                    'action': 'restored_delta',
                    'fields': delta_fields,
                })
                AccessAudit.objects.using(using).create(
                    organization_id=journal.organization_id,
                    actor=None,
                    action='menu.migration_rollback',
                    object_id=row.pk,
                    before=current,
                    after=_menu_snapshot(row),
                    access_version=0,
                )
            for organization_id in organization_ids:
                rows = list(Menu.objects.using(using).filter(organization_id=organization_id))
                _0017.validate_menu_graph(organization_id, rows)
            if dry_run:
                raise _Rollback()
    except _Rollback:
        return {'dry_run': True, 'rolled_back': rolled_back}
    return {'dry_run': False, 'rolled_back': rolled_back}
