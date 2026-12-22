from django.db import migrations

import importlib

m0018 = importlib.import_module('mzs.migrations.0018_model_menu_permission')


ORIGINAL_REVIEW_REASONS = (
    'model permission source unconfirmed; manual confirmation required',
    'model permission has audit history; manual confirmation required',
    'model permission has explicit edit/confirmation/rollback history; manual confirmation required',
)


def repair_legacy_0017_damage(
    apps,
    schema_editor,
    *,
    legacy_applied_at=None,
    confirmed_mappings=None,
    confirmed_model_permission_row_ids=None,
    organization_ids=None,
):
    """Idempotent forward repair for databases that already applied old 0018.

    Uses the same evidence/cutoff/restoration determination as 0018 so a
    repeated run shares the exact same eligibility decision and never replays
    a restoration over a later edit, manual confirmation, or rollback.
    """
    using = schema_editor.connection.alias
    Organization = apps.get_model('organizations', 'Organization')
    Menu = apps.get_model('mzs', 'Menu')
    AccessAudit = apps.get_model('mzs', 'AccessAudit')
    if organization_ids is None:
        organization_ids = list(
            Organization.objects.using(using).values_list('pk', flat=True).order_by('pk')
        )
    else:
        organization_ids = sorted(organization_ids)

    preserve_order_row_ids = set()
    pending_review_row_ids = set()
    restored_row_ids = set()
    for organization_id in organization_ids:
        evaluation = m0018.evaluate_legacy_restore_candidates(
            apps,
            schema_editor,
            organization_id,
            legacy_applied_at=legacy_applied_at,
        )
        preserve_order_row_ids.update(evaluation['trusted_pre_row_ids'])
        restored_row_ids.update(evaluation['targets'].keys())
        restored_row_ids.update(evaluation['prior_auto_row_ids'])
        pending_review_row_ids.update(
            item['row_id'] for item in evaluation['reviews']
        )

    result = m0018.repair_existing_builtin_menus(
        apps,
        schema_editor,
        legacy_applied_at=legacy_applied_at,
        confirmed_model_permission_row_ids=confirmed_model_permission_row_ids,
        organization_ids=organization_ids,
        journal_action='menu.migration_0019_repair',
        preserve_order_row_ids=preserve_order_row_ids,
    )

    # Clean up stale reviews only for rows that are no longer pending under the
    # shared determination.  Repeated runs therefore converge without deleting
    # review records for genuinely unresolved rows.
    stale = AccessAudit.objects.using(using).filter(
        organization_id__in=organization_ids,
        action='menu.migration_review',
        object_id__in=list(restored_row_ids - pending_review_row_ids),
        after__reason__in=ORIGINAL_REVIEW_REASONS,
    )
    stale.delete()
    return result


class Migration(migrations.Migration):
    # Deliberately unchanged: independent leaf structure for 三金's integration
    # merge with the data-completion branch.
    dependencies = [('mzs', '0018_model_menu_permission')]
    operations = [
        migrations.RunPython(repair_legacy_0017_damage, migrations.RunPython.noop),
    ]
