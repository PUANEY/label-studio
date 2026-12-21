"""Real HTTP entry points serialize with prelabel publication on PostgreSQL."""

import pytest
from django.db import connection, transaction
from mzs.prelabel.models import PrelabelOutput
from mzs.prelabel.test_prelabel import actor, image_task, inference  # noqa: F401
from mzs.prelabel.test_prelabel_auto_accept_pg import Paused, Worker, accepting, human, job_over, wait_until
from rest_framework.test import APIClient
from tasks.models import Task, TaskLock

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='row-lock interleavings need PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]


def editor_waiting():
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_stat_clear_snapshot()')
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock')"
        )
        return cursor.fetchone()[0]


@pytest.mark.parametrize('entry', ['get', 'workbench', 'draft', 'submit'])
def test_human_entry_serializes_with_prelabel_publication(actor, inference, monkeypatch, entry):  # noqa: F811
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    job = job_over(client, project, 'entry', scope='all')
    paused = Paused()

    def enter():
        editor = APIClient()
        editor.force_authenticate(user)
        with transaction.atomic():
            if entry == 'get':
                response = editor.get(f'/api/tasks/{task.pk}/')
            elif entry == 'workbench':
                response = editor.post(f'/api/mzs/v1/projects/{project.pk}/workbench/start', {'task_id': task.pk})
            elif entry == 'draft':
                response = editor.post(f'/api/tasks/{task.pk}/drafts', {'result': []}, format='json')
            else:
                response = editor.post(f'/api/tasks/{task.pk}/annotations/', {'result': []}, format='json')
            assert response.status_code in (200, 201), response.content
            paused.arrive()

    join_human = human(enter)
    worker = Worker(job)
    try:
        paused.wait_reached()
        worker.start(monkeypatch)
        wait_until(editor_waiting, 'publication did not wait for the editor transaction')
    finally:
        paused.let_go()
        join_human()
    worker.join()

    if entry in ('get', 'workbench'):
        assert TaskLock.objects.filter(task=task, user=user).exists()
    assert PrelabelOutput.objects.get(task=task).annotation_id is None


@pytest.mark.parametrize('entry', ['draft', 'submit'])
def test_human_entry_locks_task_before_serializer_save(actor, monkeypatch, entry):  # noqa: F811
    org, user, _, _, _ = actor
    task = image_task(accepting(org, user), user)
    from tasks import api

    serializer = api.AnnotationDraftSerializer if entry == 'draft' else api.AnnotationSerializer
    save = serializer.save
    reached_save = []

    def save_after_lock(*args, **kwargs):
        reached_save.append(True)
        return save(*args, **kwargs)

    monkeypatch.setattr(serializer, 'save', save_after_lock)

    def enter():
        editor = APIClient()
        editor.force_authenticate(user)
        path = 'drafts' if entry == 'draft' else 'annotations/'
        response = editor.post(f'/api/tasks/{task.pk}/{path}', {'result': []}, format='json')
        assert response.status_code == 201, response.content

    with transaction.atomic():
        Task.objects.select_for_update().get(pk=task.pk)
        join_human = human(enter)
        wait_until(editor_waiting, 'the editor did not wait for the task lock')
        assert not reached_save
    join_human()
