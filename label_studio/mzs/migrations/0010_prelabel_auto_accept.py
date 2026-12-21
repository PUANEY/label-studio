"""B4 auto-accept: the prelabel output points at the annotation accepted from its current prediction.

Number 0010 is reserved for this change. The dependency points at the newest migration present when
it was written; ``0011_prelabel_import_event`` is re-pointed at this one so the chain stays linear.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('mzs', '0008_purge_confirmation_scope'), ('tasks', '0001_initial')]

    operations = [
        migrations.AddField(
            model_name='prelabeloutput',
            name='annotation',
            field=models.OneToOneField(
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='mzs_prelabel_output',
                to='tasks.annotation',
            ),
        ),
    ]
