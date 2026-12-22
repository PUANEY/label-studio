from importlib import import_module

from django.db import migrations

_0017 = import_module('mzs.migrations.0017_menu_directories')


def repair_existing_builtin_menus(apps, schema_editor):
    """Forward-fix databases that already applied the original 0017.

    The structure is re-run idempotently with the same non-destructive
    identity rules, and only the old built-in model default permission is
    narrowed from models.manage to models.view.  Custom permissions (NULL or
    any non-default value) and all customer rows are preserved.
    """
    _0017.upgrade_builtin_menus(apps, schema_editor, repair_legacy_model_permission=True)


class Migration(migrations.Migration):
    dependencies = [('mzs', '0017_menu_directories')]
    operations = [
        migrations.RunPython(repair_existing_builtin_menus, migrations.RunPython.noop),
    ]
