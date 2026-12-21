import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('mzs', '0007_delivery')]

    operations = [
        migrations.AddField(
            model_name='role',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
    ]
