from importlib import import_module

from django.db import migrations


def recover_0016(apps, schema_editor):
    # Django may have recorded 0016 as applied before its asynchronous worker failed.
    migration = import_module('data_manager.migrations.0016_migrate_agreement_selected_annotators_to_unique')
    migration.forward_migration(db_alias=schema_editor.connection.alias)


class Migration(migrations.Migration):
    atomic = False

    dependencies = [('data_manager', '0021_view_locked_by_fk_validate')]

    operations = [migrations.RunPython(recover_0016, migrations.RunPython.noop)]
