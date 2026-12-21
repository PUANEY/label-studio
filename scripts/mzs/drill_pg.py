"""Opt-in destructive tests for a disposable local o1_* PostgreSQL database only."""

import os
from contextlib import contextmanager
from io import StringIO
from unittest.mock import patch

import django
from django.core.management import call_command
from django.db import connection, transaction

from check_drift import INDEXES, check_roles, require, verify_snapshot


@contextmanager
def rejected(reason):
    try:
        yield
    except SystemExit as error:
        require(str(error).startswith(f'BLOCKED: {reason}'), f'unexpected rejection: {error}')
        print('EXPECTED:', error)
    else:
        raise AssertionError(f'expected rejection: {reason}')


def exercise(cursor):
    from django.contrib.auth import get_user_model
    from ml_model_providers.models import ModelProviderConnection
    from ml_models.models import ModelInterface, ThirdPartyModelVersion
    from mzs.access.models import MemberAccess, Role
    from mzs.access.services import seed_organization
    from organizations.models import Organization, OrganizationMember
    from projects.models import Project

    verify_snapshot(False)
    with patch.dict(os.environ, MZS_FRESH_DB_VERIFIED='NO'), rejected('missing per-project'):
        verify_snapshot(False)
    with patch.dict(os.environ, SKIP_BTREE_GIN_EXTENSION='full'), rejected('GIN skipped'):
        verify_snapshot(False)
    with rejected('no organization'):
        check_roles()
    faults = [
        ('ALTER TABLE project DROP COLUMN label_config_hash', 'missing columns'),
        ("UPDATE core_asyncmigrationstatus SET status='STARTED'", 'unfinished'),
        ("UPDATE core_asyncmigrationstatus SET status=NULL", 'unfinished'),
        ("DELETE FROM core_asyncmigrationstatus WHERE name='0052_auto_20241030_1757'", 'unclassified'),
        ('DROP INDEX task_comple_task_id_a6bdec_idx; CREATE INDEX task_comple_task_id_a6bdec_idx '
         'ON task_completion(id, task_id)', 'missing, invalid or unexpected index'),
    ]
    faults.extend((f'DROP INDEX {name}', 'missing, invalid or unexpected index') for name in INDEXES)
    for sql, reason in faults:
        with transaction.atomic():
            cursor.execute(sql)
            with rejected(reason):
                verify_snapshot(False)
            transaction.set_rollback(True)

    user = get_user_model().objects.create_user('o1@example.test', None)
    org = Organization.objects.create(title='O1', created_by=user)
    member = OrganizationMember.objects.create(organization=org, user=user)
    seed_organization(org.pk)
    call_command('mzs_role_mapping', dry_run=True, stdout=StringIO())
    with rejected('no effective administrator'):
        check_roles()
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='admin'))
    verify_snapshot(True)
    other = get_user_model().objects.create_user('unmapped@example.test', None)
    OrganizationMember.objects.create(organization=org, user=other)
    with rejected('review unmapped'):
        check_roles()

    parent = ModelInterface.objects.create(title='O1', organization=org, input_fields=[], output_classes=[])
    version = ThirdPartyModelVersion.objects.create(organization=org, parent_model=parent, provider='AzureOpenAI',
                                                   provider_model_id='sample')
    provider = ModelProviderConnection.objects.create(organization=org, provider='AzureOpenAI', deployment_name='sample')
    with rejected('missing, ambiguous'):
        verify_snapshot(False)
    version.model_provider_connection = provider
    version.save()
    verify_snapshot(False)
    Project.objects.bulk_create([Project(title='O1', organization=org)])
    with rejected('missing per-project'):
        verify_snapshot(False)


if __name__ == '__main__':
    django.setup()
    require(connection.vendor == 'postgresql' and connection.settings_dict['HOST'] == '127.0.0.1', 'local PG only')
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute('SELECT current_database(), (SELECT count(*) FROM organization), (SELECT count(*) FROM project)')
        db, orgs, projects = cursor.fetchone()
        require(db.startswith('o1_') and os.getenv('MZS_DISPOSABLE_DB') == db and not orgs and not projects,
                'set MZS_DISPOSABLE_DB to a disposable empty o1_* database name')
        cursor.execute("SET LOCAL lock_timeout='2s'")
        with patch.dict(os.environ, MZS_FRESH_DB_VERIFIED='YES'):
            exercise(cursor)
        transaction.set_rollback(True)
    print('Disposable database checks passed; transaction rolled back (sequences may advance).')
