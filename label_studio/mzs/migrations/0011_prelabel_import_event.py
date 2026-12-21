"""B4 reliable import_sync: durable event outbox and project-scoped service identity.

Number 0011 is reserved for this change; 0009 and 0010 are left to the sibling work landing next to
it. The sibling ``0010_prelabel_auto_accept`` landed first, so the dependency chain is
``0008_purge_confirmation_scope`` → ``0010`` → this migration (linear, one leaf).
"""

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('mzs', '0010_prelabel_auto_accept'),
        ('organizations', '0008_organization_token_expires_at'),
        ('projects', '0039_project_title_max_length'),
    ]

    operations = [
        migrations.CreateModel(
            name='ImportSyncEvent',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('digest', models.CharField(max_length=32)),
                ('task_ids', models.JSONField(default=list)),
                (
                    'state',
                    models.CharField(
                        choices=[('pending', 'Pending'), ('queued', 'Queued'), ('closed', 'Closed')],
                        default='pending',
                        max_length=16,
                    ),
                ),
                ('reason', models.CharField(blank=True, max_length=64)),
                ('attempts', models.PositiveIntegerField(default=0)),
                ('next_attempt_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                (
                    'actor',
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='+',
                        to='organizations.organizationmember',
                    ),
                ),
                (
                    'job',
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='+',
                        to='mzs.job',
                    ),
                ),
                (
                    'project',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='mzs_prelabel_import_events',
                        to='projects.project',
                    ),
                ),
            ],
            options={
                'db_table': 'mzs_prelabel_import_event',
                'indexes': [models.Index(fields=['state', 'next_attempt_at'], name='mzs_prelabel_event_due_idx')],
                'constraints': [
                    models.UniqueConstraint(
                        fields=('project', 'digest'), name='mzs_prelabel_import_event_shard_unique'
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name='PrelabelServiceIdentity',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('enabled', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                (
                    'member',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='mzs_prelabel_service_identities',
                        to='organizations.organizationmember',
                    ),
                ),
                (
                    'project',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='mzs_prelabel_service_identities',
                        to='projects.project',
                    ),
                ),
            ],
            options={
                'db_table': 'mzs_prelabel_service_identity',
                'constraints': [
                    models.UniqueConstraint(
                        fields=('project', 'member'), name='mzs_prelabel_service_identity_unique'
                    )
                ],
            },
        ),
    ]
