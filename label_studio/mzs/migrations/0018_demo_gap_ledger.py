import json
import re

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


def _partial_unique_org_index(db, table):
    """Return True when a partial unique index covers organization_id."""
    if db.vendor == 'postgresql':
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM pg_index i
                JOIN pg_class t ON t.oid = i.indrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord)
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
                WHERE t.relname = %s
                  AND n.nspname = current_schema()
                  AND i.indisunique
                  AND i.indpred IS NOT NULL
                  AND a.attname = 'organization_id'
                """,
                [table],
            )
            return cursor.fetchone() is not None
    if db.vendor == 'sqlite':
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT name, sql FROM sqlite_master "
                "WHERE type = 'index' AND tbl_name = %s AND sql IS NOT NULL",
                [table],
            )
            for _name, sql in cursor.fetchall():
                lowered = (sql or '').lower()
                if 'unique' in lowered and 'where' in lowered and 'organization_id' in lowered:
                    return True
    return False


def _postgres_id_auto_generated(db, table):
    """Require an effective PG identity/default on id, not just an owned sequence."""
    with db.cursor() as cursor:
        cursor.execute(
            """
            SELECT a.attidentity, pg_get_expr(d.adbin, d.adrelid)
            FROM pg_attribute a
            LEFT JOIN pg_attrdef d
              ON d.adrelid = a.attrelid AND d.adnum = a.attnum
            WHERE a.attrelid = %s::regclass AND a.attname = 'id'
            """,
            [table],
        )
        row = cursor.fetchone()
    if not row:
        return False
    attidentity, default_expr = row
    if str(attidentity or '').strip().lower() in {'a', 'd'}:
        return True
    return bool(default_expr) and str(default_expr).strip().lower().startswith('nextval(')


def _sqlite_id_autogenerates_rowid(db, table, id_column):
    """SQLite only aliases the rowid for an INTEGER PRIMARY KEY (not INT)."""
    id_type = str(getattr(id_column, 'type_code', '') or '').strip().upper()
    if id_type != 'INTEGER':
        return False
    quote = db.ops.quote_name(table)
    with db.cursor() as cursor:
        cursor.execute(f'PRAGMA table_info({quote})')
        info = {row[1]: row for row in cursor.fetchall()}
        id_info = info.get('id')
        if not id_info or int(id_info[5] or 0) != 1:
            return False
        cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = %s",
            [table],
        )
        create_sql = cursor.fetchone()
    create_sql = str((create_sql or [None])[0] or '')
    if re.search(r'\bwithout\s+rowid\b', create_sql, re.IGNORECASE):
        return False
    if re.search(r'\bprimary\s+key\s+desc\b', create_sql, re.IGNORECASE):
        return False
    return True


def ensure_demo_gap_ledger_table(apps, schema_editor, *, model=None, table='mzs_demo_gap_ledger'):
    """Create the ledger, or validate an existing table from the old 0020 history.

    R3 integration databases may have applied ``0020_demo_gap_ledger`` without
    ``0018_demo_gap_ledger``.  Django would otherwise try to create the same
    table again.  Never drop or blindly fake that history: validate the actual
    table and rows, then let Django record 0018 as applied.
    """
    db = schema_editor.connection
    with db.cursor() as cursor:
        tables = db.introspection.table_names(cursor)
    if table not in tables:
        if model is None:
            model = apps.get_model('mzs', 'DemoGapLedger')
        schema_editor.create_model(model)
        return

    Organization = apps.get_model('organizations', 'Organization')
    with db.cursor() as cursor:
        description = db.introspection.get_table_description(cursor, table)
        constraints = db.introspection.get_constraints(cursor, table)
    columns = {column.name: column for column in description}
    missing = sorted(REQUIRED_COLUMNS - set(columns))
    if missing:
        raise ValueError(
            f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
            f'missing columns {missing}. Refusing to drop or recreate it.'
        )
    primary_keys = [
        constraint for constraint in constraints.values()
        if constraint.get('primary_key')
    ]
    if (
        len(primary_keys) != 1
        or list(primary_keys[0].get('columns') or []) != ['id']
    ):
        raise ValueError(
            f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
            'an exact single-column primary key on id is missing. '
            'Refusing to alter it blindly.'
        )
    id_column = columns['id']
    organization_column = columns['organization_id']
    if id_column.null_ok:
        raise ValueError(
            f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
            'id primary key is nullable. Refusing to alter it blindly.'
        )
    if organization_column.null_ok:
        raise ValueError(
            f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
            'organization_id is nullable. Refusing to alter it blindly.'
        )
    if _partial_unique_org_index(db, table):
        raise ValueError(
            f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
            'organization_id has a partial unique index instead of a full unique '
            'constraint. Refusing to alter it blindly.'
        )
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
    organization_table = Organization._meta.db_table
    organization_pk_column = Organization._meta.pk.column
    has_org_fk = any(
        list(constraint.get('columns') or []) == ['organization_id']
        and constraint.get('foreign_key') == (organization_table, organization_pk_column)
        for constraint in constraints.values()
    )
    if not has_org_fk:
        raise ValueError(
            f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
            f'foreign key on organization_id to {organization_table}.{organization_pk_column} '
            'is missing. Refusing to alter it blindly.'
        )
    if db.vendor == 'postgresql':
        if not _postgres_id_auto_generated(db, table):
            raise ValueError(
                f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
                'id primary key has no effective auto-generated identity/default '
                '(an associated sequence alone is not enough). '
                'Refusing to alter it blindly.'
            )
    elif db.vendor == 'sqlite':
        if not _sqlite_id_autogenerates_rowid(db, table, id_column):
            id_type = str(getattr(id_column, 'type_code', '') or '').strip().upper()
            raise ValueError(
                f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
                f'id primary key type {id_type!r} is not an INTEGER rowid alias that '
                'can auto-generate integer keys. Refusing to alter it blindly.'
            )
    with db.cursor() as cursor:
        cursor.execute(
            f'SELECT id, organization_id, role_id, model_endpoint_id, projects, '
            f'approved_members, assigned_members FROM {db.ops.quote_name(table)}'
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
