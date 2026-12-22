import django.db.models.deletion
from django.db import migrations, models

# Physical tables and PK columns for the rows created by DemoBuilder, including native side effects.
TABLES = {
    'htx_user': 'id',
    'organizations_organizationmember': 'id',
    'project': 'id',
    'projects_projectmember': 'id',
    'projects_projectonboarding': 'id',
    'projects_projectsummary': 'project_id',
    'task': 'id',
    'prediction': 'id',
    'task_completion': 'id',
    'tasks_annotationdraft': 'id',
    'fsm_projectstate': 'id',
    'fsm_taskstate': 'id',
    'fsm_annotationstate': 'id',
    'mzs_memberaccess': 'id',
    'mzs_memberaccess_roles': 'id',
    'mzs_model_endpoint': 'id',
    'mzs_model_check': 'id',
    'mzs_project_model_binding': 'project_id',
    'mzs_project_profile': 'project_id',
    'mzs_prelabel_policy': 'project_id',
    'mzs_prelabel_output': 'id',
    'mzs_delivery': 'id',
    'mzs_delivery_file': 'id',
    'mzs_job': 'id',
    'mzs_job_item': 'id',
    'mzs_job_audit': 'id',
    'mzs_job_outbox': 'id',
    'mzs_idempotency_record': 'id',
}


def install_triggers(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == 'postgresql':
        schema_editor.execute("""
            CREATE FUNCTION mzs_demo_forget_row() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE
                old_key text;
                new_key text;
            BEGIN
                IF TG_OP <> 'INSERT' THEN
                    old_key := replace(to_jsonb(OLD) ->> TG_ARGV[0], '-', '');
                END IF;
                IF TG_OP <> 'DELETE' THEN
                    new_key := replace(to_jsonb(NEW) ->> TG_ARGV[0], '-', '');
                END IF;
                IF TG_OP <> 'UPDATE' OR old_key IS DISTINCT FROM new_key THEN
                    DELETE FROM mzs_demo_seed_row
                    WHERE table_name = TG_TABLE_NAME AND object_id IN (old_key, new_key);
                END IF;
                RETURN NULL;
            END;
            $$
        """)
    for table, column in TABLES.items():
        if vendor == 'postgresql':
            schema_editor.execute(f'''
                CREATE TRIGGER mzs_demo_forget AFTER INSERT OR DELETE OR UPDATE OF "{column}" ON "{table}"
                FOR EACH ROW EXECUTE FUNCTION mzs_demo_forget_row('{column}')
            ''')
        elif vendor == 'sqlite':
            old = f"replace(CAST(OLD.\"{column}\" AS text), '-', '')"
            new = f"replace(CAST(NEW.\"{column}\" AS text), '-', '')"
            for action, event, keys, condition in (
                ('insert', 'INSERT', new, ''),
                ('delete', 'DELETE', old, ''),
                ('update', f'UPDATE OF "{column}"', f'{old}, {new}', f'WHEN {old} <> {new}'),
            ):
                schema_editor.execute(f'''
                    CREATE TRIGGER "mzs_demo_{action}_{table}" AFTER {event} ON "{table}" {condition}
                    BEGIN
                        DELETE FROM mzs_demo_seed_row WHERE table_name = '{table}' AND object_id IN ({keys});
                    END
                ''')


def drop_triggers(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    for table in TABLES:
        if vendor == 'postgresql':
            schema_editor.execute(f'DROP TRIGGER IF EXISTS mzs_demo_forget ON "{table}"')
        elif vendor == 'sqlite':
            for action in ('insert', 'delete', 'update'):
                schema_editor.execute(f'DROP TRIGGER IF EXISTS "mzs_demo_{action}_{table}"')
    if vendor == 'postgresql':
        schema_editor.execute('DROP FUNCTION mzs_demo_forget_row()')


class Migration(migrations.Migration):
    dependencies = [
        ('mzs', '0015_demo_seed'),
        ('fsm', '0004_task_project_latest_idx_async'),
        ('organizations', '0008_organization_token_expires_at'),
        ('projects', '0039_project_title_max_length'),
        ('tasks', '0066_annotation_locked_answers'),
        ('users', '0013_backfill_creation_artifact_last_activity_async'),
    ]
    operations = [
        migrations.CreateModel(
            name='DemoSeedRow',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('table_name', models.CharField(max_length=63)),
                ('object_id', models.CharField(max_length=64)),
                ('relationships', models.JSONField()),
                (
                    'seed',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name='claims', to='mzs.demoseed'
                    ),
                ),
            ],
            options={
                'db_table': 'mzs_demo_seed_row',
                'constraints': [
                    models.UniqueConstraint(fields=('table_name', 'object_id'), name='mzs_demo_seed_row_identity')
                ],
            },
        ),
        migrations.RunPython(install_triggers, drop_triggers),
    ]
