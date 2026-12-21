"""Run the native drift command and check its findings in one read-only PG snapshot."""

import argparse
import os
import sys

import django
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.db.migrations.recorder import MigrationRecorder

PER_PROJECT = {('projects', '0026_auto_20231103_0020'), ('tasks', '0033_annotation_updated_by_fill')}
MODEL = ('ml_models', '0011_thirdpartymodelversion_model_provider_connection')
KNOWN = PER_PROJECT | {MODEL, ('tasks', '0035_auto_20221221_1116'), ('tasks', '0045_auto_20231124_1238')}
INDEXES = {
    'tasks_annotations_result_proj_gin': 'gin (project_id, ((result)::text) gin_trgm_ops)',
    'task_comple_project_0bc0be_idx': 'btree (project_id, completed_by_id)',
    'task_comple_task_id_a6bdec_idx': 'btree (task_id, id)',
}


def require(ok, detail):
    if not ok:
        raise SystemExit(f'BLOCKED: {detail}')


def check_indexes(cursor):
    from core.utils.params import get_env

    require(get_env('SKIP_BTREE_GIN_EXTENSION') != 'full', 'GIN skipped: business review required')
    cursor.execute("SELECT extname FROM pg_extension WHERE extname IN ('btree_gin', 'pg_trgm')")
    require(len(cursor.fetchall()) == 2, 'verify btree_gin and pg_trgm with DBA')
    cursor.execute('''
        SELECT c.relname, pg_get_indexdef(i.indexrelid), i.indisvalid AND i.indisready AND i.indislive
          FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
         WHERE i.indrelid = 'public.task_completion'::regclass AND c.relname = ANY(%s)
    ''', [list(INDEXES)])
    actual = {name: definition for name, definition, valid in cursor.fetchall() if valid}
    for name, spec in INDEXES.items():
        require(actual.get(name) == f'CREATE INDEX {name} ON public.task_completion USING {spec}',
                f'missing, invalid or unexpected index: {name}')


def check_models():
    from ml_model_providers.models import ModelProviderConnection, ModelProviders
    from ml_models.models import ThirdPartyModelVersion

    versions = ThirdPartyModelVersion.objects.filter(provider__in=[ModelProviders.OPENAI, ModelProviders.AZURE_OPENAI])
    for version in versions.iterator():
        candidates = ModelProviderConnection.objects.filter(organization_id=version.organization_id,
                                                            provider=version.provider)
        if version.provider == ModelProviders.AZURE_OPENAI:
            candidates = candidates.filter(deployment_name=version.provider_model_id)
        ids = list(candidates.values_list('pk', flat=True)[:2])
        require(ids == [version.model_provider_connection_id],
                f'missing, ambiguous or mismatched provider backfill; review model_version={version.pk}')


def check_roles():
    from mzs.access.catalog import ROLE_CODES
    from mzs.access.policy import permission_codes
    from mzs.access.services import effective_admins
    from organizations.models import Organization, OrganizationMember

    require(Organization.objects.exists(), 'no organization; provision and verify administrators before release')
    for org in Organization.objects.values_list('pk', flat=True):
        admins = effective_admins(org).select_related('member').exclude(member__user__email='')
        require(any(set(ROLE_CODES['admin']) <= permission_codes(a.member) for a in admins),
                f'no effective administrator: organization={org}')
        members = OrganizationMember.objects.filter(organization_id=org, deleted_at__isnull=True,
                                                    user__is_active=True).exclude(mzs_access__enabled=False)
        missing = [m.pk for m in members.iterator() if not permission_codes(m)]
        require(not missing, f'review unmapped active members: organization={org} member_ids={missing}')


def verify_snapshot(release):
    from core.management.commands import check_schema_drift as native
    from core.models import AsyncMigrationStatus
    from projects.models import Project

    require(connection.vendor == 'postgresql', 'PostgreSQL required')
    with connection.cursor() as cursor:
        code = 0
        try:
            call_command('check_schema_drift', skip_checks=False, no_color=True)
        except CommandError as error:
            print(f'CommandError: {error}', file=sys.stderr)
            code = error.returncode
            require(code == 1 and str(error) == 'Schema drift detected. See output above.', 'unexpected native failure')
        print(f'native check_schema_drift exit={code}', flush=True)
        require(settings.MZS_ACCESS_ENFORCED is True, 'authorization not enforced')
        cursor.execute('SELECT current_schema()')
        require(cursor.fetchone() == ('public',), 'unreviewed schema')
        require(not native.find_missing_columns(native.iter_expected_columns(), native.fetch_actual_columns()),
                'missing columns')
        require(not AsyncMigrationStatus.objects.exclude(status=AsyncMigrationStatus.STATUS_FINISHED).exists(),
                'unfinished or unknown async status')
        lost = {(r.app, r.name) for r in native.find_lost_async_migrations()}
        require(bool(lost) == bool(code), 'inconsistent native result')
        require(not lost - KNOWN, f'unclassified missing status: {sorted(lost - KNOWN)}')
        require(KNOWN <= set(MigrationRecorder(connection).applied_migrations()), 'missing migration records')
        if lost & PER_PROJECT:
            require(os.getenv('MZS_FRESH_DB_VERIFIED') == 'YES' and not Project._base_manager.exists(),
                    'missing per-project statuses: require verified new DB AND zero projects; review with business owner')
        check_indexes(cursor)
        if MODEL in lost:
            check_models()
        if lost:
            print(f'WARNING: verified missing-status exceptions only: {sorted(lost)}', file=sys.stderr)
        if release:
            check_roles()
        print('O1 checks passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', action='store_true')
    args = parser.parse_args()
    django.setup()
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        verify_snapshot(args.release)
