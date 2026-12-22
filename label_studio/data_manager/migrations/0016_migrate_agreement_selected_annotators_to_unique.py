import logging
from contextlib import contextmanager
from copy import deepcopy

from core.models import AsyncMigrationStatus
from core.redis import start_job_async_or_sync
from django.apps import apps as django_apps
from django.db import DEFAULT_DB_ALIAS, connections, migrations, transaction
from django.db.models import F

migration_name = '0016_migrate_agreement_selected_annotators_to_unique'

logger = logging.getLogger(__name__)


@contextmanager
def migration_lock(db_alias, statuses):
    connection = connections[db_alias]
    if connection.vendor == 'mysql':
        # MySQL's named lock is connection-scoped and must outlive the commit.
        lock_name = f'data_manager.0016.{AsyncMigrationStatus._meta.db_table}'
        with connection.cursor() as cursor:
            cursor.execute('SELECT GET_LOCK(%s, 60)', [lock_name])
            if cursor.fetchone()[0] != 1:
                raise TimeoutError(f'Could not acquire lock for {migration_name}')
        try:
            with transaction.atomic(using=db_alias):
                yield
        finally:
            with connection.cursor() as cursor:
                cursor.execute('SELECT RELEASE_LOCK(%s)', [lock_name])
        return

    with transaction.atomic(using=db_alias):
        if connection.vendor == 'postgresql':
            # Serialize even when the status row is absent. Its name is not unique.
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_xact_lock(%s, %s)', [0x444D, 16])
        elif connection.vendor == 'sqlite':
            # Take SQLite's write lock before any read, even if no row matches.
            statuses.update(status=F('status'))
        yield


def forward_migration(db_alias=DEFAULT_DB_ALIAS):
    statuses = AsyncMigrationStatus.objects.using(db_alias).filter(name=migration_name, project__isnull=True)
    with migration_lock(db_alias, statuses):
        if statuses.filter(status=AsyncMigrationStatus.STATUS_FINISHED).exists():
            return
        if not statuses.exists():
            statuses.create(name=migration_name, status=AsyncMigrationStatus.STATUS_STARTED)

        updated = migrate_legacy_views(db_alias)
        statuses.update(status=AsyncMigrationStatus.STATUS_FINISHED)
    logger.info('%s updated %s View rows', migration_name, updated)


def migrate_legacy_views(db_alias):
    views = django_apps.get_model('data_manager', 'View').objects.using(db_alias)
    annotations = django_apps.get_model('tasks', 'Annotation').objects.using(db_alias)
    project_to_unique_annotators = {}
    updated = 0

    for row in views.values('id', 'project_id', 'data').iterator():
        data = row['data']
        agreement = data.get('agreement_selected') if isinstance(data, dict) else None
        if not isinstance(agreement, dict):
            continue

        # Legacy numeric lists used the project annotator roster. Keep all sentinels
        # and nested selections intact, including lists with an 'all' marker.
        existing = agreement.get('annotators')
        if not isinstance(existing, list) or not all(
            type(value) is int or (isinstance(value, str) and value.isascii() and value.isdecimal())
            for value in existing
        ):
            continue
        old_ids = {int(value) for value in existing}

        project_id = row['project_id']
        if project_id not in project_to_unique_annotators:
            project_to_unique_annotators[project_id] = set(
                annotations.filter(project_id=project_id, completed_by_id__isnull=False)
                .order_by()
                .values_list('completed_by_id', flat=True)
                .distinct()
            )
        new_ids = project_to_unique_annotators[project_id]
        if new_ids == old_ids:
            continue

        new_data = deepcopy(data)
        new_data['agreement_selected']['annotators'] = sorted(new_ids)
        # A user edit or 0017 may have changed the JSON since it was read.
        updated += views.filter(id=row['id'], data=data).update(data=new_data)
    return updated


def forwards(apps, schema_editor):
    start_job_async_or_sync(forward_migration, db_alias=schema_editor.connection.alias, queue_name='low')


def backwards(apps, schema_editor):
    # Irreversible: we cannot reconstruct the previous annotator lists safely.
    pass


class Migration(migrations.Migration):
    atomic = False

    dependencies = [('data_manager', '0015_alter_view_options')]

    operations = [migrations.RunPython(forwards, backwards)]
