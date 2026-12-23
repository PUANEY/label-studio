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


def _strip_sql_comments(sql):
    sql = re.sub(r'/\*.*?\*/', ' ', sql, flags=re.DOTALL)
    sql = re.sub(r'--[^\n]*', ' ', sql)
    return sql


def _postgres_relation_oid(db, table):
    """Resolve the actual relation OID through search_path, not current_schema()."""
    with db.cursor() as cursor:
        cursor.execute('SELECT to_regclass(%s)::oid', [table])
        row = cursor.fetchone()
    if not row or row[0] is None:
        return None
    return int(row[0])


def _postgres_org_unique_index_status(db, table):
    """Return (has_full_single_key_unique, has_partial_single_key_unique)."""
    oid = _postgres_relation_oid(db, table)
    if oid is None:
        return False, False
    with db.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                bool_or(i.indpred IS NOT NULL) AS is_partial,
                max(i.indnkeyatts) AS indnkeyatts,
                max(i.indnatts) AS indnatts,
                COALESCE(
                    array_agg(a.attname ORDER BY k.ord) FILTER (WHERE a.attname IS NOT NULL),
                    ARRAY[]::text[]
                ) AS columns
            FROM pg_index i
            CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord)
            LEFT JOIN pg_attribute a
              ON a.attrelid = i.indrelid AND a.attnum = k.attnum
            WHERE i.indrelid = %s
              AND i.indisunique
              AND i.indisvalid
            GROUP BY i.indexrelid
            """,
            [oid],
        )
        rows = cursor.fetchall()
    has_full = False
    has_partial = False
    for is_partial, indnkeyatts, indnatts, columns in rows:
        cols = list(columns or [])
        if int(indnkeyatts or 0) != 1 or int(indnatts or 0) != 1:
            continue
        if cols != ['organization_id']:
            continue
        if is_partial:
            has_partial = True
        else:
            has_full = True
    return has_full, has_partial


def _sqlite_org_unique_index_status(db, table):
    """Use PRAGMA index_list origin/partial and index columns for SQLite."""
    quote = db.ops.quote_name(table)
    has_full = False
    has_partial = False
    with db.cursor() as cursor:
        cursor.execute(f'PRAGMA index_list({quote})')
        for row in cursor.fetchall():
            # seq, name, unique, origin, partial
            if len(row) < 5:
                continue
            index_name, unique, _origin, partial = row[1], row[2], row[3], row[4]
            if not unique:
                continue
            index_quote = db.ops.quote_name(index_name)
            cursor.execute(f'PRAGMA index_info({index_quote})')
            columns = [info[2] for info in cursor.fetchall()]
            if columns != ['organization_id']:
                continue
            if partial:
                has_partial = True
            else:
                has_full = True
    return has_full, has_partial


def _postgres_id_auto_generated(db, table):
    """Require an effective PG identity/default on id, not just an owned sequence."""
    oid = _postgres_relation_oid(db, table)
    if oid is None:
        return False
    with db.cursor() as cursor:
        cursor.execute(
            """
            SELECT a.attidentity, pg_get_expr(d.adbin, d.adrelid)
            FROM pg_attribute a
            LEFT JOIN pg_attrdef d
              ON d.adrelid = a.attrelid AND d.adnum = a.attnum
            WHERE a.attrelid = %s AND a.attname = 'id'
            """,
            [oid],
        )
        row = cursor.fetchone()
    if not row:
        return False
    attidentity, default_expr = row
    if str(attidentity or '').strip().lower() in {'a', 'd'}:
        return True
    return bool(default_expr) and str(default_expr).strip().lower().startswith('nextval(')


def _sqlite_id_autogenerates_rowid(db, table, id_column):
    """Require a true SQLite INTEGER PRIMARY KEY rowid alias.

    A real PRIMARY KEY index (origin 'pk' in PRAGMA index_list) means SQLite
    did not alias the rowid (for example INT PRIMARY KEY or
    INTEGER PRIMARY KEY DESC).  Also reject WITHOUT ROWID and DESC column
    constraints even when a comment appears between PRIMARY KEY and DESC.
    """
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
        if str(id_info[2] or '').strip().upper() != 'INTEGER':
            return False
        cursor.execute('PRAGMA index_list({})'.format(quote))
        for row in cursor.fetchall():
            if len(row) < 5:
                continue
            index_name, unique, origin, partial = row[1], row[2], row[3], row[4]
            if origin != 'pk':
                continue
            index_quote = db.ops.quote_name(index_name)
            cursor.execute(f'PRAGMA index_info({index_quote})')
            columns = [info_row[2] for info_row in cursor.fetchall()]
            if columns == ['id']:
                # A separate PK index is not a rowid alias.
                return False
        cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = %s",
            [table],
        )
        create_sql = cursor.fetchone()
    create_sql = _strip_sql_comments(str((create_sql or [None])[0] or ''))
    if re.search(r'\bwithout\s+rowid\b', create_sql, re.IGNORECASE):
        return False
    if re.search(r'\bprimary\s+key\s+desc\b', create_sql, re.IGNORECASE):
        return False
    if re.search(r'\bdesc\b', create_sql, re.IGNORECASE):
        # Only reject DESC in the id column definition; other columns may
        # legally use DESC in indexes/orders.
        body = create_sql[create_sql.find('(') + 1 : create_sql.rfind(')')]
        parts = []
        depth = 0
        current = []
        for ch in body:
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
            if ch == ',' and depth == 0:
                parts.append(''.join(current))
                current = []
            else:
                current.append(ch)
        parts.append(''.join(current))
        for part in parts:
            if re.match(r'\s*["`\[]?id["`\]]?\s+', part, re.IGNORECASE):
                if re.search(r'\bdesc\b', part, re.IGNORECASE):
                    return False
                break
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
    if db.vendor == 'postgresql':
        has_full_unique_org, has_partial_unique_org = _postgres_org_unique_index_status(db, table)
    elif db.vendor == 'sqlite':
        has_full_unique_org, has_partial_unique_org = _sqlite_org_unique_index_status(db, table)
    else:
        has_full_unique_org = any(
            constraint.get('unique')
            and constraint.get('columns')
            and list(constraint.get('columns')) == ['organization_id']
            for constraint in constraints.values()
        )
        has_partial_unique_org = False
    if not has_full_unique_org:
        if has_partial_unique_org:
            raise ValueError(
                f'Existing {table} table is incompatible with 0018_demo_gap_ledger; '
                'organization_id has a partial unique index instead of a full unique '
                'constraint. Refusing to alter it blindly.'
            )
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
