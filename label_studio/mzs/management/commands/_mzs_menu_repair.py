"""Shared helpers for the menu legacy repair command and its tests."""
from importlib import import_module
from types import SimpleNamespace

from django.apps import apps as global_apps
from django.db import connections, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone

from mzs.access.models import AccessAudit, Menu

_0017 = import_module('mzs.migrations.0017_menu_directories')
_0018 = import_module('mzs.migrations.0018_model_menu_permission')

JOURNAL_ACTIONS = (
    'menu.migration_0018_repair',
    'menu.migration_0019_repair',
    'menu.migration_manual_repair',
)
ALLOWED_PLAN_FIELDS = set(_0017.RESTORABLE_FIELDS) | {'key'}


def _as_aware(value):
    if value is None:
        return None
    if timezone.is_naive(value):
        return timezone.make_aware(value, timezone.get_current_timezone())
    return value


def _legacy_0017_applied_at(connection):
    recorder = MigrationRecorder(connection)
    return (
        recorder.migration_qs.filter(app='mzs', name='0017_menu_directories')
        .values_list('applied', flat=True)
        .first()
    )


def audit_legacy_menu_state(using='default', organization_id=None):
    connection = connections[using]
    cutoff = _as_aware(_legacy_0017_applied_at(connection))
    if organization_id is not None:
        orgs = [organization_id]
    else:
        orgs = list(
            Menu.objects.using(using).values_list('organization_id', flat=True).distinct().order_by('organization_id')
        )
    result = {
        'database': connection.settings_dict.get('NAME'),
        'legacy_0017_applied_at': cutoff,
        'organizations': [],
    }
    for org_id in orgs:
        rows = list(Menu.objects.using(using).filter(organization_id=org_id).order_by('pk'))
        audits = list(
            AccessAudit.objects.using(using)
            .filter(organization_id=org_id, action__startswith='menu.')
            .exclude(action__startswith='menu.migration_')
            .order_by('created_at', 'pk')
        )
        by_object = {}
        for audit in audits:
            by_object.setdefault(audit.object_id, []).append(audit)
        damaged = []
        unverified = []
        for row in rows:
            row_audits = by_object.get(row.pk, [])
            if cutoff is None:
                pre_audits, post_audits = row_audits, []
            else:
                pre_audits = [a for a in row_audits if _as_aware(a.created_at) < cutoff]
                post_audits = [a for a in row_audits if _as_aware(a.created_at) >= cutoff]
            evidence = pre_audits[-1] if pre_audits else None
            if evidence is None:
                if row.system and row.key in _0017.BUILTIN_SPECS_BY_KEY:
                    unverified.append({
                        'row_id': row.pk,
                        'key': row.key,
                        'reason': 'no pre-0017 audit evidence; manual confirmation required',
                    })
                continue
            after = evidence.after if isinstance(evidence.after, dict) else None
            if not after:
                continue
            diff_fields = [
                field for field in _0017.RESTORABLE_FIELDS
                if field in after and getattr(row, field) != after[field]
            ]
            if not diff_fields:
                continue
            damaged.append({
                'row_id': row.pk,
                'key': row.key,
                'diff_fields': diff_fields,
                'evidence_audit_id': evidence.pk,
                'evidence_at': evidence.created_at,
                'blocked_by_post_0017_audit': bool(post_audits),
                'pre_0017_after': after,
                'current': _0017.snapshot_menu(row),
            })
        identity_conflict = None
        try:
            _0017._resolve_builtin_identities(org_id, rows, {})
        except RuntimeError as exc:
            identity_conflict = str(exc)
        review_items = list(
            AccessAudit.objects.using(using)
            .filter(organization_id=org_id, action='menu.migration_review')
            .order_by('pk')
            .values('id', 'object_id', 'before', 'after', 'created_at')
        )
        journals = list(
            AccessAudit.objects.using(using)
            .filter(organization_id=org_id, action__in=JOURNAL_ACTIONS)
            .order_by('pk')
            .values('id', 'action', 'object_id', 'before', 'after', 'created_at')
        )
        model_permission_review = []
        for row in rows:
            if (
                row.system
                and row.type == 'page'
                and (row.key == 'models' or row.route_key == 'models')
                and row.permission == _0017.LEGACY_MODEL_PERMISSION
            ):
                model_permission_review.append({
                    'row_id': row.pk,
                    'key': row.key,
                    'permission': row.permission,
                    'reason': (
                        'audit history shows permission customisation; preserved'
                        if _0017._audit_permission_changed(AccessAudit, org_id, row.pk, using)
                        else 'source unconfirmed; preserved for manual confirmation'
                    ),
                })
        result['organizations'].append({
            'organization_id': org_id,
            'identity_conflict': identity_conflict,
            'damaged_rows': damaged,
            'unverified_builtin_rows': unverified,
            'model_permission_review': model_permission_review,
            'review_items': review_items,
            'journals': journals,
        })
    return result


def _validate_parent(using, organization_id, parent_id, row_pk, known_parent_ids):
    if parent_id is None:
        return
    if parent_id == row_pk:
        raise ValueError(f'menu row {row_pk} cannot be its own parent')
    if parent_id not in known_parent_ids:
        raise ValueError(f'parent_id {parent_id} does not belong to organization {organization_id}')


def run_menu_repair_plan(using='default', plan=None, *, dry_run=False):
    plan = plan or {}
    repairs = plan.get('repairs') or []
    mappings = plan.get('builtin_mappings') or []
    if not isinstance(repairs, list) or not isinstance(mappings, list):
        raise ValueError('repairs and builtin_mappings must be lists')

    class _Rollback(Exception):
        pass

    result = {'dry_run': dry_run, 'repaired_rows': [], 'mappings': [], 'builtin_updates': []}
    connection = connections[using]
    try:
        with transaction.atomic(using=using):
            confirmed_by_org = {}
            for entry in mappings:
                org_id = int(entry['organization_id'])
                builtin_key = entry['builtin_key']
                row_id = int(entry['row_id'])
                confirmed_by_org.setdefault(org_id, {})[builtin_key] = row_id
                row = Menu.objects.using(using).select_for_update().get(pk=row_id, organization_id=org_id)
                result['mappings'].append({
                    'organization_id': org_id,
                    'builtin_key': builtin_key,
                    'row_id': row.pk,
                    'key': row.key,
                })

            affected_orgs = set(confirmed_by_org)
            for entry in repairs:
                org_id = int(entry['organization_id'])
                row_id = int(entry['row_id'])
                fields = entry.get('fields') or {}
                unknown = set(fields) - ALLOWED_PLAN_FIELDS
                if unknown:
                    raise ValueError(f'unsupported repair fields: {sorted(unknown)}')
                row = Menu.objects.using(using).select_for_update().get(pk=row_id, organization_id=org_id)
                before = _0017.snapshot_menu(row)
                parent_ids = set(
                    Menu.objects.using(using).filter(organization_id=org_id).values_list('pk', flat=True)
                )
                if 'parent_id' in fields:
                    _validate_parent(using, org_id, fields['parent_id'], row.pk, parent_ids)
                if 'key' in fields and fields['key'] != row.key:
                    clash = (
                        Menu.objects.using(using)
                        .filter(organization_id=org_id, key=fields['key'])
                        .exclude(pk=row.pk)
                        .exists()
                    )
                    if clash:
                        raise ValueError(f"menu key {fields['key']!r} is already in use in organization {org_id}")
                for field, value in fields.items():
                    setattr(row, field, value)
                row.version += 1
                row.save(update_fields=[*fields, 'version'])
                _0017._write_journal(
                    AccessAudit,
                    org_id,
                    row,
                    before,
                    _0017.snapshot_menu(row),
                    using,
                    'menu.migration_manual_repair',
                )
                affected_orgs.add(org_id)
                result['repaired_rows'].append({
                    'organization_id': org_id,
                    'row_id': row.pk,
                    'fields': sorted(fields),
                    'before': before,
                    'after': _0017.snapshot_menu(row),
                })

            schema_editor = SimpleNamespace(connection=connection)
            preserve_order_row_ids = {
                int(entry['row_id'])
                for entry in repairs
                if 'order' in (entry.get('fields') or {})
            }
            cutoff = _as_aware(_legacy_0017_applied_at(connection))
            if cutoff is not None:
                preserve_order_row_ids |= set(
                    AccessAudit.objects.using(using)
                    .filter(
                        organization_id__in=sorted(affected_orgs),
                        action__startswith='menu.',
                        created_at__lt=cutoff,
                    )
                    .exclude(action__startswith='menu.migration_')
                    .values_list('object_id', flat=True)
                )
            for org_id in sorted(affected_orgs):
                before_rows = {
                    row.pk: _0017.snapshot_menu(row)
                    for row in Menu.objects.using(using).filter(organization_id=org_id)
                }
                upgrade_result = _0017.upgrade_builtin_menus(
                    global_apps,
                    schema_editor,
                    model_permission_repair='audit',
                    confirmed_mappings={org_id: confirmed_by_org.get(org_id, {})},
                    journal_action='menu.migration_manual_repair',
                    preserve_order_row_ids=preserve_order_row_ids,
                    organization_ids=[org_id],
                )
                if upgrade_result.get('skipped_organizations'):
                    result.setdefault('skipped_organizations', []).extend(
                        upgrade_result['skipped_organizations']
                    )
                after_rows = {
                    row.pk: _0017.snapshot_menu(row)
                    for row in Menu.objects.using(using).filter(organization_id=org_id)
                }
                for row_id, after in after_rows.items():
                    if before_rows.get(row_id) != after:
                        result['builtin_updates'].append({
                            'organization_id': org_id,
                            'row_id': row_id,
                            'before': before_rows.get(row_id),
                            'after': after,
                        })
            if dry_run:
                raise _Rollback()
    except _Rollback:
        pass
    return result


def rollback_menu_repair_journals(using='default', journal_ids=None, *, dry_run=False):
    journal_ids = [int(value) for value in (journal_ids or [])]
    if not journal_ids:
        raise ValueError('journal_ids must not be empty')

    class _Rollback(Exception):
        pass

    result = {'dry_run': dry_run, 'rolled_back': []}
    connection = connections[using]
    try:
        with transaction.atomic(using=using):
            audits = list(
                AccessAudit.objects.using(using)
                .filter(id__in=journal_ids, action__in=JOURNAL_ACTIONS)
                .order_by('id')
            )
            found = {audit.pk for audit in audits}
            missing = set(journal_ids) - found
            if missing:
                raise ValueError(f'not a menu repair journal id: {sorted(missing)}')
            for audit in reversed(audits):
                row = (
                    Menu.objects.using(using)
                    .select_for_update()
                    .get(pk=audit.object_id, organization_id=audit.organization_id)
                )
                before = audit.before if isinstance(audit.before, dict) else None
                if not before:
                    raise ValueError(f'journal {audit.pk} has no before snapshot')
                current = _0017.snapshot_menu(row)
                fields = [
                    field for field in (*_0017.RESTORABLE_FIELDS, 'key')
                    if field in before and getattr(row, field) != before[field]
                ]
                if 'parent_id' in fields and before['parent_id'] is not None:
                    parent_exists = Menu.objects.using(using).filter(
                        organization_id=audit.organization_id, pk=before['parent_id']
                    ).exists()
                    if not parent_exists:
                        raise ValueError(f'journal {audit.pk} parent {before["parent_id"]} no longer exists')
                if 'key' in fields:
                    clash = (
                        Menu.objects.using(using)
                        .filter(organization_id=audit.organization_id, key=before['key'])
                        .exclude(pk=row.pk)
                        .exists()
                    )
                    if clash:
                        raise ValueError(f'journal {audit.pk} key {before["key"]!r} is now in use')
                for field in fields:
                    setattr(row, field, before[field])
                row.version += 1
                row.save(update_fields=[*fields, 'version'])
                _0017._write_journal(
                    AccessAudit,
                    audit.organization_id,
                    row,
                    current,
                    _0017.snapshot_menu(row),
                    using,
                    'menu.migration_rollback',
                )
                result['rolled_back'].append({
                    'journal_id': audit.pk,
                    'organization_id': audit.organization_id,
                    'row_id': row.pk,
                    'fields': fields,
                })
            if dry_run:
                raise _Rollback()
    except _Rollback:
        pass
    return result
