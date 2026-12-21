from django.db import migrations, models


def retire_unverifiable_import_jobs(apps, schema_editor):
    # Historical import jobs stored only a member ID. It cannot prove a human or service origin.
    Job = apps.get_model('mzs', 'Job')
    Job.objects.using(schema_editor.connection.alias).filter(kind='prelabel', source='import_sync').update(
        actor_origin='unknown'
    )


class Migration(migrations.Migration):
    dependencies = [('mzs', '0012_role_created_at')]

    operations = [
        migrations.AddField(
            model_name='job', name='actor_origin', field=models.CharField(default='human', max_length=16)
        ),
        migrations.AddField(
            model_name='job', name='service_identity_id', field=models.PositiveBigIntegerField(null=True)
        ),
        migrations.AddField(
            model_name='importsyncevent', name='is_background', field=models.BooleanField(default=False)
        ),
        migrations.RunPython(retire_unverifiable_import_jobs, migrations.RunPython.noop),
    ]
