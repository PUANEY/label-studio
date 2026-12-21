"""PostgreSQL interleaving regression for automatic acceptance (architecture §5.4).

The worker publishes a prediction and its accepted annotation while holding ``Organization → project
latch → Task row``. Human and operations writes are interleaved with that publication on real row
locks, each in its own connection:

* ``next``/enter (task row + ``TaskLock`` in one transaction), a draft save and an annotation submit
  that are **in flight** when the worker reaches the task: the worker waits for them and then yields;
* the same three writes started **while the worker holds the task row**: they wait for the short
  publication and then succeed, with no deadlock and no conflict error;
* a maintenance latch or a cancellation that lands before the publication: nothing is written;
* the same two landing after it: the published result stays and the run converges at its checkpoint;
* a duplicate delivery of one item: one annotation, never two.

They need ``select_for_update`` and concurrent connections, so they only run on PostgreSQL::

    DJANGO_DB=postgresql POSTGRE_HOST=127.0.0.1 POSTGRE_USER=... POSTGRE_PASSWORD=... \\
        POSTGRE_NAME=<isolated db> pytest label_studio/mzs/prelabel/test_prelabel_auto_accept_pg.py
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.db import connection, transaction
from django.utils import timezone
from mzs.jobs.models import Job
from mzs.jobs.worker import claim, execute
from mzs.model_registry.models import Health, ModelEndpoint, ProjectModelBinding
from mzs.prelabel import handler
from mzs.prelabel.models import PrelabelAnnotationAuthor, PrelabelOutput
from mzs.prelabel.test_prelabel import actor, bound_project, inference, region, submit  # noqa: F401
from mzs.prelabel.test_prelabel_auto_accept import image_task  # noqa: F401
from mzs.project_ops.models import PrelabelPolicy, ProjectProfile
from organizations.models import Organization
from projects.models import Project
from tasks.models import Annotation, AnnotationDraft, Prediction, Task, TaskLock

pytestmark = [
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='row-lock interleavings need PostgreSQL'),
    pytest.mark.django_db(transaction=True),
]

TIMEOUT = 20  # seconds: every wait is bounded so a lost signal fails instead of hanging


def accepting(org, user):
    """A bound project whose policy accepts predictions scored at or above 0.8, and a job over its tasks."""
    project = bound_project(org, user)
    PrelabelPolicy.objects.filter(project=project).update(auto_accept=True, accept_threshold=0.8)
    return project


def job_over(client, project, key, **body):
    return Job.objects.get(pk=submit(client, project, {'policy_version': 1, **body}, key=key).json()['id'])


def later():
    return timezone.now() + timedelta(hours=1)


def lock_waiters():
    """Backends of this test database that are waiting for a lock (``pg_locks`` rows not granted)."""
    with connection.cursor() as cursor:
        cursor.execute('SELECT count(*) FROM pg_locks WHERE NOT granted AND pid <> pg_backend_pid()')
        return cursor.fetchone()[0]


def wait_until(condition, message):
    """Poll ``condition`` for up to ``TIMEOUT`` seconds; a lost race fails loudly instead of hanging."""
    import time

    deadline = time.monotonic() + TIMEOUT
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError(message)


class Paused:
    """Gate a thread at a chosen point of the interleaving."""

    def __init__(self):
        self.reached = threading.Event()
        self.release = threading.Event()

    def arrive(self):
        self.reached.set()
        assert self.release.wait(TIMEOUT), 'the paused thread was never released'

    def wait_reached(self):
        assert self.reached.wait(TIMEOUT), 'the other thread never reached the interleaving point'

    def let_go(self):
        self.release.set()


def test_concurrent_first_use_provisions_one_annotation_author(actor):
    org, *_ = actor
    first_has_author = Paused()
    second_started = threading.Event()

    def first():
        try:
            with transaction.atomic():
                author = handler.service_identity(org.pk)
                first_has_author.arrive()
                return author.pk
        finally:
            connection.close()

    def second():
        try:
            second_started.set()
            return handler.service_identity(org.pk).pk
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        producer = pool.submit(first)
        try:
            first_has_author.wait_reached()
            duplicate = pool.submit(second)
            assert second_started.wait(TIMEOUT)
            wait_until(lock_waiters, 'the second provisioner must wait for the organization lock')
        finally:
            first_has_author.let_go()
        author_id = producer.result(timeout=TIMEOUT)
        assert duplicate.result(timeout=TIMEOUT) == author_id
    assert list(PrelabelAnnotationAuthor.objects.filter(organization=org).values_list('user_id', flat=True)) == [
        author_id
    ]


class Worker:
    """The job execution in its own thread, paused at its first publication.

    ``handler.acceptance`` runs with the organization, the project latch and the task row locked and
    before anything is written, which is exactly where a concurrent human write must be observed.
    """

    def __init__(self, job, pause_at=None):
        self.job = job
        self.pause = pause_at
        self.result = {}

    def start(self, monkeypatch):
        if self.pause is not None:
            real = handler.acceptance
            paused = self.pause
            arrived = []

            def acceptance(run, outcome, task_id):
                if not arrived:  # only the first publication is held open
                    arrived.append(True)
                    paused.arrive()
                return real(run, outcome, task_id)

            monkeypatch.setattr(handler, 'acceptance', acceptance)
        worker = self

        def target():
            job = worker.job
            try:
                execute(str(job.pk), job.generation, job.deployment_epoch)
            except BaseException as exc:  # noqa: BLE001 - surfaced to the test, never swallowed
                worker.result['error'] = exc
            finally:
                connection.close()

        worker.thread = threading.Thread(target=target, daemon=True)
        worker.thread.start()
        return worker

    def join(self):
        self.thread.join(TIMEOUT * 2)
        assert not self.thread.is_alive(), 'the worker thread did not finish'
        assert 'error' not in self.result, f'the worker raised {self.result.get("error")!r}'


def human(target):
    """Run a human or operations write in its own connection and report what it returned or raised."""
    result = {}

    def runner():
        try:
            result['value'] = target()
        except BaseException as exc:  # noqa: BLE001
            result['error'] = exc
        finally:
            connection.close()

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()

    def join():
        thread.join(TIMEOUT * 2)
        assert not thread.is_alive(), 'the human write never finished: it deadlocked or was never released'
        assert 'error' not in result, f'the human write failed with {result.get("error")!r}'
        return result['value']

    return join


ENTER = {
    # get_next_task(): the task row and the TaskLock are taken in the same transaction (skip_locked
    # aside, which is what makes ``next`` skip a task the worker holds).
    'lock': lambda task, user: task.set_lock(user),
    'draft': lambda task, user: AnnotationDraft.objects.create(task=task, user=user, result=[]),
    'submit': lambda task, user: Annotation.objects.create(
        task=task, project=task.project, completed_by=user, result=[region()]
    ),
}


@pytest.mark.parametrize('action', ['lock', 'draft', 'submit'])
def test_human_write_in_flight_makes_the_worker_wait_and_yield(actor, inference, monkeypatch, image_task, action):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    # The "all" scope keeps refreshing predictions of labelled tasks too (AC-06-08); the default
    # scope would instead skip a task that became labelled as NO_LONGER_ELIGIBLE.
    job = job_over(client, project, 'run', scope='all')
    paused = Paused()
    write = ENTER[action]

    def human_write():
        with transaction.atomic():
            Task.objects.select_for_update().get(pk=task.pk)
            write(task, user)
            paused.arrive()  # the human row exists but is not committed yet

    join_human = human(human_write)
    paused.wait_reached()
    worker = Worker(job).start(monkeypatch)
    # The worker cannot lock the task row while the human transaction holds it, so nothing is written.
    wait_until(lambda: lock_waiters() == 1, 'the worker did not wait for the human transaction')
    assert not Annotation.objects.exists() and not PrelabelOutput.objects.filter(task=task).exists()
    paused.let_go()
    join_human()
    worker.join()

    job.refresh_from_db()
    assert job.state == 'succeeded', job.error_code
    assert PrelabelOutput.objects.get(task=task).annotation_id is None, 'the human got there first'
    human_annotations = Annotation.objects.filter(task=task).count()
    assert human_annotations == (1 if action == 'submit' else 0), 'only the human annotation exists'
    if action == 'lock':
        assert TaskLock.objects.filter(task=task, user=user).exists()
    if action == 'draft':
        assert AnnotationDraft.objects.filter(task=task, user=user).exists()


def test_default_scope_skips_a_task_a_human_labelled_while_the_job_waited(actor, inference, image_task):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    job = job_over(client, project, 'run')
    Annotation.objects.create(task=task, project=project, completed_by=user, result=[region()])
    execute(str(job.pk), job.generation, job.deployment_epoch)

    job.refresh_from_db()
    assert (job.skipped, job.succeeded, job.failed) == (1, 0, 0), 'the item is skipped, never processed'
    assert job.items.get(task_id=task.pk).terminal_reason == 'NO_LONGER_ELIGIBLE'
    assert not PrelabelOutput.objects.filter(task=task).exists() and Annotation.objects.count() == 1


@pytest.mark.parametrize('action', ['lock', 'draft', 'submit'])
def test_human_write_during_the_publication_waits_and_then_succeeds(actor, inference, monkeypatch, image_task, action):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    job = job_over(client, project, 'run')
    paused = Paused()
    worker = Worker(job, pause_at=paused).start(monkeypatch)
    paused.wait_reached()  # the worker holds the organization, the latch and the task row

    join_human = human(lambda: ENTER[action](task, user))
    wait_until(lambda: lock_waiters() == 1, 'the human write did not wait for the publication')
    assert not Annotation.objects.exists(), 'nothing is visible before the publication commits'
    paused.let_go()
    worker.join()
    join_human()  # no deadlock: the publication ended and the human write went through

    job.refresh_from_db()
    assert job.state == 'succeeded', job.error_code
    accepted = Annotation.objects.get(task=task, completed_by__email=f'ai-prelabel+{org.pk}@mzs.invalid')
    assert PrelabelOutput.objects.get(task=task).annotation_id == accepted.id
    if action == 'submit':
        # The human who submitted after the acceptance still owns their own result.
        assert Annotation.objects.filter(task=task, completed_by=user).count() == 1
        assert Annotation.objects.filter(task=task).count() == 2
    else:
        assert Annotation.objects.filter(task=task).count() == 1
        if action == 'lock':
            assert TaskLock.objects.filter(task=task, user=user).exists()
        if action == 'draft':
            assert AnnotationDraft.objects.filter(task=task, user=user).exists()


def take_latch(org, project, paused=None):
    """What the purge acceptance does: under the organization lock, take the project latch."""

    def begin():
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=org.pk)
            ProjectProfile.objects.get_or_create(project=project)
            profile = ProjectProfile.objects.select_for_update().get(project=project)
            if paused is not None:
                paused.arrive()
            profile.maintenance_state = 'queued'
            profile.save(update_fields=['maintenance_state'])

    return begin


def test_maintenance_latch_taken_first_stops_the_publication(actor, inference, image_task):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    job = job_over(client, project, 'run')
    paused = Paused()
    join_maintenance = human(take_latch(org, project, paused))
    paused.wait_reached()  # the latch is taken but not committed yet
    worker = Worker(job).start(None)
    wait_until(lambda: lock_waiters() == 1, 'the worker did not wait for the organization lock')
    paused.let_go()
    join_maintenance()
    worker.join()

    job.refresh_from_db()
    assert (job.state, job.error_code) == ('failed', 'MAINTENANCE_LOCKED')
    assert not PrelabelOutput.objects.filter(task=task).exists() and not Annotation.objects.exists(), (
        'the item that met the latch was rolled back whole'
    )
    assert ProjectProfile.objects.get(project=project).maintenance_state == 'queued'


def test_maintenance_latch_after_a_publication_keeps_it_and_converges(actor, inference, monkeypatch, image_task):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    first = image_task(project, user, name='first.png')
    second = image_task(project, user, name='second.png')
    job = job_over(client, project, 'run')
    paused = Paused()
    worker = Worker(job, pause_at=paused).start(monkeypatch)
    paused.wait_reached()  # the worker holds the organization lock with the first item accepted
    join_maintenance = human(take_latch(org, project))
    wait_until(lambda: lock_waiters() == 1, 'maintenance did not wait for the organization lock')
    paused.let_go()
    # The latch is taken once that publication commits. The second item is then published only if
    # the worker reached the organization lock first; either way it is all-or-nothing.
    worker.join()
    join_maintenance()

    job.refresh_from_db()
    assert Annotation.objects.filter(task=first).count() == 1, 'the first publication always wins its lock'
    accepted = Annotation.objects.filter(project=project).count()
    assert accepted in (1, 2), 'the second item is published completely or not at all'
    assert job.state == ('succeeded' if accepted == 2 else 'failed')
    if accepted == 1:
        assert job.error_code == 'MAINTENANCE_LOCKED'
        assert not PrelabelOutput.objects.filter(task=second).exists()
    for output in PrelabelOutput.objects.filter(project=project):
        task = Task.objects.get(pk=output.task_id)
        annotation = Annotation.objects.get(pk=output.annotation_id)
        assert annotation.parent_prediction_id == output.prediction_id and task.is_labeled
    assert ProjectProfile.objects.get(project=project).maintenance_state == 'queued'


def cancel(client, job):
    """The cancel action as a client sends it: ``If-Match`` is the version the client last saw."""
    return client.post(
        f'/api/mzs/v1/jobs/{job.pk}/actions',
        {'action': 'cancel'},
        format='json',
        HTTP_IF_MATCH=f'"{Job.objects.get(pk=job.pk).version}"',
    )


def test_cancel_before_the_publication_discards_the_inferred_result(actor, inference, monkeypatch, image_task):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    job = job_over(client, project, 'run')
    infer = handler._infer
    paused = Paused()

    def infer_then_pause(*args, **kwargs):
        result = infer(*args, **kwargs)
        paused.arrive()  # inference is done, the publication has not started
        return result

    monkeypatch.setattr(handler, '_infer', infer_then_pause)
    worker = Worker(job).start(monkeypatch)
    paused.wait_reached()

    def cancel_while_inferring():
        response = cancel(client, job)
        assert response.status_code == 200, response.content

    join_cancel = human(cancel_while_inferring)
    join_cancel()  # committed before the worker reaches the fence
    paused.let_go()
    worker.join()

    job.refresh_from_db()
    assert job.state == 'canceled'
    assert not PrelabelOutput.objects.filter(task=task).exists() and not Annotation.objects.exists(), (
        'a result whose lease was canceled between inference and publication is never written'
    )


@pytest.mark.parametrize(
    ('change', 'error_code'),
    [
        ('policy', 'PRELABEL_DISABLED'),
        ('unbind', 'PRELABEL_UNAVAILABLE'),
        ('health', 'MODEL_UNAVAILABLE'),
        ('template', 'INCOMPATIBLE_CONFIG'),
    ],
)
def test_in_flight_configuration_change_discards_prediction(actor, inference, monkeypatch, image_task, change, error_code):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    job = job_over(client, project, 'stale')
    predict = handler.predict
    paused = Paused()

    def predict_then_pause(*args, **kwargs):
        payload = predict(*args, **kwargs)
        paused.arrive()
        return payload

    monkeypatch.setattr(handler, 'predict', predict_then_pause)
    worker = Worker(job).start(monkeypatch)
    try:
        paused.wait_reached()
        if change == 'policy':
            PrelabelPolicy.objects.filter(project=project).update(enabled=False)
        elif change == 'unbind':
            ProjectModelBinding.objects.filter(project=project).delete()
        elif change == 'health':
            endpoint_id = ProjectModelBinding.objects.get(project=project).model_endpoint_id
            ModelEndpoint.objects.filter(pk=endpoint_id).update(health_status=Health.UNKNOWN)
        else:
            Project.objects.filter(pk=project.pk).update(label_config=project.label_config + '\n')
    finally:
        paused.let_go()
        worker.join()

    job.refresh_from_db()
    assert job.error_code == error_code
    assert not Prediction.objects.filter(task=task).exists()
    assert not Annotation.objects.filter(task=task).exists()
    assert not PrelabelOutput.objects.filter(task=task).exists()


def test_cancel_queued_behind_a_publication_waits_and_sees_the_moved_version(actor, inference, monkeypatch, image_task):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    job = job_over(client, project, 'run')
    paused = Paused()
    worker = Worker(job, pause_at=paused).start(monkeypatch)
    paused.wait_reached()  # the worker holds the organization lock inside the publication

    def cancel_with_the_version_seen_before():
        response = cancel(client, job)
        assert response.status_code == 409, response.content
        assert response.json()['error']['code'] == 'VERSION_CONFLICT'

    join_cancel = human(cancel_with_the_version_seen_before)
    wait_until(lambda: lock_waiters() == 1, 'the cancellation did not wait for the organization lock')
    paused.let_go()
    worker.join()
    join_cancel()  # the publication committed first: no deadlock, and the client's version is stale

    job.refresh_from_db()
    assert job.state == 'succeeded', 'with nothing left to cancel the run completes'
    assert Annotation.objects.filter(task=task).count() == 1, 'the publication that won is kept'


def test_cancel_between_publications_keeps_the_published_item_and_converges(actor, inference, monkeypatch, image_task):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    first = image_task(project, user, name='first.png')
    second = image_task(project, user, name='second.png')
    job = job_over(client, project, 'run')
    paused = Paused()
    publish_item = handler._publish
    arrived = []

    def publish_then_pause(lease, run, task_id, outcome, **kwargs):
        result = publish_item(lease, run, task_id, outcome, **kwargs)
        if not arrived:  # the first item is committed; the next publication has not taken a lock yet
            arrived.append(True)
            paused.arrive()
        return result

    monkeypatch.setattr(handler, '_publish', publish_then_pause)
    worker = Worker(job).start(monkeypatch)
    paused.wait_reached()

    def cancel_with_a_fresh_version():
        response = cancel(client, job)
        assert response.status_code == 200, response.content

    join_cancel = human(cancel_with_a_fresh_version)
    join_cancel()  # committed between the two publications, holding no lock the worker needs
    paused.let_go()
    worker.join()

    job.refresh_from_db()
    assert job.state == 'canceled'
    assert Annotation.objects.filter(task=first).count() == 1, 'the published item is not rolled back'
    assert not PrelabelOutput.objects.filter(task=second).exists(), 'the fence rolled the next publication back'
    assert job.items.get(task_id=second.pk).terminal_reason == 'CANCELED_BY_REQUEST'


def test_duplicate_delivery_of_one_item_accepts_once(actor, inference, image_task):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    job = job_over(client, project, 'run')
    lease = claim(str(job.pk), job.generation, job.deployment_epoch)
    assert lease is not None, 'the job is claimed once: its lease is live and its item still pending'

    def deliver():
        try:
            handler.run(lease)  # two workers holding the same lease publish the same item at once
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in [pool.submit(deliver) for _ in range(2)]:
            future.result(TIMEOUT)  # a deadlock or a lost fence would surface here

    job.refresh_from_db()
    assert job.state == 'running' and job.items.get(task_id=task.pk).state == 'succeeded'
    assert Annotation.objects.filter(task=task).count() == 1, 'a task is never accepted twice'
    assert Prediction.objects.filter(task=task).count() == 1, 'the losing publication is rolled back whole'
    assert PrelabelOutput.objects.get(task=task).annotation_id == Annotation.objects.get(task=task).id
