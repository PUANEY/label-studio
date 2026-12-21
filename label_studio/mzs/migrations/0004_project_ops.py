import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('mzs', '0003_job_bus'),
        ('organizations', '0008_organization_token_expires_at'),
        ('projects', '0039_project_title_max_length'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ProjectProfile',
            fields=[
                ('project', models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    primary_key=True,
                    related_name='mzs_profile',
                    serialize=False,
                    to='projects.project',
                )),
                ('started_at', models.DateTimeField(null=True)),
                ('last_activity_at', models.DateTimeField(null=True)),
                ('version', models.PositiveBigIntegerField(default=1)),
                ('maintenance_state', models.CharField(blank=True, default='', max_length=16)),
                ('maintenance_job', models.ForeignKey(
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='+',
                    to='mzs.job',
                )),
            ],
            options={'db_table': 'mzs_project_profile'},
        ),
        migrations.CreateModel(
            name='PrelabelPolicy',
            fields=[
                ('project', models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    primary_key=True,
                    related_name='mzs_prelabel_policy',
                    serialize=False,
                    to='projects.project',
                )),
                ('enabled', models.BooleanField(default=False)),
                ('trigger', models.CharField(default='manual', max_length=16)),
                ('display_threshold', models.FloatField(default=0.35)),
                ('auto_accept', models.BooleanField(default=False)),
                ('accept_threshold', models.FloatField(default=1.0)),
                ('version', models.PositiveBigIntegerField(default=1)),
            ],
            options={'db_table': 'mzs_prelabel_policy'},
        ),
        migrations.CreateModel(
            name='PurgeConfirmation',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('token_hash', models.CharField(max_length=64, unique=True)),
                ('kind', models.CharField(max_length=16)),
                ('project_version', models.PositiveBigIntegerField()),
                ('counts', models.JSONField(default=dict)),
                ('expires_at', models.DateTimeField()),
                ('consumed_at', models.DateTimeField(null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                (
                    'actor',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    'organization',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, to='organizations.organization'
                    ),
                ),
                (
                    'project',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, to='projects.project'
                    ),
                ),
            ],
            options={
                'db_table': 'mzs_purge_confirmation',
                'indexes': [
                    models.Index(
                        fields=['project', 'kind', 'expires_at'], name='mzs_purge_c_project_42af50_idx'
                    )
                ],
            },
        ),
    ]
