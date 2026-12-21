import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('mzs', '0013_prelabel_actor_origin'),
        ('organizations', '0008_organization_token_expires_at'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    # No backfill: legacy email accounts cannot prove ownership or machine origin.
    operations = [
        migrations.CreateModel(
            name='PrelabelAnnotationAuthor',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                (
                    'organization',
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE, related_name='+', to='organizations.organization'
                    ),
                ),
                (
                    'user',
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE, related_name='+', to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={
                'db_table': 'mzs_prelabel_annotation_author',
            },
        ),
    ]
