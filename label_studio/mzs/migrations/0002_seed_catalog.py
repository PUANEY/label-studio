from django.db import migrations


def seed_existing_organizations(apps, schema_editor):
    from mzs.access.services import seed_defaults

    using = schema_editor.connection.alias
    organizations = apps.get_model('organizations', 'Organization').objects.using(using).values_list('pk', flat=True)
    for organization_id in organizations.iterator():
        seed_defaults(apps, organization_id, using)


class Migration(migrations.Migration):
    dependencies = [('mzs', '0001_initial')]
    operations = [migrations.RunPython(seed_existing_organizations, migrations.RunPython.noop)]
