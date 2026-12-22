from importlib import import_module

from django.db import migrations
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone

_0017 = import_module('mzs.migrations.0017_menu_directories')

LEGACY_0017_APPLIED = ('mzs', '0017_menu_directories')
AUTO_RESTORE_FIELDS = (
    'title_zh', 'title_en', 'route_key', 'permission', 'order', 'enabled', 'system',
)


def _as_aware(value):
    if value is None:
        return None
    if timezone.is_naive(value):
        return timezone.make_aware(value, timezone.get_current_timezone())
    return value


def _legacy_0017_applied_at(schema_editor):
    recorder = MigrationRecorder(schema_editor.connection)
    return (
        recorder.migration_qs.filter(app=LEGACY_0017_APPLIED[0], name=LEGACY_0017_APPLIED[1])
        .values_list('applied', flat=True)
        .first()
    )


def _looks_like_legacy_0017_damage(row, evidence):
    """Return true when the current row has the exact shape old 0017 wrote."""
    if evidence.get('system') is False and row.system:
        return True
    spec = _0017.BUILTIN_SPECS_BY_KEY.get(evidence.get('key') or row.key)
    if spec is None:
        return False
    defaults = _0017.LEGACY_0017_DEFAULTS[spec['key']]
    if row.type != defaults['type']:
        return False
    if row.title_zh != defaults['title_zh'] or row.title_en != defaults['title_en']:
        return False
    if row.permission != defaults['permission'] or row.order != defaults['order']:
        return False
    if row.enabled is not True or row.system is not True:
        return False
    if spec['menu_type'] == 'directory':
        return row.route_key is None
    return row.route_key in (spec['route_key'], None)


def restore_legacy_0017_damage(
    apps,
    schema_editor,
    *,
    legacy_applied_at=None,
    journal_action='menu.migration_0018_repair',
):
    """Restore only rows proven by pre-0017 audit evidence to have been damaged.

    A pre-0017 ``AccessAudit`` snapshot is treated as trusted evidence.  Rows
    with post-0017 audit history, missing parents, or no pre-0017 evidence are
    left untouched and recorded as manual-confirmation review items instead.
    Every automatic change writes a before/after journal entry for rollback.
    """
    using = schema_editor.connection.alias
    Organization = apps.get_model('organizations', 'Organization')
    Menu = apps.get_model('mzs', 'Menu')
    AccessAudit = apps.get_model('mzs', 'AccessAudit')
    cutoff = legacy_applied_at if legacy_applied_at is not None else _legacy_0017_applied_at(schema_editor)
    cutoff = _as_aware(cutoff)
    restored = []
    reviews = []
    preserve_order_row_ids = set()

    organization_ids = list(
        Organization.objects.using(using).values_list('pk', flat=True).order_by('pk')
    )
    for organization_id in organization_ids:
        rows = list(Menu.objects.using(using).filter(organization_id=organization_id))
        audits = list(
            AccessAudit.objects.using(using)
            .filter(organization_id=organization_id, action__startswith='menu.')
            .exclude(action__startswith='menu.migration_')
            .order_by('created_at', 'pk')
        )
        by_object = {}
        for audit in audits:
            by_object.setdefault(audit.object_id, []).append(audit)

        for row in rows:
            row_audits = by_object.get(row.pk, [])
            if not row_audits:
                continue
            if cutoff is None:
                pre_audits = row_audits
                post_audits = []
            else:
                pre_audits = [a for a in row_audits if _as_aware(a.created_at) < cutoff]
                post_audits = [a for a in row_audits if _as_aware(a.created_at) >= cutoff]

            evidence = pre_audits[-1] if pre_audits else None
            has_post = bool(post_audits)
            if evidence is not None and not has_post:
                preserve_order_row_ids.add(row.pk)
            if evidence is None:
                latest = row_audits[-1]
                latest_after = latest.after if isinstance(latest.after, dict) else None
                if latest_after and _looks_like_legacy_0017_damage(row, latest_after):
                    evidence = latest
                    has_post = False
                    preserve_order_row_ids.add(row.pk)
                else:
                    if latest_after:
                        differs = any(
                            field in latest_after and getattr(row, field) != latest_after[field]
                            for field in _0017.RESTORABLE_FIELDS
                        )
                        if differs:
                            _0017._record_migration_review(
                                AccessAudit,
                                organization_id,
                                row,
                                using,
                                'no pre-0017 audit evidence; manual confirmation required',
                            )
                            reviews.append({'organization_id': organization_id, 'row_id': row.pk})
                    continue

            if has_post:
                _0017._record_migration_review(
                    AccessAudit,
                    organization_id,
                    row,
                    using,
                    'post-0017 audit history; manual confirmation required',
                )
                reviews.append({'organization_id': organization_id, 'row_id': row.pk})
                continue

            after = evidence.after if isinstance(evidence.after, dict) else None
            if not after:
                continue
            diff_fields = [
                field for field in AUTO_RESTORE_FIELDS
                if field in after and getattr(row, field) != after[field]
            ]
            if not diff_fields:
                continue
            if 'parent_id' in diff_fields and after['parent_id'] is not None:
                parent_exists = Menu.objects.using(using).filter(
                    organization_id=organization_id, pk=after['parent_id']
                ).exists()
                if not parent_exists:
                    _0017._record_migration_review(
                        AccessAudit,
                        organization_id,
                        row,
                        using,
                        'audited parent missing; manual confirmation required',
                    )
                    reviews.append({'organization_id': organization_id, 'row_id': row.pk})
                    diff_fields.remove('parent_id')
                    if not diff_fields:
                        continue

            before = _0017.snapshot_menu(row)
            for field in diff_fields:
                setattr(row, field, after[field])
            row.version += 1
            row.save(update_fields=[*diff_fields, 'version'])
            _0017._write_journal(
                AccessAudit,
                organization_id,
                row,
                before,
                _0017.snapshot_menu(row),
                using,
                journal_action,
            )
            restored.append({'organization_id': organization_id, 'row_id': row.pk, 'fields': diff_fields})
    return {
        'restored': restored,
        'reviews': reviews,
        'preserve_order_row_ids': sorted(preserve_order_row_ids),
    }


def repair_existing_builtin_menus(
    apps,
    schema_editor,
    *,
    legacy_applied_at=None,
    confirmed_mappings=None,
    journal_action='menu.migration_0018_repair',
):
    """Forward-fix databases that already applied the original 0017.

    First restores rows with trusted pre-0017 audit evidence, then resolves the
    built-in hierarchy with conflict detection.  Model permission is converted
    from models.manage to models.view only when audit history does not show a
    permission customisation; customised rows are preserved and listed for
    manual confirmation.
    """
    restore_result = restore_legacy_0017_damage(
        apps,
        schema_editor,
        legacy_applied_at=legacy_applied_at,
        journal_action=journal_action,
    )
    preserve_order_row_ids = set(restore_result.get('preserve_order_row_ids', [])) | {
        item['row_id'] for item in restore_result['restored']
    }
    _0017.upgrade_builtin_menus(
        apps,
        schema_editor,
        model_permission_repair='audit',
        confirmed_mappings=confirmed_mappings,
        journal_action=journal_action,
        preserve_order_row_ids=preserve_order_row_ids,
    )


class Migration(migrations.Migration):
    dependencies = [('mzs', '0017_menu_directories')]
    operations = [
        migrations.RunPython(repair_existing_builtin_menus, migrations.RunPython.noop),
    ]
