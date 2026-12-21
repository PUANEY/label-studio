from django.db import migrations, models
from django.db.migrations.recorder import MigrationRecorder


def upload_time_boundary(connection):
    # 0003 stamped all existing rows with a single default before it was recorded.
    return MigrationRecorder(connection).migration_qs.get(app='data_import', name='0003_fileupload_created_at').applied


def clear_legacy_times(apps, schema_editor):
    uploads = apps.get_model('data_import', 'FileUpload').objects.using(schema_editor.connection.alias)
    boundary = upload_time_boundary(schema_editor.connection)
    uploads.filter(created_at__lte=boundary).update(created_at=None)


def restore_legacy_times(apps, schema_editor):
    uploads = apps.get_model('data_import', 'FileUpload').objects.using(schema_editor.connection.alias)
    uploads.filter(created_at=None).update(created_at=upload_time_boundary(schema_editor.connection))


class Migration(migrations.Migration):
    dependencies = [('data_import', '0003_fileupload_created_at')]

    operations = [
        migrations.AlterField(
            model_name='fileupload',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, null=True),
        ),
        migrations.RunPython(clear_legacy_times, restore_legacy_times),
    ]
