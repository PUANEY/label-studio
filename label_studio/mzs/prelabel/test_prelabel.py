"""B4 prelabeling: scopes, API, worker publication, fences, safe media, on_open and import_sync hooks."""

import base64
import json
import os
from unittest.mock import patch

import pytest
import requests
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import override_settings
from mzs.access.models import MemberAccess, Role
from mzs.access.services import seed_organization
from mzs.jobs.models import Job, JobItem, State
from mzs.jobs.worker import execute
from mzs.model_registry import outbound
from mzs.model_registry.compatibility import config_digest
from mzs.model_registry.models import ModelEndpoint, ProjectModelBinding
from mzs.model_registry.services import capabilities_digest
from mzs.prelabel import hooks
from mzs.prelabel.handler import auto_accept_supported
from mzs.prelabel.media import InputError, inline_image
from mzs.prelabel.models import PrelabelOutput
from mzs.project_ops.models import PrelabelPolicy, ProjectProfile
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.test import APIClient
from tasks.models import Annotation, Prediction, Task

pytestmark = pytest.mark.django_db
BASE = '/api/mzs/v1'
ORIGIN = 'http://inference.test:8090'
IMAGE_CONFIG = (
    '<View><Image name="image" value="$image"/>'
    '<RectangleLabels name="bboxes" toName="image">'
    '<Label value="red"/><Label value="green"/><Label value="blue"/></RectangleLabels></View>'
)
LABEL_MAP = {'red': 'red', 'green': 'green', 'blue': 'blue'}
CAPABILITIES = {'modalities': ['image'], 'control_types': ['RectangleLabels'], 'modes': ['batch', 'interactive']}
PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='
)
JPEG = b'\xff\xd8\xff\xe0' + b'\x00' * 32


def region(label='red', score=0.9):
    return {
        'id': 'a1b2c3d4e5',
        'from_name': 'bboxes',
        'to_name': 'image',
        'type': 'rectanglelabels',
        'original_width': 64,
        'original_height': 64,
        'image_rotation': 0,
        'value': {'x': 0.0, 'y': 0.0, 'width': 100.0, 'height': 100.0, 'rotation': 0, 'rectanglelabels': [label]},
        'score': score,
    }


class FakeResponse:
    def __init__(self, status=200, body=b'{}', headers=None):
        self.status_code = status
        self.body = body
        self.headers = headers or {}

    def iter_content(self, chunk_size=4096):
        yield self.body

    def close(self):
        pass


class FakeInference:
    """In-process stand-in for the I1 ``POST /v1/predict`` contract (native_v1)."""

    def __init__(self):
        self.calls = []
        self.mode = 'ok'
        self.version = '1.0.0'
        self.label = 'red'
        self.faults = {}
        self.scores = {}  # task ID -> item and region score (None: the model declares no score at all)

    def mount(self, prefix, adapter):
        pass

    def close(self):
        pass

    def request(self, method, url, headers=None, data=None, timeout=None, allow_redirects=None, stream=None):
        assert allow_redirects is False and stream is True and timeout
        assert url == f'{ORIGIN}/v1/predict'
        assert headers.get('Authorization') == 'Bearer s3cr3t-value', (
            'credential must come from the approved env secret'
        )
        payload = json.loads(data)
        self.calls.append(payload)
        if self.mode == 'timeout':
            raise requests.Timeout()
        if self.mode == 'redirect':
            return FakeResponse(302, b'', {'Location': 'http://elsewhere.test/v1/predict'})
        if self.mode == 'unavailable':
            return FakeResponse(503, b'{"status":"starting"}')
        if payload['model_version'] != self.version:
            return FakeResponse(409, b'{"error":{"code":"MODEL_REVISION_CHANGED","message":"x","request_id":"r"}}')
        labels = set(payload['label_schema']['output_controls'][0]['labels'])
        if any(value not in labels for value in payload['label_map'].values()):
            return FakeResponse(422, b'{"error":{"code":"INCOMPATIBLE_CONFIG","message":"x","request_id":"r"}}')
        items = []
        for item in payload['items']:
            fault = self.faults.get(item['task_id'])
            if fault:
                items.append({'task_id': item['task_id'], 'status': 'error', 'error_code': fault, 'result': []})
            elif self.mode == 'no_result':
                items.append({'task_id': item['task_id'], 'status': 'no_result', 'result': []})
            else:
                score = self.scores.get(item['task_id'], 0.9)
                entry = region(self.label, 0.9)
                answer = {'task_id': item['task_id'], 'status': 'ok', 'result': [entry]}
                if score is None:
                    entry.pop('score')  # the model declares no score at all: not comparable
                else:
                    entry['score'] = 0.1 if self.mode == 'below_threshold' else score
                    answer['score'] = score
                items.append(answer)
        if self.mode == 'misaligned':
            items = items[::-1]
        if self.mode == 'echo':
            items[0]['task_id'] += 1000
        body = {
            'request_id': 'wrong' if self.mode == 'wrong_request' else payload['request_id'],
            'model_version': payload['model_version'],
            'mapping_version': payload['mapping_version'],
            'items': items,
            'timings_ms': {},
        }
        return FakeResponse(200, json.dumps(body).encode())


@pytest.fixture
def inference(monkeypatch):
    fake = FakeInference()
    monkeypatch.setattr(outbound, '_session', lambda: fake)
    return fake


@pytest.fixture
def actor(settings, monkeypatch, tmp_path):
    settings.MZS_ACCESS_ENFORCED = True
    settings.MZS_MODEL_ALLOWED_ORIGINS = [ORIGIN]
    settings.MZS_MODEL_CREDENTIAL_ENV = ['MZS_TEST_INFERENCE_TOKEN']
    settings.MEDIA_ROOT = str(tmp_path / 'media')
    monkeypatch.setenv('MZS_TEST_INFERENCE_TOKEN', 's3cr3t-value')
    org = Organization.objects.create(title='B4 prelabel')
    user = get_user_model().objects.create_user(email='prelabel@example.test', active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    seed_organization(org.pk)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='admin'))
    client = APIClient()
    client.force_authenticate(user)
    return org, user, member, client, access


def bound_project(org, user, *, trigger='manual', enabled=True, title='Detection'):
    project = Project.objects.create(title=title, organization=org, created_by=user, label_config=IMAGE_CONFIG)
    endpoint = ModelEndpoint.objects.create(
        organization=org,
        name=f'Detector {title}',
        endpoint=f'{ORIGIN}/',
        adapter='native_v1',
        model_key='synth-det',
        credential_ref='MZS_TEST_INFERENCE_TOKEN',
        enabled=True,
        endpoint_revision=1,
        observed_version='1.0.0',
        capabilities=CAPABILITIES,
        model_classes=['red', 'green', 'blue'],
        health_status='healthy',
        health_revision=1,
    )
    ProjectModelBinding.objects.create(
        project=project,
        organization=org,
        model_endpoint=endpoint,
        label_map=LABEL_MAP,
        config_digest=config_digest(project.label_config),
        validated_endpoint_revision=1,
        model_version='1.0.0',
        capabilities_digest=capabilities_digest(CAPABILITIES),
    )
    PrelabelPolicy.objects.create(project=project, enabled=enabled, trigger=trigger)
    return project


def image_task(project, user, *, name='a.png', data=None, raw=PNG):
    from data_import.models import FileUpload

    upload = FileUpload.objects.create(user=user, project=project, file=ContentFile(raw, name=name))
    return Task.objects.create(project=project, data=data if data is not None else {'image': upload.file.url})


def run(job):
    job.refresh_from_db()  # retries and redeliveries move the generation
    execute(str(job.pk), job.generation, job.deployment_epoch)
    job.refresh_from_db()
    return job


def submit(client, project, body=None, key='run', status=202):
    response = client.post(
        f'{BASE}/projects/{project.pk}/prelabels',
        body if body is not None else {'overwrite': False, 'policy_version': 1},
        format='json',
        HTTP_IDEMPOTENCY_KEY=key,
    )
    assert response.status_code == status, response.content
    return response


def item_reasons(job):
    return {item.task_id: item.terminal_reason for item in JobItem.objects.filter(job=job)}


def test_preview_counts_all_four_scopes_and_submit_gates(actor):
    org, user, _, client, access = actor
    project = bound_project(org, user)
    plain = [image_task(project, user, name=f'p{index}.png') for index in range(3)]
    uploaded = image_task(project, user, name='u.png')
    Prediction.objects.create(project=project, task=uploaded, result=[], model_version='upload')
    labeled = image_task(project, user, name='l.png')
    labeled.is_labeled = True
    labeled.save(update_fields=['is_labeled'])
    root = f'{BASE}/projects/{project.pk}'
    preview = client.post(f'{root}/prelabels/preview', {}, format='json')
    assert preview.status_code == 200, preview.content
    assert preview.json() == {
        'total': 5,
        'unlabeled': 4,
        'unlabeled_without_prediction': 3,
        'selected': 0,
        'eligible': 3,
        'policy_version': 1,
        'model_version': '1.0.0',
    }
    scopes = {
        'unlabeled': 4,
        'all': 5,
        'unlabeled_without_prediction': 3,
    }
    for scope, eligible in scopes.items():
        response = client.post(f'{root}/prelabels/preview', {'scope': scope}, format='json').json()
        assert (response['eligible'], response['selected']) == (eligible, 0), scope
    selected = client.post(
        f'{root}/prelabels/preview', {'scope': 'selected', 'task_ids': [labeled.pk]}, format='json'
    ).json()
    assert (selected['eligible'], selected['selected']) == (1, 1)

    # selected only takes explicit, existing, unique project IDs
    foreign = Project.objects.create(title='Other', organization=org, created_by=user)
    other = Task.objects.create(project=foreign, data={})
    for body in (
        {'scope': 'selected'},
        {'scope': 'selected', 'task_ids': []},
        {'scope': 'selected', 'task_ids': [plain[0].pk, plain[0].pk]},
        {'scope': 'selected', 'task_ids': [other.pk]},
        {'scope': 'selected', 'task_ids': [999]},
        {'scope': 'all', 'task_ids': [plain[0].pk]},
    ):
        assert client.post(f'{root}/prelabels/preview', body, format='json').status_code == 400, body

    # version, state and permission gates before anything is queued
    stale = client.post(f'{root}/prelabels', {'policy_version': 99}, format='json', HTTP_IDEMPOTENCY_KEY='stale')
    assert (stale.status_code, stale.json()['error']['code']) == (409, 'POLICY_VERSION_CHANGED')
    assert client.post(f'{root}/prelabels', {'policy_version': 1}, format='json').status_code == 400
    annotator = APIClient()
    annotator.force_authenticate(user)
    access.roles.set([Role.objects.get(organization=org, key='annotator')])
    assert client.post(f'{root}/prelabels/preview', {}, format='json').status_code == 403
    access.roles.set([Role.objects.get(organization=org, key='admin')])
    PrelabelPolicy.objects.filter(project=project).update(enabled=False, version=2)
    disabled = client.post(f'{root}/prelabels/preview', {}, format='json')
    assert (disabled.status_code, disabled.json()['error']['code']) == (409, 'PRELABEL_DISABLED')
    PrelabelPolicy.objects.filter(project=project).update(enabled=True)
    ProjectModelBinding.objects.filter(project=project).delete()
    unbound = client.post(f'{root}/prelabels/preview', {}, format='json')
    assert (unbound.status_code, unbound.json()['error']['code']) == (409, 'PRELABEL_UNAVAILABLE')
    assert Job.objects.count() == 0


def test_worker_publishes_predictions_only_and_replays(actor, inference):
    org, user, _, client, _ = actor
    project = bound_project(org, user)
    tasks = [image_task(project, user, name=f'{index}.png') for index in range(3)]
    before = {task.pk: task.updated_at for task in tasks}
    accepted = submit(client, project)
    job = Job.objects.get(pk=accepted.json()['id'])
    assert accepted.json()['kind'] == 'prelabel' and job.source == 'manual'
    assert submit(client, project).json() == accepted.json(), 'identical request replays the acceptance'
    conflict = client.post(
        f'{BASE}/projects/{project.pk}/prelabels',
        {'scope': 'all', 'overwrite': True, 'policy_version': 1},
        format='json',
        HTTP_IDEMPOTENCY_KEY='run',
    )
    assert conflict.json()['error']['code'] == 'IDEMPOTENCY_CONFLICT'
    # one batch job per project while one is active
    assert submit(client, project, key='second', status=429).status_code == 429

    run(job)
    assert job.state == 'succeeded', job.error_code
    assert (job.processed, job.succeeded, job.failed, job.skipped) == (3, 3, 0, 0)
    outputs = list(PrelabelOutput.objects.filter(project=project))
    assert len(outputs) == 3 and {o.input_revision for o in outputs} == {o.input_revision for o in outputs}
    assert all(o.model_version == '1.0.0' and o.job_item.job_id == job.id for o in outputs)
    for task in tasks:
        task.refresh_from_db()
        assert task.total_predictions == 1 and task.updated_at > before[task.pk]
        prediction = task.predictions.get()
        assert prediction.model_id is None, 'MZS output never attaches to a native ML backend'
        assert prediction.result[0]['value']['rectanglelabels'] == ['red']
    assert Annotation.objects.count() == 0, 'a project with the default policy only ever gets predictions'
    assert auto_accept_supported() is True
    assert PrelabelPolicy.objects.get(project=project).auto_accept is False, 'automatic acceptance is off by default'
    request = inference.calls[0]
    assert request['mode'] == 'batch' and request['label_map'] == LABEL_MAP
    assert request['options'] == {'min_score': 0.35, 'max_results': 100}
    assert [item['task_id'] for item in request['items']] == [task.pk for task in tasks]
    assert set(request['items'][0]['inputs']) == {'image'}
    assert base64.b64decode(request['items'][0]['inputs']['image']['data_base64']) == PNG
    assert JobItem.objects.get(job=job, task_id=tasks[0].pk).result_ref is None

    # overwrite=false keeps the current model prediction; overwrite=true replaces the pointer only
    assert submit(client, project, key='again', status=400).status_code == 400
    foreign_prediction = Prediction.objects.create(project=project, task=tasks[0], result=[], model_version='upload')
    inference.label = 'green'
    replaced = submit(client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key='replace')
    job = run(Job.objects.get(pk=replaced.json()['id']))
    assert job.state == 'succeeded', job.error_code
    assert Prediction.objects.filter(pk=foreign_prediction.pk).exists()
    assert PrelabelOutput.objects.filter(project=project).count() == 3
    assert {task.predictions.count() for task in Task.objects.filter(pk__in=[t.pk for t in tasks])} == {2, 1, 1}
    assert Task.objects.get(pk=tasks[1].pk).predictions.get().result[0]['value']['rectanglelabels'] == ['green']


def test_worker_rejects_unsafe_input_and_invalid_output_deterministically(actor, inference):
    org, user, _, client, _ = actor
    project = bound_project(org, user)
    good = image_task(project, user, name='good.png')
    remote = Task.objects.create(project=project, data={'image': 'https://cdn.example.test/x.png'})
    traversal = Task.objects.create(project=project, data={'image': '/data/upload/../../etc/passwd'})
    foreign_upload = image_task(
        Project.objects.create(title='Other', organization=org, created_by=user), user, name='foreign.png'
    )
    traversal.data = {'image': foreign_upload.data['image']}
    # a task of another project may not read this project's uploads, and vice versa
    remote.data['image'] = foreign_upload.data['image']
    remote.save(update_fields=['data'])
    traversal.data = {'image': '/data/upload/../../etc/passwd'}
    traversal.save(update_fields=['data'])
    not_an_image = image_task(project, user, name='notes.png', raw=b'not an image at all')
    service_error = image_task(project, user, name='service-error.png')
    inference.faults = {service_error.pk: 'INVALID_MEDIA'}
    job = run(Job.objects.get(pk=submit(client, project).json()['id']))
    assert job.state == 'partial_failed'
    reasons = item_reasons(job)
    assert reasons == {
        good.pk: '',
        remote.pk: 'UNSUPPORTED_INPUT',
        traversal.pk: 'UNSUPPORTED_INPUT',
        not_an_image.pk: 'UNSUPPORTED_MEDIA',
        service_error.pk: 'INVALID_MEDIA',
    }
    assert Prediction.objects.filter(project=project).count() == 1
    assert 'Authorization' not in json.dumps(inference.calls), 'no credentials in payloads'

    # unknown labels, misaligned answers and request mismatches are rejected, never repaired
    inference.faults = {}
    persistent = {'UNSUPPORTED_INPUT', 'UNSUPPORTED_MEDIA'}
    inference.label = 'purple'
    unknown = run(
        Job.objects.get(
            pk=submit(client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key='u').json()['id']
        )
    )
    assert set(item_reasons(unknown).values()) - persistent == {'UNKNOWN_LABEL'}
    inference.label, inference.mode = 'red', 'misaligned'
    misaligned = run(
        Job.objects.get(
            pk=submit(client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key='m').json()['id']
        )
    )
    assert set(item_reasons(misaligned).values()) - persistent == {'INVALID_MODEL_OUTPUT'}
    inference.mode = 'wrong_request'
    wrong = run(
        Job.objects.get(
            pk=submit(client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key='w').json()['id']
        )
    )
    assert (wrong.state, wrong.error_code) == ('failed', 'INVALID_MODEL_OUTPUT')
    inference.mode = 'no_result'
    empty = run(
        Job.objects.get(
            pk=submit(client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key='n').json()['id']
        )
    )
    assert (empty.state, empty.skipped) == ('partial_failed', 2)
    inference.mode, inference.label = 'below_threshold', 'red'
    below = run(
        Job.objects.get(
            pk=submit(client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key='b').json()['id']
        )
    )
    assert below.skipped == 2, 'regions under the display threshold are not stored'
    assert Prediction.objects.filter(project=project).count() == 1

    # version drift and transport failures are terminal or temporary, never silent
    inference.mode, inference.label = 'ok', 'red'
    inference.version = '2.0.0'
    drifted = run(
        Job.objects.get(
            pk=submit(client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key='d').json()['id']
        )
    )
    assert (drifted.state, drifted.error_code) == ('failed', 'MODEL_REVISION_CHANGED')
    inference.version = '1.0.0'
    for mode, code, state in (
        ('timeout', 'UPSTREAM_TEMPORARY', 'queued'),
        ('unavailable', 'UPSTREAM_TEMPORARY', 'queued'),
        ('redirect', 'MODEL_UNAVAILABLE', 'failed'),
    ):
        inference.mode = mode
        job = run(
            Job.objects.get(
                pk=submit(client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key=mode).json()[
                    'id'
                ]
            )
        )
        # B3 owns the state machine: a temporary failure requeues with backoff and no sticky error code.
        assert (job.state, job.error_code, job.attempt) == (
            state,
            code if state == 'failed' else '',
            2 if state == 'queued' else 1,
        ), mode
        active = Job.objects.filter(project_id=project.pk, state__in=(State.QUEUED, State.RUNNING))
        if state == 'queued':
            assert (
                active.count() == 1
                and submit(
                    client,
                    project,
                    {'scope': 'all', 'overwrite': True, 'policy_version': 1},
                    key=f'{mode}-x',
                    status=429,
                ).status_code
                == 429
            )
        else:
            assert not active.exists()
            submit(client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key=f'{mode}-x')
        for pending_job in active:
            canceled = client.post(
                f'{BASE}/jobs/{pending_job.pk}/actions',
                {'action': 'cancel'},
                format='json',
                HTTP_IF_MATCH=f'"{pending_job.version}"',
            )
            assert canceled.status_code == 200, canceled.content
    assert not Job.objects.filter(project_id=project.pk, state__in=(State.QUEUED, State.RUNNING)).exists()


def test_maintenance_latch_cancellation_and_policy_change_stop_the_worker(actor, inference):
    org, user, _, client, _ = actor
    project = bound_project(org, user)
    image_task(project, user)
    ProjectProfile.objects.create(project=project, maintenance_state='queued')
    locked = client.post(f'{BASE}/projects/{project.pk}/prelabels/preview', {}, format='json')
    assert (locked.status_code, locked.json()['error']['code']) == (409, 'MAINTENANCE_LOCKED')
    ProjectProfile.objects.filter(project=project).update(maintenance_state='')

    job = Job.objects.get(pk=submit(client, project).json()['id'])
    # the latch taken after acceptance stops the run before any inference
    ProjectProfile.objects.filter(project=project).update(maintenance_state='queued')
    run(job)
    assert (job.state, job.error_code, inference.calls) == ('failed', 'MAINTENANCE_LOCKED', [])
    # B3 accepts a retry; while the latch is held the retried run fails closed again without inferring
    retry = {'action': 'retry'}
    assert (
        client.post(
            f'{BASE}/jobs/{job.pk}/actions',
            retry,
            format='json',
            HTTP_IF_MATCH=f'"{job.version}"',
            HTTP_IDEMPOTENCY_KEY='r1',
        ).status_code
        == 202
    )
    run(job)
    assert (job.state, job.error_code, inference.calls) == ('failed', 'MAINTENANCE_LOCKED', [])
    ProjectProfile.objects.filter(project=project).update(maintenance_state='')
    assert (
        client.post(
            f'{BASE}/jobs/{job.pk}/actions',
            retry,
            format='json',
            HTTP_IF_MATCH=f'"{job.version}"',
            HTTP_IDEMPOTENCY_KEY='r2',
        ).status_code
        == 202
    )
    run(job)
    assert job.state == 'succeeded' and len(inference.calls) == 1

    image_task(project, user, name='b.png')
    job = Job.objects.get(pk=submit(client, project, key='two').json()['id'])
    client.post(f'{BASE}/jobs/{job.pk}/actions', {'action': 'cancel'}, format='json', HTTP_IF_MATCH=f'"{job.version}"')
    run(job)
    assert job.state == 'canceled' and len(inference.calls) == 1, 'a canceled job never reaches the model'
    assert item_reasons(job) == {job.items.first().task_id: 'CANCELED_BY_REQUEST'}

    image_task(project, user, name='c.png')
    job = Job.objects.get(pk=submit(client, project, key='three').json()['id'])
    PrelabelPolicy.objects.filter(project=project).update(enabled=False, version=2)
    run(job)
    assert (job.state, job.error_code, len(inference.calls)) == ('failed', 'PRELABEL_DISABLED', 1)
    PrelabelPolicy.objects.filter(project=project).update(enabled=True)
    image_task(project, user, name='d.png')
    job = Job.objects.get(pk=submit(client, project, {'policy_version': 2}, key='four').json()['id'])
    ModelEndpoint.objects.filter(organization=org).update(endpoint_revision=2)
    run(job)
    assert job.state == 'failed' and job.error_code in ('MODEL_REVISION_CHANGED', 'MODEL_UNAVAILABLE')


def test_single_task_entry_on_open_coalescing_and_legacy_handover(actor, inference):
    org, user, _, client, _ = actor
    project = bound_project(org, user, trigger='on_open')
    task = image_task(project, user)
    root = f'{BASE}/projects/{project.pk}/tasks/{task.pk}/prelabels'
    opened = client.post(root, {'reason': 'on_open'}, format='json', HTTP_IDEMPOTENCY_KEY='open-1')
    assert opened.status_code == 202, opened.content
    coalesced = client.post(root, {'reason': 'on_open'}, format='json', HTTP_IDEMPOTENCY_KEY='open-2')
    assert coalesced.json()['id'] == opened.json()['id'], 'the same input revision reuses the in-flight job'
    job = Job.objects.get(pk=opened.json()['id'])
    assert job.source == 'on_open' and job.items.get().task_id == task.pk
    # an explicit single AI for the same task reuses the in-flight request; it is also the entry when
    # the automatic trigger is something else
    manual = client.post(root, {'reason': 'manual'}, format='json', HTTP_IDEMPOTENCY_KEY='ai')
    assert manual.status_code == 202 and manual.json()['id'] == str(job.id)
    run(job)
    assert job.state == 'succeeded' and job.result_ref == {'type': 'task', 'id': task.pk}
    assert inference.calls[-1]['mode'] == 'interactive'
    manual = client.post(root, {'reason': 'manual'}, format='json', HTTP_IDEMPOTENCY_KEY='ai-2')
    assert manual.status_code == 202 and manual.json()['id'] != job.id, (
        'a finished job is not reused by an explicit run'
    )
    manual_job = run(Job.objects.get(pk=manual.json()['id']))
    assert manual_job.state == 'succeeded' and inference.calls[-1]['mode'] == 'batch'
    # an open of the same input reuses the job that already labeled it instead of inferring again
    reused = client.post(root, {'reason': 'on_open'}, format='json', HTTP_IDEMPOTENCY_KEY='open-3')
    assert reused.json()['id'] == str(manual_job.id)
    assert len(inference.calls) == 2

    # the legacy GET hands over to the job and never infers inline
    second = image_task(project, user, name='b.png')
    calls_before = len(inference.calls)
    response = client.get(f'/api/tasks/{second.pk}/')
    assert response.status_code == 200, response.content
    hook_job = Job.objects.filter(source='on_open', items__task_id=second.pk).first()
    assert hook_job is not None and hook_job.state == 'queued'
    assert client.get(f'/api/tasks/{second.pk}/').status_code == 200
    assert Job.objects.filter(source='on_open', items__task_id=second.pk).count() == 1
    assert len(inference.calls) == calls_before, 'the GET never infers inline'
    from data_manager.actions.basic import PredictionManagedByMzs, retrieve_tasks_predictions

    with pytest.raises(PredictionManagedByMzs) as excinfo:
        retrieve_tasks_predictions(project, Task.objects.filter(pk=second.pk))
    assert excinfo.value.status_code == 409 and excinfo.value.detail['code'] == 'PRELABEL_MANAGED'

    # on_open is only accepted when the policy says so
    PrelabelPolicy.objects.filter(project=project).update(trigger='manual', version=2)
    third = image_task(project, user, name='c.png')
    refused = client.post(
        f'{BASE}/projects/{project.pk}/tasks/{third.pk}/prelabels',
        {'reason': 'on_open'},
        format='json',
        HTTP_IDEMPOTENCY_KEY='x',
    )
    assert (refused.status_code, refused.json()['error']['code']) == (409, 'PRELABEL_DISABLED')
    assert client.get(f'/api/tasks/{third.pk}/').status_code == 200
    assert not Job.objects.filter(items__task_id=third.pk).exists()
    PrelabelPolicy.objects.filter(project=project).update(trigger='on_open', version=3)
    started = client.post(f'{BASE}/projects/{project.pk}/workbench/start', {'task_id': third.pk}, format='json')
    assert started.status_code == 200, started.content
    entered = Job.objects.filter(source='on_open', items__task_id=third.pk).first()
    assert entered is not None and entered.state == 'queued'
    client.post(f'{BASE}/projects/{project.pk}/workbench/start', {'task_id': third.pk}, format='json')
    assert Job.objects.filter(source='on_open', items__task_id=third.pk).count() == 1, 'the same open is coalesced'


def test_import_sync_hook_queues_committed_tasks_once(actor, inference, django_capture_on_commit_callbacks, monkeypatch):
    def wake(project_id):
        hooks.drain_import_events(project_id=project_id)

    monkeypatch.setattr(hooks, 'wake_import_consumer', wake)
    org, user, member, client, _ = actor
    project = bound_project(org, user, trigger='import_sync')
    first = image_task(project, user, name='a.png')
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        hooks.tasks_created(project, [], user=user)
        hooks.tasks_created(project, [first.pk], user=user)
    assert len(callbacks) == 1, 'only the call with task IDs is deferred to commit'
    job = Job.objects.get(kind='prelabel', project_id=project.pk)
    assert job.source == 'import_sync' and job.actor_member == member
    assert job.config_snapshot['reason'] == 'import_sync' and job.items.get().task_id == first.pk
    # the same committed shard is deduplicated by its deterministic key
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [first.pk], user=user)
    assert Job.objects.filter(project_id=project.pk).count() == 1
    second = image_task(project, user, name='b.png')
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [second.pk], user=user)
    assert Job.objects.filter(project_id=project.pk).count() == 1, 'a batch job is already active'
    run(job)
    assert job.state == 'succeeded' and Prediction.objects.filter(task=first).count() == 1
    assert Prediction.objects.filter(task=second).count() == 0

    # nothing is queued when the policy does not ask for import_sync or the actor cannot run prelabeling
    third = image_task(project, user, name='c.png')
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [third.pk])
    assert Job.objects.filter(project_id=project.pk).count() == 1, 'actorless sync must not borrow a member identity'
    PrelabelPolicy.objects.filter(project=project).update(trigger='manual')
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [third.pk], user=user)
    PrelabelPolicy.objects.filter(project=project).update(trigger='import_sync')
    MemberAccess.objects.get(member=member).roles.clear()
    with django_capture_on_commit_callbacks(execute=True):
        assert hooks.tasks_created(project, [third.pk], user=user) is None
    assert Job.objects.filter(project_id=project.pk).count() == 1
    assert len(inference.calls) == 1
    # a broken registry never fails the import
    MemberAccess.objects.get(member=member).roles.add(Role.objects.get(organization=org, key='admin'))
    fourth = image_task(project, user, name='d.png')
    with (
        patch('mzs.prelabel.hooks.wake_import_consumer', side_effect=RuntimeError('boom')),
        django_capture_on_commit_callbacks(execute=True),
    ):
        hooks.tasks_created(project, [fourth.pk], user=user)


def test_local_images_are_bounded_contained_and_typed(actor, tmp_path):
    org, user, _, _, _ = actor
    project = bound_project(org, user)
    inside = tmp_path / 'root'
    inside.mkdir()
    (inside / 'ok.png').write_bytes(PNG)
    (inside / 'big.png').write_bytes(PNG + b'\x00' * (2 * 1024 * 1024))
    (inside / 'text.png').write_bytes(b'plain text')
    outside = tmp_path / 'secret.png'
    outside.write_bytes(PNG)
    os.symlink(outside, inside / 'link.png')
    task = Task.objects.create(project=project, data={})

    def reference(name):
        return {'image': f'/data/local-files/?d={name}'}

    with override_settings(LOCAL_FILES_SERVING_ENABLED=True, LOCAL_FILES_DOCUMENT_ROOT=str(inside)):
        from io_storages.localfiles.models import LocalFilesImportStorage

        LocalFilesImportStorage.objects.create(project=project, path=str(inside))
        task.data = reference('ok.png')
        encoded = inline_image(project, task.data['image'])
        assert base64.b64decode(encoded['data_base64']) == PNG and encoded['content_type'] == 'image/png'
        for name, code in (
            ('big.png', 'INPUT_TOO_LARGE'),
            ('text.png', 'UNSUPPORTED_MEDIA'),
            ('link.png', 'UNSUPPORTED_INPUT'),
            ('../secret.png', 'UNSUPPORTED_INPUT'),
        ):
            with pytest.raises(InputError) as excinfo:
                inline_image(project, reference(name)['image'])
            assert excinfo.value.code == code, name
        with override_settings(LOCAL_FILES_SERVING_ENABLED=False):
            with pytest.raises(InputError):
                inline_image(project, reference('ok.png')['image'])
    with pytest.raises(InputError):
        inline_image(project, 'https://elsewhere.test/a.png')
    with pytest.raises(InputError):
        inline_image(project, None)
    jpeg = image_task(project, user, name='b.jpg', raw=JPEG)
    assert inline_image(project, jpeg.data['image'])['content_type'] == 'image/jpeg'
