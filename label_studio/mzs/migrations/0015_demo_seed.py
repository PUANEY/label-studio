from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('mzs', '0014_prelabel_annotation_author')]
    operations = [
        migrations.CreateModel(
            name='DemoSeed',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('rows', models.JSONField(default=dict)),
                ('stamps', models.JSONField(default=dict)),
                ('artifact_keys', models.JSONField(default=list)),
                ('counts', models.JSONField(default=dict)),
                ('organization', models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE, related_name='+', to='organizations.organization'
                )),
            ],
            options={'db_table': 'mzs_demo_seed'},
        )
    ]
