import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('data_import', '0002_alter_fileupload_file')]

    operations = [
        migrations.AddField(
            model_name='fileupload',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
    ]
