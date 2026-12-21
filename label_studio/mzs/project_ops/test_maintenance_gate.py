"""B2 maintenance latch, purge execution and project list/overview coverage beyond the W0 contract tests."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from mzs.access.models import AccessAudit, MemberAccess, Role
from mzs.access.services import seed_organization
from mzs.jobs.models import ItemState, Job
from mzs.jobs.worker import execute
from mzs.project_ops.models import PrelabelPolicy, ProjectProfile, PurgeConfirmation
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.test import APIClient
from tasks.models import Annotation, Prediction, Task

pytestmark = pytest.mark.django_db
BASE = '/api/mzs/v1'


@pytest.fixture
def actor(settings):
    settings.MZS_ACCESS_ENFORCED = True
    settings.MZS_PROJECT_PURGES_ENABLED = True
    org = Organization.objects.create(title='B2 gate')
    user = get_user_model().objects.create_user(email='gate@example.test', active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    seed_organization(org.pk)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='admin'))
    client = APIClient()
    client.force_authenticate(user)
    return org, user, client


@pytest.mark.parametrize(
    'operation',
    [
        'next',
        'prediction-legacy',
        'prediction-batch',
        'attachment',
        'attachments',
        'storage-create',
        'storage-update',
        'storage-delete',
        'storage-sync',
        'storage-sync-race',
    ],
)
def test_other_native_writes_observe_maintenance(actor, operation):
    from data_import.models import FileUpload
    from io_storages.s3.models import S3ImportStorage
    from tasks.models import TaskLock

    org, user, client = actor
    project = Project.objects.create(organization=org, title='Native operations')
    task = Task.objects.create(project=project, data={'text': 'test'})
    upload = FileUpload.objects.create(project=project, user=user, file='dummy.txt')
    storage = S3ImportStorage.objects.create(project=project, bucket='test-bucket')
    profile = ProjectProfile.objects.create(
        project=project, maintenance_state='idle' if operation == 'storage-sync-race' else 'queued'
    )
    project_path = f'/api/projects/{project.pk}'
    storage_path = f'/api/storages/s3/{storage.pk}'

    def validate_connection():
        if operation == 'storage-sync-race':
            ProjectProfile.objects.filter(pk=profile.pk).update(maintenance_state='queued')

    with patch('io_storages.s3.models.S3ImportStorage.validate_connection', side_effect=validate_connection):
        if operation == 'next':
            response = client.get(f'{project_path}/next/')
        elif operation.startswith('prediction'):
            with patch('data_import.api.flag_set', return_value=operation == 'prediction-batch'):
                response = client.post(
                    f'{project_path}/import/predictions', [{'task': task.pk, 'result': []}], format='json'
                )
        elif operation == 'attachment':
            response = client.delete(f'/api/import/file-upload/{upload.pk}')
        elif operation == 'attachments':
            response = client.delete(f'{project_path}/file-uploads', {'file_upload_ids': [upload.pk]}, format='json')
        elif operation == 'storage-create':
            response = client.post('/api/storages/s3/', {'project': project.pk, 'bucket': 'second-bucket'}, format='json')
        elif operation == 'storage-update':
            response = client.patch(storage_path, {'title': 'changed'}, format='json')
        elif operation == 'storage-delete':
            response = client.delete(storage_path)
        else:
            with patch('io_storages.base_models.import_sync_background') as sync_background:
                response = client.post(f'{storage_path}/sync')
            sync_background.assert_not_called()

    assert response.status_code == 409, response.content
    assert not TaskLock.objects.filter(task=task).exists()
    assert not Prediction.objects.filter(task=task).exists()
    assert FileUpload.objects.filter(pk=upload.pk).exists()
    assert list(S3ImportStorage.objects.filter(project=project).values_list('pk', flat=True)) == [storage.pk]
    assert S3ImportStorage.objects.get(pk=storage.pk).title != 'changed'


def test_legacy_inference_rechecks_maintenance_after_remote_call(actor):
    from types import SimpleNamespace

    from ml.models import MLBackend

    org, _, client = actor
    project = Project.objects.create(organization=org, title='Legacy ML', evaluate_predictions_automatically=True)
    task = Task.objects.create(project=project, data={'text': 'test'})
    MLBackend.objects.bulk_create([MLBackend(project=project, url='http://ml.example.test')])

    def predictions(tasks):
        ProjectProfile.objects.filter(project=project).update(maintenance_state='queued')
        return [{'task': task.pk, 'project': project.pk, 'result': [], 'model_version': 'test'}]

    with (
        patch.object(MLBackend, 'healthcheck', return_value=SimpleNamespace(is_error=False)),
        patch.object(MLBackend, 'setup', return_value=SimpleNamespace(is_error=False, response={'model_version': 'test'})),
        patch.object(MLBackend, '_get_predictions_from_ml_backend', side_effect=predictions) as remote,
    ):
        response = client.get(f'/api/tasks/{task.pk}/')

    remote.assert_called_once()
    assert response.status_code == 409, response.content
    assert not Prediction.objects.filter(task=task).exists()


def purge(client, project, kind, key='purge', version='"1"'):
    root = f'{BASE}/projects/{project.pk}'
    preview = client.post(f'{root}/purge-preview', {'kind': kind}, format='json')
    assert preview.status_code == 200, preview.content
    return client.post(
        f'{root}/purges',
        {'confirm_token': preview.json()['confirm_token'], 'project_name': project.title},
        format='json',
        HTTP_IDEMPOTENCY_KEY=key,
        HTTP_IF_MATCH=version,
    )


@pytest.fixture
def django_db_setup(django_db_setup):
    from django.db import connection

    if connection.vendor != 'postgresql':
        yield
        return
    sql_flush = connection.ops.sql_flush

    def cascade_flush(style, tables, *, reset_sequences=False, allow_cascade=False):
        return sql_flush(style, tables, reset_sequences=reset_sequences, allow_cascade=True)

    # This module's real-transaction test needs to flush migrated FK dependents too.
    with patch.object(connection.ops, 'sql_flush', cascade_flush):
        yield


@pytest.mark.django_db(transaction=True)
def test_native_task_write_holds_latch_until_mutation_commits(actor):
    from django.db import DatabaseError, connection
    from tasks.api import TaskAPI

    if connection.vendor != 'postgresql':
        pytest.skip('row locking needs PostgreSQL')
    org, user, client = actor
    project = Project.objects.create(title='Native writer', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    profile = ProjectProfile.objects.create(project=project)
    original = TaskAPI.patch
    competing = connection.copy()
    checked = []

    def assert_latch(view, request, *args, **kwargs):
        # The native initial() gate has returned, but the mutation is yet to run. A
        # concurrent acceptance cannot take the latch in this interval.
        with pytest.raises(DatabaseError) as error:
            with competing.cursor() as cursor:
                cursor.execute(
                    'SELECT project_id FROM mzs_project_profile WHERE project_id = %s FOR UPDATE NOWAIT', [profile.pk]
                )
        assert error.value.__cause__.sqlstate == '55P03'
        checked.append(True)
        return original(view, request, *args, **kwargs)

    try:
        with patch.object(TaskAPI, 'patch', assert_latch):
            response = client.patch(f'/api/tasks/{task.pk}/', {'data': {'text': 'changed'}}, format='json')
        assert response.status_code == 200, response.content
        assert checked == [True]
    finally:
        competing.close()


def test_destructive_execution_is_disabled_by_default(actor, settings):
    org, user, client = actor
    settings.MZS_PROJECT_PURGES_ENABLED = False
    project = Project.objects.create(title='Disabled', organization=org, created_by=user)
    Task.objects.create(project=project, data={})
    response = purge(client, project, 'predictions')
    assert response.status_code == 403
    assert not Job.objects.exists()
    assert ProjectProfile.objects.get(project=project).maintenance_state == ''


def test_purge_requires_enforcement_and_matching_version(actor, settings):
    org, user, client = actor
    project = Project.objects.create(title='Guarded', organization=org, created_by=user)
    Task.objects.create(project=project, data={})
    root = f'{BASE}/projects/{project.pk}'
    preview = client.post(f'{root}/purge-preview', {'kind': 'predictions'}, format='json')
    body = {'confirm_token': preview.json()['confirm_token'], 'project_name': project.title}
    stale = client.post(
        f'{root}/purges', body, format='json', HTTP_IDEMPOTENCY_KEY='k', HTTP_IF_MATCH='"7"'
    )
    assert stale.status_code == 409
    assert stale.json()['error']['code'] == 'VERSION_CONFLICT'
    settings.MZS_ACCESS_ENFORCED = False
    accepted = client.post(
        f'{root}/purges', body, format='json', HTTP_IDEMPOTENCY_KEY='k', HTTP_IF_MATCH='"1"'
    )
    assert accepted.status_code == 403
    assert not Job.objects.exists()


def test_token_is_single_use_and_latch_blocks_native_writes(actor):
    org, user, client = actor
    project = Project.objects.create(title='Latched', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    Prediction.objects.create(project=project, task=task, result=[])
    root = f'{BASE}/projects/{project.pk}'
    preview = client.post(f'{root}/purge-preview', {'kind': 'predictions'}, format='json')
    body = {'confirm_token': preview.json()['confirm_token'], 'project_name': project.title}
    options = {'format': 'json', 'HTTP_IF_MATCH': '"1"'}
    accepted = client.post(f'{root}/purges', body, HTTP_IDEMPOTENCY_KEY='first', **options)
    assert accepted.status_code == 202
    assert PurgeConfirmation.objects.get().consumed_at is not None
    # The same token may not start a second purge.
    assert client.post(f'{root}/purges', body, HTTP_IDEMPOTENCY_KEY='second', **options).status_code == 409
    assert Job.objects.count() == 1
    # Native writes and a second purge are refused while the latch is held.
    assert client.patch(f'/api/projects/{project.pk}/', {'title': 'x'}, format='json').status_code == 409
    assert client.post(f'/api/tasks/{task.pk}/annotations/', {'result': []}, format='json').status_code == 409
    assert client.post(
        '/api/predictions/', {'task': task.pk, 'project': project.pk, 'result': []}, format='json'
    ).status_code == 409
    assert client.post(f'{root}/workbench/start', {}, format='json').status_code == 409
    job = Job.objects.get(pk=accepted.json()['id'])
    execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert job.state == 'succeeded'
    assert job.irreversible is True
    profile = ProjectProfile.objects.get(project=project)
    assert profile.maintenance_state == ''
    assert profile.maintenance_job is None
    released = client.patch(f'/api/projects/{project.pk}/', {'title': 'x'}, format='json')
    assert released.status_code != 409, released.content


def test_irreversible_failure_keeps_the_latch(actor):
    org, user, client = actor
    project = Project.objects.create(title='Stuck', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    Prediction.objects.create(project=project, task=task, result=[])
    accepted = purge(client, project, 'predictions')
    job = Job.objects.get(pk=accepted.json()['id'])
    with patch('mzs.project_ops.maintenance._delete', side_effect=RuntimeError('boom')):
        execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert job.state == 'failed'
    assert job.error_code == 'JOB_EXECUTION_FAILED'
    profile = ProjectProfile.objects.get(project=project)
    assert profile.maintenance_state in ('queued', 'purging')
    assert Prediction.objects.exists()
    assert client.patch(f'/api/projects/{project.pk}/', {'title': 'x'}, format='json').status_code == 409


def test_annotations_purge_keeps_predictions_and_recalculates(actor):
    org, user, client = actor
    project = Project.objects.create(title='Annotations', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    prediction = Prediction.objects.create(project=project, task=task, result=[])
    Annotation.objects.create(project=project, task=task, parent_prediction=prediction, result=[])
    accepted = purge(client, project, 'annotations')
    assert accepted.status_code == 202
    job = Job.objects.get(pk=accepted.json()['id'])
    execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert job.state == 'succeeded'
    assert not Annotation.objects.exists()
    assert Prediction.objects.filter(pk=prediction.pk).exists()
    task.refresh_from_db()
    assert task.total_annotations == 0
    assert task.is_labeled is False
    assert ProjectProfile.objects.get(project=project).maintenance_state == ''


def test_tasks_purge_removes_tasks_and_keeps_the_project(actor):
    org, user, client = actor
    project = Project.objects.create(title='Tasks', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    Annotation.objects.create(project=project, task=task, result=[])
    accepted = purge(client, project, 'tasks')
    job = Job.objects.get(pk=accepted.json()['id'])
    execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert job.state == 'succeeded'
    assert not Task.objects.filter(project=project).exists()
    assert Project.objects.filter(pk=project.pk).exists()
    assert ProjectProfile.objects.get(project=project).maintenance_state == ''


def accept(client, project, kind, key='purge'):
    profile, _ = ProjectProfile.objects.get_or_create(project=project)
    response = purge(client, project, kind, key=key, version=f'"{profile.version}"')
    assert response.status_code == 202, response.content
    return Job.objects.get(pk=response.json()['id'])


def retry(client, job):
    response = client.post(
        f'{BASE}/jobs/{job.id}/actions',
        {'action': 'retry'},
        format='json',
        HTTP_IF_MATCH=f'"{job.version}"',
        HTTP_IDEMPOTENCY_KEY=f'retry-{job.version}',
    )
    assert response.status_code == 202, response.content


def test_interrupted_chunk_rolls_back_and_retry_resumes_only_pending_items(actor, settings):
    from mzs.project_ops import maintenance

    org, user, client = actor
    settings.MZS_PURGE_CHUNK_SIZE = 2
    project = Project.objects.create(title='Interrupted', organization=org, created_by=user)
    tasks = [Task.objects.create(project=project, data={}) for _ in range(4)]
    for task in tasks:
        Prediction.objects.create(project=project, task=task, result=[])
    job = accept(client, project, 'predictions')
    real_delete, deleted = maintenance._delete, []

    def stop_in_second_chunk(project, kind, task_ids, actor_id):
        deleted.append(list(task_ids))
        if len(deleted) == 2:
            raise RuntimeError('worker stopped mid-chunk')
        return real_delete(project, kind, task_ids, actor_id)

    with patch('mzs.project_ops.maintenance._delete', side_effect=stop_in_second_chunk):
        execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    # The committed chunk stays committed, the interrupted chunk is rolled back whole, and the job
    # reports the generic execution failure while the project stays gated.
    assert (job.state, job.error_code, job.irreversible) == ('failed', 'JOB_EXECUTION_FAILED', True)
    assert (job.processed, job.succeeded, job.failed, job.skipped) == (2, 2, 0, 0)
    states = list(job.items.order_by('task_id').values_list('state', flat=True))
    assert states == ['succeeded', 'succeeded', 'pending', 'pending']
    assert Prediction.objects.filter(task_id__in=[task.pk for task in tasks[:2]]).count() == 0
    assert Prediction.objects.filter(task_id__in=[task.pk for task in tasks[2:]]).count() == 2
    profile = ProjectProfile.objects.get(project=project)
    assert profile.maintenance_state == 'purging'
    assert client.patch(f'/api/projects/{project.pk}/', {'title': 'x'}, format='json').status_code == 409
    # Irreversible: the user cannot cancel, only recover the unfinished chunk or dismiss the record.
    assert client.get(f'{BASE}/jobs/{job.id}').json()['allowed_actions'] == ['retry', 'dismiss']
    previous = job.generation
    retry(client, job)
    job.refresh_from_db()
    assert (job.state, job.generation) == ('queued', previous + 1)
    execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert (job.state, job.processed, job.succeeded, job.failed, job.skipped) == ('succeeded', 4, 4, 0, 0)
    assert not Prediction.objects.exists()
    first, second = [task.pk for task in tasks[:2]], [task.pk for task in tasks[2:]]
    # The interrupted run attempted both chunks; only the committed chunks of both runs reached the audit.
    assert deleted == [first, second]
    audits = AccessAudit.objects.filter(action='project.purge.predictions').order_by('pk')
    assert list(audits.values_list('before__task_ids', flat=True)) == [first, second]
    profile.refresh_from_db()
    assert (profile.maintenance_state, profile.maintenance_job) == ('', None)
    assert client.patch(f'/api/projects/{project.pk}/', {'title': 'x'}, format='json').status_code != 409




def test_partial_task_purge_rebuilds_summary_for_retained_tasks(actor):
    org, user, client = actor
    project = Project.objects.create(title='Retained summary', organization=org, created_by=user)
    kept = Task.objects.create(project=project, data={'text': 'kept'})
    purged = Task.objects.create(project=project, data={'text': 'purged'})
    project.summary.update_data_columns(project.tasks.all())
    job = accept(client, project, 'tasks')
    Task.objects.filter(pk=kept.pk).update(updated_at=timezone.now() + timedelta(seconds=1))

    execute(job.pk, job.generation, job.deployment_epoch)

    job.refresh_from_db()
    assert job.state == 'partial_failed'
    assert Task.objects.filter(pk=kept.pk).exists()
    assert not Task.objects.filter(pk=purged.pk).exists()
    summary = project.summary
    summary.refresh_from_db()
    assert summary.all_data_columns == {'text': 1}
    assert summary.common_data_columns == ['text']


@pytest.mark.parametrize('kind', ['tasks', 'annotations', 'predictions'])
def test_changed_task_fails_closed_and_is_never_deleted(actor, kind):
    org, user, client = actor
    project = Project.objects.create(title=f'Stale {kind}', organization=org, created_by=user)
    kept, purged = (Task.objects.create(project=project, data={}) for _ in range(2))
    for task in (kept, purged):
        Annotation.objects.create(project=project, task=task, result=[])
        Prediction.objects.create(project=project, task=task, result=[])
    job = accept(client, project, kind)
    # A native write that slips past the advisory latch check changes one task after confirmation.
    Task.objects.filter(pk=kept.pk).update(updated_at=timezone.now() + timedelta(seconds=1))
    execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    # The changed task is kept and reported as failed, never skipped, so the job never succeeds.
    assert (job.state, job.succeeded, job.failed, job.skipped) == ('partial_failed', 1, 1, 0)
    item = job.items.get(task_id=kept.pk)
    assert (item.state, item.terminal_reason) == (ItemState.FAILED, 'INPUT_REVISION_CHANGED')
    assert job.items.get(task_id=purged.pk).state == ItemState.SUCCEEDED
    audit = AccessAudit.objects.get(action=f'project.purge.{kind}')
    assert audit.before['task_ids'] == [purged.pk]
    assert Task.objects.filter(pk=kept.pk).exists()
    if kind == 'tasks':
        assert not Task.objects.filter(pk=purged.pk).exists()
        assert Annotation.objects.filter(task_id=kept.pk).count() == 1
    else:
        assert Task.objects.filter(pk__in=[kept.pk, purged.pk]).count() == 2
        if kind == 'annotations':
            assert not Annotation.objects.filter(task_id=purged.pk).exists()
            assert Annotation.objects.filter(task_id=kept.pk).count() == 1
            assert Prediction.objects.count() == 2
        else:
            assert not Prediction.objects.filter(task_id=purged.pk).exists()
            assert Prediction.objects.filter(task_id=kept.pk).count() == 1
            assert Annotation.objects.count() == 2
    # The job completed deterministically, so the latch is released; the kept task needs a new confirmation.
    assert ProjectProfile.objects.get(project=project).maintenance_state == ''
    assert client.patch(f'/api/projects/{project.pk}/', {'title': 'x'}, format='json').status_code != 409
    again = accept(client, project, kind, key='again')
    execute(again.pk, again.generation, again.deployment_epoch)
    assert Job.objects.get(pk=again.pk).state == 'succeeded'
    if kind == 'tasks':
        assert not Task.objects.exists()
    elif kind == 'annotations':
        assert not Annotation.objects.exists()
    else:
        assert not Prediction.objects.exists()


@pytest.mark.parametrize('kind', ['tasks', 'annotations', 'predictions'])
@pytest.mark.parametrize('change', ['draft-edit', 'draft-replace', 'prediction-edit'])
def test_purge_chunk_rechecks_child_scope_even_without_task_revision_change(actor, settings, kind, change):
    from tasks.models import AnnotationDraft

    org, user, client = actor
    settings.MZS_PURGE_CHUNK_SIZE = 1
    project = Project.objects.create(title='Child revision', organization=org, created_by=user)
    fresh, stale = (Task.objects.create(project=project, data={}) for _ in range(2))
    for task in (fresh, stale):
        Annotation.objects.create(project=project, task=task, result=[])
        Prediction.objects.create(project=project, task=task, result=[])
    draft = AnnotationDraft.objects.create(task=stale, user=user, result=[])
    job = accept(client, project, kind)
    stale.refresh_from_db()
    revision = stale.updated_at
    if change == 'draft-edit':
        AnnotationDraft.objects.filter(pk=draft.pk).update(updated_at=timezone.now() + timedelta(seconds=1))
    elif change == 'draft-replace':
        AnnotationDraft.objects.filter(pk=draft.pk).delete()
        AnnotationDraft.objects.create(task=stale, user=user, result=[])
    else:
        Prediction.objects.filter(task=stale).update(updated_at=timezone.now() + timedelta(seconds=1))
    stale.refresh_from_db()
    assert stale.updated_at == revision
    execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert (job.state, job.succeeded, job.failed) == ('partial_failed', 1, 1)
    item = job.items.get(task_id=stale.pk)
    assert (item.state, item.terminal_reason) == (ItemState.FAILED, 'INPUT_REVISION_CHANGED')
    assert Task.objects.filter(pk=stale.pk).exists()
    assert Annotation.objects.filter(task=stale).count() == 1
    assert Prediction.objects.filter(task=stale).count() == 1
    assert AnnotationDraft.objects.filter(task=stale).count() == 1
    assert ProjectProfile.objects.get(project=project).maintenance_state == ''


def test_changed_task_alone_fails_the_job_without_deleting(actor):
    org, user, client = actor
    project = Project.objects.create(title='Stale alone', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    prediction = Prediction.objects.create(project=project, task=task, result=[])
    job = accept(client, project, 'predictions')
    Annotation.objects.create(project=project, task=task, result=[])
    execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert (job.state, job.succeeded, job.failed, job.skipped) == ('failed', 0, 1, 0)
    assert Prediction.objects.filter(pk=prediction.pk).exists()
    assert Annotation.objects.filter(task_id=task.pk).count() == 1
    assert ProjectProfile.objects.get(project=project).maintenance_state == ''


def test_cancel_before_the_irreversible_phase_deletes_nothing(actor):
    from django.core.management import call_command
    from mzs.jobs.worker import claim, finish
    from mzs.project_ops.maintenance import run

    org, user, client = actor
    project = Project.objects.create(title='Canceled', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    prediction = Prediction.objects.create(project=project, task=task, result=[])
    job = accept(client, project, 'tasks')
    lease = claim(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    response = client.post(
        f'{BASE}/jobs/{job.id}/actions', {'action': 'cancel'}, format='json', HTTP_IF_MATCH=f'"{job.version}"'
    )
    assert (response.status_code, response.json()['state']) == (200, 'canceling')
    # The running worker meets the cancel at its next fenced boundary instead of deleting anything.
    with patch('mzs.project_ops.maintenance._delete') as delete:
        run(lease)
    delete.assert_not_called()
    # execute() always closes the handler with a fenced finish(), and that is where the cancel settles.
    assert finish(lease) is False
    job.refresh_from_db()
    assert (job.state, job.irreversible) == ('canceled', False)
    assert list(job.items.values_list('state', 'terminal_reason')) == [('canceled', 'CANCELED_BY_REQUEST')]
    assert Task.objects.filter(pk=task.pk).exists()
    assert Prediction.objects.filter(pk=prediction.pk).exists()
    # Fail closed: the latch is only released for a job that already reached a terminal state.
    assert ProjectProfile.objects.get(project=project).maintenance_state == 'queued'
    call_command('mzs_clear_maintenance_gate', organization=org.pk, project=project.pk)
    assert ProjectProfile.objects.get(project=project).maintenance_state == ''


def test_purge_disabled_after_accept_fails_closed(actor, settings):
    from django.core.management import call_command

    org, user, client = actor
    project = Project.objects.create(title='Disabled later', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    prediction = Prediction.objects.create(project=project, task=task, result=[])
    job = accept(client, project, 'predictions')
    settings.MZS_PROJECT_PURGES_ENABLED = False
    execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert (job.state, job.error_code, job.irreversible) == ('failed', 'PURGE_DISABLED', False)
    assert Prediction.objects.filter(pk=prediction.pk).exists()
    assert ProjectProfile.objects.get(project=project).maintenance_state == 'queued'
    call_command('mzs_clear_maintenance_gate', organization=org.pk, project=project.pk)
    assert ProjectProfile.objects.get(project=project).maintenance_state == ''


def test_invalid_snapshot_fails_with_its_code(actor):
    org, user, client = actor
    project = Project.objects.create(title='Invalid snapshot', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    prediction = Prediction.objects.create(project=project, task=task, result=[])
    job = accept(client, project, 'predictions')
    Job.objects.filter(pk=job.pk).update(config_snapshot={'kind': 'everything', 'task_ids': [task.pk]})
    execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert (job.state, job.error_code) == ('failed', 'INVALID_PURGE_SNAPSHOT')
    assert Prediction.objects.filter(pk=prediction.pk).exists()
    assert ProjectProfile.objects.get(project=project).maintenance_state == 'queued'


def test_list_filters_pagination_and_cross_tenant_scope(actor):
    org, user, client = actor
    own = Project.objects.create(title='Alpha', organization=org, created_by=user)
    Project.objects.create(title='Beta', organization=org, created_by=user)
    Project.objects.create(title='Alpha', organization=Organization.objects.create(title='Other'))
    assert client.get(f'{BASE}/projects').json()['count'] == 2
    assert client.get(f'{BASE}/projects?q=alph').json()['count'] == 1
    assert client.get(f'{BASE}/projects?status=pending').json()['count'] == 2
    assert client.get(f'{BASE}/projects?status=bogus').status_code == 400
    assert client.get(f'{BASE}/projects?page=0').status_code == 400
    assert client.get(f'{BASE}/projects?page_size=101').status_code == 400
    assert client.get(f'{BASE}/projects').json()['results'][0]['id'] == own.pk + 1
    assert client.get(f'{BASE}/projects/{own.pk}').json()['project']['id'] == own.pk
    assert client.post(f'{BASE}/projects', {}, format='json', HTTP_IDEMPOTENCY_KEY='x').status_code == 400


def test_overview_scope_and_start_validation(actor):
    org, user, client = actor
    project = Project.objects.create(title='Overview', organization=org, created_by=user)
    other = Project.objects.create(title='Other', organization=Organization.objects.create(title='Other org'))
    Task.objects.create(project=other, data={})
    overview = client.get(f'{BASE}/overview').json()
    assert overview['project_count'] == 1
    assert overview['active_project_count'] == 0
    assert overview['task_count'] == 0
    assert overview['completion_rate'] is None
    assert overview['storage']['bytes'] == 0
    assert overview['storage']['file_count'] == 0
    assert overview['storage']['as_of'] is not None
    assert overview['storage']['coverage'] == 'managed_only'
    assert overview['timezone'] == 'UTC'
    start = f'{BASE}/projects/{project.pk}/workbench/start'
    foreign_task = Task.objects.create(project=other, data={})
    assert client.post(start, {'task_id': foreign_task.pk}, format='json').status_code == 404
    assert client.post(start, {'view_id': 999}, format='json').status_code == 404
    assert client.post(start, {'unknown': 1}, format='json').status_code == 400
    assert client.post(start, {}, format='json').status_code == 200
    assert client.get(f'{BASE}/overview').json()['active_project_count'] == 1


def test_recent_projects_sort_by_latest_activity_not_creation(actor):
    from data_import.models import FileUpload
    from django.utils import timezone
    from tasks.models import Task

    org, user, client = actor
    first = Project.objects.create(title='Older project', organization=org, created_by=user)
    second = Project.objects.create(title='Newer project', organization=org, created_by=user)
    task = Task.objects.create(project=first, data={})
    Task.objects.filter(pk=task.pk).update(created_at=timezone.now() - timedelta(days=2))
    FileUpload.objects.create(project=first, user=user, file='upload-not-imported.json')
    recent = client.get(f'{BASE}/overview').json()['recent_projects']
    assert [item['id'] for item in recent[:2]] == [first.pk, second.pk]


def test_clear_latch_command_releases_only_terminal_jobs(actor):
    from django.core.management import CommandError, call_command

    org, user, client = actor
    project = Project.objects.create(title='Recovery', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    Prediction.objects.create(project=project, task=task, result=[])
    accepted = purge(client, project, 'predictions')
    assert accepted.status_code == 202, accepted.content
    job = Job.objects.get(pk=accepted.json()['id'])
    with pytest.raises(CommandError):
        call_command('mzs_clear_maintenance_gate', organization=org.pk, project=project.pk)
    with patch('mzs.project_ops.maintenance._delete', side_effect=RuntimeError('boom')):
        execute(job.pk, job.generation, job.deployment_epoch)
    call_command('mzs_clear_maintenance_gate', organization=org.pk, project=project.pk)
    assert ProjectProfile.objects.get(project=project).maintenance_state == ''


def test_create_policy_shape_and_disabled_state(actor):
    org, user, client = actor
    config = '<View><Text name="text" value="$text"/></View>'
    created = client.post(
        f'{BASE}/projects',
        {'title': 'Policy', 'label_config': config, 'prelabel': {'enabled': False, 'trigger': 'on_open'}},
        format='json',
        HTTP_IDEMPOTENCY_KEY='policy',
    )
    assert created.status_code == 201, created.content
    policy = created.json()['prelabel_policy']
    assert policy == {
        'enabled': False,
        'trigger': 'on_open',
        'display_threshold': 0.35,
        'auto_accept': False,
        'accept_threshold': 1.0,
        'version': 1,
    }
    assert PrelabelPolicy.objects.get(project_id=created.json()['project']['id']).enabled is False
    rejected = client.post(
        f'{BASE}/projects',
        {'title': 'Policy 2', 'label_config': config, 'prelabel': {'enabled': False, 'model_id': 3}},
        format='json',
        HTTP_IDEMPOTENCY_KEY='policy-2',
    )
    assert rejected.status_code == 400
    thresholds = client.post(
        f'{BASE}/projects',
        {
            'title': 'Policy 3',
            'label_config': config,
            'prelabel': {'enabled': False, 'display_threshold': 0.9, 'accept_threshold': 0.1},
        },
        format='json',
        HTTP_IDEMPOTENCY_KEY='policy-3',
    )
    assert thresholds.status_code == 400
    assert not Project.objects.filter(title='Policy 2').exists()


def preview(client, project, kind):
    response = client.post(f'{BASE}/projects/{project.pk}/purge-preview', {'kind': kind}, format='json')
    assert response.status_code == 200, response.content
    return response.json()


def submit(client, project, ticket, key, version):
    return client.post(
        f'{BASE}/projects/{project.pk}/purges',
        {'confirm_token': ticket['confirm_token'], 'project_name': project.title},
        format='json',
        HTTP_IDEMPOTENCY_KEY=key,
        HTTP_IF_MATCH=version,
    )


@pytest.mark.parametrize('kind', ['tasks', 'annotations', 'predictions'])
def test_preview_freezes_the_exact_scope_and_acceptance_queues_it(actor, kind):
    from mzs.project_ops.maintenance import purge_scope

    org, user, client = actor
    project = Project.objects.create(title=f'Scope {kind}', organization=org, created_by=user)
    purged = [Task.objects.create(project=project, data={}) for _ in range(2)]
    kept = Task.objects.create(project=project, data={})
    for task in purged:
        Annotation.objects.create(project=project, task=task, result=[])
        Prediction.objects.create(project=project, task=task, result=[])
    ticket = preview(client, project, kind)
    affected = purged + ([kept] if kind == 'tasks' else [])
    expected = {'tasks': len(affected), 'annotations': 2, 'predictions': 2, 'drafts': 0}
    assert ticket['counts'] == {kind: expected[kind]}
    confirmation = PurgeConfirmation.objects.get()
    scope = purge_scope(project.pk, kind)
    assert confirmation.scope_digest == scope['digest']
    assert sorted(scope['items']) == sorted(task.pk for task in affected)
    assert scope['children'] == expected
    assert (confirmation.project_version, confirmation.counts) == (1, {kind: expected[kind]})
    accepted = submit(client, project, ticket, 'k', '"1"')
    assert accepted.status_code == 202, accepted.content
    job = Job.objects.get(pk=accepted.json()['id'])
    assert sorted(job.items.values_list('task_id', flat=True)) == sorted(task.pk for task in affected)
    assert job.config_snapshot['scope_digest'] == scope['digest']
    assert job.config_snapshot['children'] == scope['children']
    # Only the previewed scope is queued; acceptance itself deletes nothing.
    assert job.total == len(affected)
    assert (kept.pk in job.items.values_list('task_id', flat=True)) is (kind == 'tasks')
    assert Task.objects.filter(project=project).count() == 3
    audit = AccessAudit.objects.get(action='project.purge.accept')
    assert audit.before == {kind: expected[kind]}


@pytest.mark.parametrize('kind', ['tasks', 'annotations', 'predictions'])
@pytest.mark.parametrize('change', ['import', 'annotate', 'predict', 'draft', 'swap'])
def test_scope_changed_after_preview_is_rejected_even_with_a_fresh_version(actor, kind, change):
    from tasks.models import AnnotationDraft

    org, user, client = actor
    project = Project.objects.create(title=f'Stale {kind} {change}', organization=org, created_by=user)
    tasks = [Task.objects.create(project=project, data={}) for _ in range(2)]
    for task in tasks:
        Annotation.objects.create(project=project, task=task, result=[])
        Prediction.objects.create(project=project, task=task, result=[])
    ticket = preview(client, project, kind)
    # None of these writes bump ProjectProfile.version, so the version comparison alone cannot see them.
    if change == 'import':
        Task.objects.create(project=project, data={})
    elif change == 'annotate':
        Annotation.objects.create(project=project, task=tasks[0], result=[])
    elif change == 'predict':
        Prediction.objects.create(project=project, task=tasks[0], result=[])
    elif change == 'draft':
        # Drafts never touch Task.updated_at; only the child scope sees them.
        AnnotationDraft.objects.create(task=tasks[0], user=user, result=[])
    else:
        # Same counts as the preview, different scope: one row removed and one added elsewhere.
        Annotation.objects.filter(task=tasks[0]).delete()
        Annotation.objects.create(project=project, task=Task.objects.create(project=project, data={}), result=[])
    assert ProjectProfile.objects.get(project=project).version == 1
    rejected = submit(client, project, ticket, 'k', '"1"')
    # An import only widens the tasks purge; annotations and predictions of the confirmed tasks are unchanged.
    if change == 'import' and kind != 'tasks':
        assert rejected.status_code == 202, rejected.content
        assert Job.objects.get(pk=rejected.json()['id']).total == 2
        return
    assert rejected.status_code == 409, rejected.content
    assert rejected.json()['error']['code'] == 'PURGE_CONFIRMATION_INVALID'
    assert not Job.objects.exists()
    confirmation = PurgeConfirmation.objects.get()
    assert confirmation.consumed_at is None
    assert Task.objects.filter(project=project).count() >= 2
    fresh = preview(client, project, kind)
    accepted = submit(client, project, fresh, 'k2', '"1"')
    assert accepted.status_code == 202, accepted.content


def test_confirmation_bound_to_an_older_version_is_rejected_with_a_current_if_match(actor):
    org, user, client = actor
    project = Project.objects.create(title='Old token', organization=org, created_by=user)
    Task.objects.create(project=project, data={})
    ticket = preview(client, project, 'tasks')
    # Workbench start bumps the project version without changing the purge scope.
    assert client.post(f'{BASE}/projects/{project.pk}/workbench/start', {}, format='json').status_code == 200
    assert ProjectProfile.objects.get(project=project).version == 2
    rejected = submit(client, project, ticket, 'k', '"2"')
    assert rejected.status_code == 409, rejected.content
    assert rejected.json()['error']['code'] == 'PURGE_CONFIRMATION_INVALID'
    assert not Job.objects.exists()
    assert PurgeConfirmation.objects.get().consumed_at is None
    stale_if_match = submit(client, project, ticket, 'k3', '"1"')
    assert stale_if_match.json()['error']['code'] == 'VERSION_CONFLICT'
    accepted = submit(client, project, preview(client, project, 'tasks'), 'k4', '"2"')
    assert accepted.status_code == 202, accepted.content
    assert Job.objects.get(pk=accepted.json()['id']).total == 1


def test_confirmation_without_a_digest_fails_closed(actor):
    org, user, client = actor
    project = Project.objects.create(title='Legacy token', organization=org, created_by=user)
    Task.objects.create(project=project, data={})
    ticket = preview(client, project, 'tasks')
    PurgeConfirmation.objects.update(scope_digest='')
    rejected = submit(client, project, ticket, 'k', '"1"')
    assert (rejected.status_code, rejected.json()['error']['code']) == (409, 'PURGE_CONFIRMATION_INVALID')
    assert not Job.objects.exists()
