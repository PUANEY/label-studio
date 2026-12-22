import json

import django.db.models.deletion
from django.db import migrations, models


REQUIRED_COLUMNS = {
    'id',
    'organization_id',
    'role_id',
    'model_endpoint_id',
    'projects',
    'approved_members',
    'assigned_members',
    'created_at',
    'updated_at',
}


def _decode_json(value, expected_type, *, column, row_id):
    value = value
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception as exc:
            raise ValueError(
                f'Existing mzs_demo_gap_ledger column {column} row {row_id} is not valid JSON.'
            ) from exc
    if not isinstance(value, expected_type):
        raise ValueError(
            f'Existing mzs_demo_gap_ledger column {column} row {row_id} has invalid type '
            f'{type(value).__name__}; expected {expected_type.__name__}.'
        )
    return value


def _positive_int(value, *, column, row_id, allow_null=False):
    if value is None and allow_null:
        return
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(
            f'Existing mzs_demo_gap_ledger column {column} row {row_id} has invalid value {value!r}.'
        )


def ensure_demo_gap_ledger_table(apps, schema_editor, *, model=None):
    """Create the ledger, or validate an existing table from the old 0020 history.

    R3 integration databases may have applied ``0020_demo_gap_ledger`` without
    ``0018_demo_gap_ledger``.  Django would otherwise try to create the same
    table again.  Never drop or blindly fake that history: validate the actual
    table and rows, then let Django record 0018 as applied.
    """
    db = schema_editor.connection
    with db.cursor() as cursor:
        tables = db.introspection.table_names(cursor)
    table = 'mzs_demo_gap_ledger'
    if table not in tables:
        if model is None:
            model = apps.get_model('mzs', 'DemoGapLedger')
        schema_editor.create_model(model)
        return

    with db.cursor() as cursor:
        description = db.introspection.get_table_description(cursor, table)
    columns = {column.name for column in description}
    missing = sorted(REQUIRED_COLUMNS - columns)
    if missing:
        raise ValueError(
            f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
            f'missing columns {missing}. Refusing to drop or recreate it.'
        )
    with db.cursor() as cursor:
        constraints = db.introspection.get_constraints(cursor, table)
    has_unique_org = any(
        constraint.get('unique')
        and constraint.get('columns')
        and list(constraint.get('columns')) == ['organization_id']
        for constraint in constraints.values()
    )
    if not has_unique_org:
        raise ValueError(
            f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
            'organization_id unique constraint is missing. Refusing to alter it blindly.'
        )

    Organization = apps.get_model('organizations', 'Organization')
    with db.cursor() as cursor:
        cursor.execute(
            'SELECT id, organization_id, role_id, model_endpoint_id, projects, '
            'approved_members, assigned_members FROM mzs_demo_gap_ledger'
        )
        rows = cursor.fetchall()
    for row in rows:
        (row_id, organization_id, role_id, model_endpoint_id, projects,
         approved_members, assigned_members) = row
        _positive_int(row_id, column='id', row_id=row_id)
        _positive_int(organization_id, column='organization_id', row_id=row_id)
        _positive_int(role_id, column='role_id', row_id=row_id, allow_null=True)
        _positive_int(model_endpoint_id, column='model_endpoint_id', row_id=row_id, allow_null=True)
        projects = _decode_json(projects, dict, column='projects', row_id=row_id)
        approved_members = _decode_json(
            approved_members, dict, column='approved_members', row_id=row_id
        )
        assigned_members = _decode_json(
            assigned_members, list, column='assigned_members', row_id=row_id
        )
        for key, value in projects.items():
            valid_legacy = isinstance(value, (dict, list))
            valid_pk = (
                not isinstance(value, bool)
                and isinstance(value, int)
                and value > 0
            )
            if not isinstance(key, str) or not (valid_pk or valid_legacy):
                raise ValueError(
                    f'Existing mzs_demo_gap_ledger row {row_id} has malformed projects ownership.'
                )
        for key, value in approved_members.items():
            if not isinstance(key, str) or isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(
                    f'Existing mzs_demo_gap_ledger row {row_id} has malformed approved_members ownership.'
                )
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
            for value in assigned_members
        ) or len(set(assigned_members)) != len(assigned_members):
            raise ValueError(
                f'Existing mzs_demo_gap_ledger row {row_id} has malformed assigned_members ownership.'
            )
        if not Organization.objects.using(db.alias).filter(pk=organization_id).exists():
            raise ValueError(
                f'Existing mzs_demo_gap_ledger row {row_id} references missing organization '
                f'{organization_id}.'
            )



class EnsureDemoGapLedgerTable(migrations.CreateModel):
    """CreateModel that validates an existing 0020-created ledger table in place."""

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        db = schema_editor.connection
        with db.cursor() as cursor:
            tables = db.introspection.table_names(cursor)
        if 'mzs_demo_gap_ledger' in tables:
            ensure_demo_gap_ledger_table(
                to_state.apps,
                schema_editor,
                model=to_state.apps.get_model('mzs', 'DemoGapLedger'),
            )
            return
        super().database_forwards(app_label, schema_editor, from_state, to_state)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        # Never drop the ownership ledger on reverse; historical rows are evidence
        # and may predate this migration's application record.
        return


class Migration(migrations.Migration):
    dependencies = [
        ('mzs', '0017_menu_directories'),
    ]

    _ledger_fields = [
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
    ]
    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name='DemoGapLedger',
                    fields=_ledger_fields,
                    options={'db_table': 'mzs_demo_gap_ledger'},
                ),
            ],
            database_operations=[
                EnsureDemoGapLedgerTable(
                    name='DemoGapLedger',
                    fields=_ledger_fields,
                    options={'db_table': 'mzs_demo_gap_ledger'},
                ),
            ],
        ),
    ]
