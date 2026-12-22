from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('mzs', '0019_menu_legacy_repair'),
    ]

    operations = [
        migrations.CreateModel(
            name='DemoGapLedger',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('model_endpoint_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('projects', models.JSONField(default=dict)),
                ('approved_members', models.JSONField(default=dict)),
                ('assigned_members', models.JSONField(default=list)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                (
                    'organization',
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='+',
                        to='organizations.organization',
                    ),
                ),
            ],
            options={
                'db_table': 'mzs_demo_gap_ledger',
            },
        ),
    ]
