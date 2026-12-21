"""B2 purge confirmations freeze the scope digest they were issued for."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('mzs', '0007_delivery')]

    operations = [
        migrations.AddField(
            model_name='purgeconfirmation',
            name='scope_digest',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
    ]
