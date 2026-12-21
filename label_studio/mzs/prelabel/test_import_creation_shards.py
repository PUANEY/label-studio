from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from data_import.functions import _async_import_background_streaming, _async_reimport_background_streaming
from data_import.models import FileUpload
from django.core.management import call_command
from django.db import connection, connections
from io_storages.base_models import import_sync_background
from io_storages.s3.models import S3ImportStorage, S3ImportStorageLink
from io_storages.utils import StorageObject
from mzs.jobs.models import Job
from mzs.prelabel.models import ImportSyncEvent
from mzs.prelabel.service import record_import_event
from mzs.project_ops.maintenance import MaintenanceLocked
from mzs.project_ops.models import ProjectProfile
from projects.models import ProjectImport, ProjectReimport

from .test_import_sync_events import actor, project  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def django_db_setup(django_db_setup):
    # Keep the patch active through transaction teardown. Some migrated tables are absent from the flush list.
    if connection.vendor != 'postgresql':
        yield
        return
    sql_flush = connection.ops.sql_flush

    def cascade_flush(style, tables, *, reset_sequences=False, allow_cascade=False):
        return sql_flush(style, tables, reset_sequences=reset_sequences, allow_cascade=True)

    with patch.object(connection.ops, 'sql_flush', cascade_flush):
        yield


def activate_maintenance(project):
    if connection.vendor != 'postgresql':
        pytest.skip('requires separate PostgreSQL connections')

    def activate():
        try:
            ProjectProfile.objects.update_or_create(project=project, defaults={'maintenance_state': 'purging'})
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(activate).result(timeout=10)


@pytest.mark.parametrize('failure', ['interrupted', 'event_write', 'maintenance'])
@pytest.mark.parametrize('reimport', [False, True])
def test_streaming_import_recovers_committed_shards(actor, project, monkeypatch, reimport, failure):  # noqa: F811
    org, user, _ = actor
    monkeypatch.setenv('MZS_JOB_MAX_ITEMS', '2')
    tasks = [{'data': {'image': f'/data/local-files/?d={i}.png'}} for i in range(3)]

    def batch(items):
        return (items, {}, {'image'}) if reimport else (items, [], {}, {'image'})

    def batches(*args, **kwargs):
        yield batch(tasks)
        if failure == 'interrupted':
            raise RuntimeError('interrupted after first batch')
        if failure == 'maintenance':
            activate_maintenance(project)
        yield batch([{'data': {'image': '/data/local-files/?d=rollback.png'}}])

    def record(project, ids, *, user):
        if project.tasks.filter(pk__in=ids, data__image__endswith='rollback.png').exists():
            raise RuntimeError('event_write failed')
        return record_import_event(project, ids, user=user)

    # A dropped wake simulates a process exiting just after the creation transaction committed.
    with (
        patch('mzs.prelabel.hooks.wake_import_consumer') as wake,
        patch('mzs.prelabel.hooks.record_import_event', side_effect=record),
        pytest.raises(MaintenanceLocked) if failure == 'maintenance' else pytest.raises(RuntimeError, match=failure),
    ):
        if reimport:
            entry = ProjectReimport.objects.create(project=project, file_upload_ids=[])
            with patch.object(FileUpload, 'load_tasks_from_uploaded_files_streaming', batches):
                _async_reimport_background_streaming(entry, project, org.pk, user)
        else:
            entry = ProjectImport.objects.create(project=project, commit_to_project=True)
            with patch('data_import.functions.load_tasks_for_async_import_streaming', batches):
                _async_import_background_streaming(entry, user, org.pk)

    wake.assert_called_once_with(project.pk)
    ids = list(project.tasks.order_by('pk').values_list('pk', flat=True))
    assert len(ids) == 3
    events = list(ImportSyncEvent.objects.filter(project=project).order_by('id'))
    assert sorted(event.task_ids for event in events) == [ids[:2], ids[2:]]
    assert not Job.objects.filter(project_id=project.pk).exists()

    if failure == 'maintenance':
        ProjectProfile.objects.filter(project=project).update(maintenance_state='')
    call_command('mzs_dispatch_import_sync', once=True)
    call_command('mzs_dispatch_import_sync', once=True)
    assert Job.objects.filter(project_id=project.pk).count() == 1
    assert ImportSyncEvent.objects.filter(project=project, state='queued').count() == 1


@pytest.mark.parametrize('bulk', [False, True])
@pytest.mark.parametrize('maintenance', [False, True])
def test_storage_scan_recovers_tasks_committed_before_scan_interruption(actor, project, settings, bulk, maintenance):  # noqa: F811
    settings.BATCH_SIZE = settings.MZS_JOB_MAX_ITEMS = 1
    settings.WEBHOOK_BATCH_SIZE = 100
    storage = S3ImportStorage.objects.create(project=project, bucket='test-bucket', use_blob_urls=True)
    assert storage.info_set_queued()

    def objects(key):
        yield StorageObject(key=key, task_data={'image': '/data/local-files/?d=first.png'})
        if maintenance:
            activate_maintenance(project)
            yield StorageObject(key='next.png', task_data={'image': '/data/local-files/?d=next.png'})
        else:
            raise RuntimeError('storage scan interrupted')

    org, user, member = actor
    with (
        patch.object(S3ImportStorage, 'iter_keys', return_value=iter(['first.png'])),
        patch.object(S3ImportStorage, 'get_data', side_effect=objects),
        patch('io_storages.base_models.flag_set', return_value=bulk),
        patch('mzs.prelabel.hooks.wake_import_consumer') as wake,
        pytest.raises(MaintenanceLocked) if maintenance else pytest.raises(RuntimeError, match='storage scan interrupted'),
    ):
        import_sync_background(S3ImportStorage, storage.pk, actor_id=user.pk, actor_organization_id=org.pk)

    wake.assert_called_once_with(project.pk)
    created = project.tasks.get()
    assert S3ImportStorageLink.objects.filter(storage=storage, task=created).exists()
    event = ImportSyncEvent.objects.get(project=project)
    assert event.task_ids == [created.pk] and event.actor_id == member.pk
