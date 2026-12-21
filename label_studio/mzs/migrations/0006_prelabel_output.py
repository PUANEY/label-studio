import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('mzs', '0005_model_registry'),
        ('projects', '0001_initial'),
        ('tasks', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='PrelabelOutput',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('model_endpoint_id', models.PositiveBigIntegerField()),
                ('binding_version', models.PositiveBigIntegerField()),
                ('model_version', models.CharField(max_length=150)),
                ('config_digest', models.CharField(max_length=64)),
                ('input_revision', models.CharField(max_length=64)),
                ('mapping_version', models.CharField(max_length=64)),
                ('score', models.FloatField(null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                (
                    'job_item',
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='prelabel_outputs',
                        to='mzs.jobitem',
                    ),
                ),
                (
                    'prediction',
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='mzs_prelabel_output',
                        to='tasks.prediction',
                    ),
                ),
                (
                    'project',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='mzs_prelabel_outputs',
                        to='projects.project',
                    ),
                ),
                (
                    'task',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='mzs_prelabel_outputs',
                        to='tasks.task',
                    ),
                ),
            ],
            options={
                'db_table': 'mzs_prelabel_output',
                'constraints': [
                    models.UniqueConstraint(
                        fields=['project', 'task', 'model_endpoint_id'], name='mzs_prelabel_output_current_unique'
                    )
                ],
            },
        ),
    ]
