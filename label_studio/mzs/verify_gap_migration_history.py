"""Verify 0018_demo_gap_ledger history against an empty DB, old 0017, and old 0018.

This uses an isolated SQLite file and a temporary mzs migration package containing
the real 0018 migration plus a no-op stand-in for the menu branch's 0019 and an
empty 0020 merge migration.  It never touches the configured application DB.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WORKTREE = Path(__file__).resolve().parents[2]
MIGRATIONS = WORKTREE / 'label_studio' / 'mzs' / 'migrations'

CHILD = r'''
import json
import os
import shutil
import sys
from pathlib import Path


def require(condition, detail=''):
    if not condition:
        raise AssertionError(detail or 'migration history check failed')


require(sys.flags.optimize == 0, 'migration history child must run without -O/optimize')


worktree = Path(sys.argv[1])
tmp = Path(sys.argv[2])
scenario = sys.argv[3]
package = tmp / 'gap_migrations'
package.mkdir()
(package / '__init__.py').write_text('')
shutil.copy2(
    worktree / 'label_studio/mzs/migrations/0018_demo_gap_ledger.py',
    package / '0018_demo_gap_ledger.py',
)
(package / '0017_menu_directories.py').write_text(
    "from django.db import migrations\n\n"
    "class Migration(migrations.Migration):\n"
    "    dependencies = [('organizations', '0008_organization_token_expires_at')]\n"
    "    operations = []\n"
)
(package / '0019_stub_menu.py').write_text(
    "from django.db import migrations\n\n"
    "class Migration(migrations.Migration):\n"
    "    dependencies = [('mzs', '0017_menu_directories')]\n"
    "    operations = []\n"
)
(package / '0020_merge_gap_ledger.py').write_text(
    "from django.db import migrations\n\n"
    "class Migration(migrations.Migration):\n"
    "    dependencies = [('mzs', '0019_stub_menu'), ('mzs', '0018_demo_gap_ledger')]\n"
    "    operations = []\n"
)

# Isolate every supported settings alias from the parent process.  In
# particular get_env() prefers LABEL_STUDIO_DATABASE_NAME / HEARTEX_DATABASE_NAME
# over DATABASE_NAME, and BASE_DATA_DIR has the same prefix aliases.
for env_name in list(os.environ):
    if env_name.startswith('LABEL_STUDIO_') or env_name.startswith('HEARTEX_'):
        os.environ.pop(env_name, None)
for env_name in ('DATABASE_NAME', 'BASE_DATA_DIR', 'DJANGO_DB'):
    os.environ.pop(env_name, None)
data_dir = tmp / 'data'
data_dir.mkdir()
os.environ['DJANGO_DB'] = 'sqlite'
os.environ['DATABASE_NAME'] = str(tmp / 'db.sqlite3')
os.environ['BASE_DATA_DIR'] = str(data_dir)
os.environ['DJANGO_SETTINGS_MODULE'] = 'core.settings.label_studio'
os.environ['TEST_ENVIRONMENT'] = '1'
os.environ['SENTRY_DSN'] = ''
os.environ['SENTRY_RATE'] = '0'
os.environ['COLLECT_ANALYTICS'] = '0'
os.environ['LATEST_VERSION_CHECK'] = '0'
sys.path.insert(0, str(worktree / 'label_studio'))
import django

django.setup()
from django.conf import settings

settings.MIGRATION_MODULES = {**settings.MIGRATION_MODULES, 'mzs': 'gap_migrations'}
sys.path.insert(0, str(tmp))
from django.db import connections
from django.db.migrations.executor import MigrationExecutor

connection = connections['default']
expected_db = (tmp / 'db.sqlite3').resolve()
require(connection.vendor == 'sqlite', connection.vendor)
require(connection.settings_dict['ENGINE'] == 'django.db.backends.sqlite3', connection.settings_dict)
require(Path(connection.settings_dict['NAME']).resolve() == expected_db, connection.settings_dict)
require(Path(settings.BASE_DATA_DIR).resolve() == data_dir.resolve(), settings.BASE_DATA_DIR)
connection.ensure_connection()
with connection.cursor() as cursor:
    cursor.execute('PRAGMA database_list')
    main_files = [row[2] for row in cursor.fetchall() if row[1] == 'main']
require(main_files and Path(main_files[0]).resolve() == expected_db, main_files)


def apply(target):
    MigrationExecutor(connection).migrate([('mzs', target)])


def table_sql():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='mzs_demo_gap_ledger'"
        )
        row = cursor.fetchone()
        return row[0] if row else None


def applied_mzs():
    with connection.cursor() as cursor:
        cursor.execute("SELECT name FROM django_migrations WHERE app='mzs' ORDER BY name")
        return [row[0] for row in cursor.fetchall()]


if scenario == 'empty':
    apply('0020_merge_gap_ledger')
    require(table_sql() is not None, 'ledger table was not created')
    require('0018_demo_gap_ledger' in applied_mzs(), '0018 was not recorded')
    require('0020_merge_gap_ledger' in applied_mzs(), '0020 merge was not recorded')
elif scenario == 'old17':
    apply('0017_menu_directories')
    require(table_sql() is None, 'ledger table existed before 0018')
    apply('0020_merge_gap_ledger')
    require(table_sql() is not None, 'ledger table was not created')
    require(applied_mzs() == [
        '0017_menu_directories',
        '0018_demo_gap_ledger',
        '0019_stub_menu',
        '0020_merge_gap_ledger',
    ], applied_mzs())
elif scenario == 'old0020':
    # Simulate the R3 integration history: old 0020_demo_gap_ledger created the
    # table without applying 0018_demo_gap_ledger, then the branch is upgraded
    # to the new 0020 merge.
    (package / '0020_demo_gap_ledger.py').write_text(
        "from django.db import migrations, models\n"
        "import django.db.models.deletion\n\n"
        "class Migration(migrations.Migration):\n"
        "    dependencies = [('mzs', '0019_stub_menu')]\n"
        "    operations = [migrations.CreateModel(\n"
        "        name='DemoGapLedger',\n"
        "        fields=[\n"
        "            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),\n"
        "            ('role_id', models.PositiveBigIntegerField(blank=True, null=True)),\n"
        "            ('model_endpoint_id', models.PositiveBigIntegerField(blank=True, null=True)),\n"
        "            ('projects', models.JSONField(default=dict)),\n"
        "            ('approved_members', models.JSONField(default=dict)),\n"
        "            ('assigned_members', models.JSONField(default=list)),\n"
        "            ('created_at', models.DateTimeField(auto_now_add=True)),\n"
        "            ('updated_at', models.DateTimeField(auto_now=True)),\n"
        "            ('organization', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='organizations.organization')),\n"
        "        ],\n"
        "        options={'db_table': 'mzs_demo_gap_ledger'},\n"
        "    )]\n"
    )
    apply('0020_demo_gap_ledger')
    require(table_sql() is not None, 'legacy 0020 ledger table missing')
    require('0018_demo_gap_ledger' not in applied_mzs(), '0018 unexpectedly recorded')
    schema_before = table_sql()
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO organization (title, created_at, updated_at) "
            "VALUES ('legacy-org', '2026-12-22 00:00:00', '2026-12-22 00:00:00')"
        )
        org_id = cursor.lastrowid
        cursor.execute(
            "INSERT INTO mzs_demo_gap_ledger "
            "(organization_id, projects, approved_members, assigned_members, created_at, updated_at) "
            "VALUES (%s, '{\"gap-red\": 42}', '{\"reviewer\": 7}', '[1]', "
            "'2026-12-22 00:00:00', '2026-12-22 00:00:00')",
            [org_id],
        )
        ledger_id = cursor.lastrowid
    (package / '0020_demo_gap_ledger.py').unlink()
    (package / '0020_merge_gap_ledger.py').write_text(
        "from django.db import migrations\n\n"
        "class Migration(migrations.Migration):\n"
        "    dependencies = [('mzs', '0019_stub_menu'), ('mzs', '0018_demo_gap_ledger')]\n"
        "    operations = []\n"
    )
    apply('0020_merge_gap_ledger')
    require(table_sql() == schema_before, 'table schema changed unexpectedly')
    with connection.cursor() as cursor:
        cursor.execute(
            'SELECT projects, approved_members, assigned_members FROM mzs_demo_gap_ledger WHERE id = %s',
            [ledger_id],
        )
        row = cursor.fetchone()
    require(row == ('{"gap-red": 42}', '{"reviewer": 7}', '[1]'), row)
    require('0018_demo_gap_ledger' in applied_mzs(), '0018 was not recorded')
    require('0020_merge_gap_ledger' in applied_mzs(), '0020 merge was not recorded')
elif scenario == 'old0020_nopk':
    # A deformed legacy table created with CREATE TABLE AS SELECT only gets
    # back its organization unique index.  It has no primary key, no foreign
    # key and nullable columns, so 0018 must reject it without changing it.
    apply('0017_menu_directories')
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO organization (title, created_at, updated_at) "
            "VALUES ('legacy-org', '2026-12-22 00:00:00', '2026-12-22 00:00:00')"
        )
        org_id = cursor.lastrowid
        cursor.execute(
            "CREATE TABLE mzs_demo_gap_ledger AS "
            "SELECT 1 AS id, %d AS organization_id, NULL AS role_id, "
            "NULL AS model_endpoint_id, '{\"gap-red\": 42}' AS projects, "
            "'{\"reviewer\": 7}' AS approved_members, '[1]' AS assigned_members, "
            "'2026-12-22 00:00:00' AS created_at, '2026-12-22 00:00:00' AS updated_at"
            % org_id
        )
        cursor.execute(
            'CREATE UNIQUE INDEX mzs_demo_gap_ledger_organization_id_uniq '
            'ON mzs_demo_gap_ledger (organization_id)'
        )
    schema_before = table_sql()
    with connection.cursor() as cursor:
        cursor.execute(
            'SELECT id, organization_id, projects, approved_members, assigned_members '
            'FROM mzs_demo_gap_ledger'
        )
        row_before = cursor.fetchone()
    try:
        apply('0020_merge_gap_ledger')
    except ValueError as exc:
        require('primary key' in str(exc).lower(), exc)
    else:
        raise AssertionError('incompatible CTAS ledger table was accepted')
    require(table_sql() == schema_before, 'table schema changed unexpectedly')
    with connection.cursor() as cursor:
        cursor.execute(
            'SELECT id, organization_id, projects, approved_members, assigned_members '
            'FROM mzs_demo_gap_ledger'
        )
        row_after = cursor.fetchone()
    require(row_after == row_before, 'deformed table rows changed')
    require('0018_demo_gap_ledger' not in applied_mzs(), '0018 was recorded after rejection')
    require('0020_merge_gap_ledger' not in applied_mzs(), '0020 was recorded after rejection')
elif scenario == 'old18':
    apply('0018_demo_gap_ledger')
    schema_before = table_sql()
    require(schema_before is not None, '0018 table missing')
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO organization (title, created_at, updated_at) "
            "VALUES ('migration-org', '2026-12-22 00:00:00', '2026-12-22 00:00:00')"
        )
        org_id = cursor.lastrowid
        cursor.execute(
            "INSERT INTO mzs_demo_gap_ledger "
            "(organization_id, projects, approved_members, assigned_members, created_at, updated_at) "
            "VALUES (%s, '{\"1\": {\"inner_ids\": [1, 2, 3]}}', '{\"reviewer\": 7}', '[1]', "
            "'2026-12-22 00:00:00', '2026-12-22 00:00:00')",
            [org_id],
        )
        ledger_id = cursor.lastrowid
    apply('0020_merge_gap_ledger')
    require(table_sql() == schema_before, 'table schema changed unexpectedly')
    with connection.cursor() as cursor:
        cursor.execute(
            'SELECT projects, approved_members, assigned_members FROM mzs_demo_gap_ledger WHERE id = %s',
            [ledger_id],
        )
        row = cursor.fetchone()
    require(row == (
        '{"1": {"inner_ids": [1, 2, 3]}}',
        '{"reviewer": 7}',
        '[1]',
    ), row)
    require('0018_demo_gap_ledger' in applied_mzs(), '0018 was not recorded')
    require('0020_merge_gap_ledger' in applied_mzs(), '0020 merge was not recorded')
else:
    raise SystemExit(f'unknown scenario {scenario}')
connection.close()
print(json.dumps({'scenario': scenario, 'status': 'ok'}))
'''


def _child_environment():
    """Build a whitelist child environment; never inherit app/DB/PG settings."""
    allowed = (
        'PATH',
        'HOME',
        'LANG',
        'LC_ALL',
        'LC_CTYPE',
        'TMPDIR',
        'TEMP',
        'TMP',
        'SYSTEMROOT',
        'WINDIR',
        'COMSPEC',
        'PATHEXT',
        'LD_LIBRARY_PATH',
        'DYLD_LIBRARY_PATH',
    )
    child_env = {key: os.environ[key] for key in allowed if key in os.environ}
    # Do not inherit -O / PYTHONOPTIMIZE: every child check must run.
    child_env.pop('PYTHONOPTIMIZE', None)
    child_env.pop('PYTHONOPTIMIZE_', None)
    return child_env


def main():
    if sys.flags.optimize != 0:
        raise SystemExit('verify_gap_migration_history.py must not run with -O/optimize')
    for scenario in ('empty', 'old17', 'old18', 'old0020', 'old0020_nopk'):
        tmp = Path(tempfile.mkdtemp(prefix=f'gap-migration-{scenario}-'))
        try:
            child_env = _child_environment()
            result = subprocess.run(
                [sys.executable, '-c', CHILD, str(WORKTREE), str(tmp), scenario],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
                env=child_env,
            )
            if result.returncode != 0:
                sys.stderr.write(result.stdout)
                sys.stderr.write(result.stderr)
                raise SystemExit(f'migration scenario failed: {scenario}')
            print(f'OK {scenario}: {result.stdout.strip().splitlines()[-1]}')
        finally:
            shutil.rmtree(tmp)
    print('OK all migration history scenarios')


if __name__ == '__main__':
    main()
