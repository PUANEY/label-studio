from importlib import import_module

from django.db import migrations

_0018 = import_module('mzs.migrations.0018_model_menu_permission')


def repair_legacy_0017_damage(apps, schema_editor, *, legacy_applied_at=None, confirmed_mappings=None):
    """Re-run the safe forward repair for databases that already applied 0018.

    This is intentionally idempotent: automatic restores are limited to rows
    with trusted pre-0017 audit evidence, every change is journaled, and
    unresolved rows remain in the manual-confirmation review list.
    """
    _0018.repair_existing_builtin_menus(
        apps,
        schema_editor,
        legacy_applied_at=legacy_applied_at,
        confirmed_mappings=confirmed_mappings,
        journal_action='menu.migration_0019_repair',
    )


class Migration(migrations.Migration):
    dependencies = [('mzs', '0018_model_menu_permission')]
    operations = [
        migrations.RunPython(repair_legacy_0017_damage, migrations.RunPython.noop),
    ]
