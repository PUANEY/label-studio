from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from mzs.access.models import MemberAccess, Role
from mzs.access.services import seed_organization
from mzs.model_registry.compatibility import config_digest
from mzs.model_registry.models import Health, ModelEndpoint, ProjectModelBinding
from mzs.model_registry.services import runnable_binding
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.test import APIClient
from tasks.models import Annotation, Prediction, Task

pytestmark = pytest.mark.django_db
BASE = '/api/mzs/v1'
CONFIG = '<View><Text name="text" value="$text"/><Choices name="choice" toName="text"><Choice value="A"/></Choices></View>'
IMAGE_CONFIG = (
    '<View><Image name="image" value="$image"/>'
    '<RectangleLabels name="bboxes" toName="image">'
    '<Label value="red"/><Label value="green"/><Label value="blue"/></RectangleLabels></View>'
)
LABEL_MAP = {'red': 'red', 'green': 'green', 'blue': 'blue'}


@pytest.fixture
def actor(settings):
    settings.MZS_ACCESS_ENFORCED = True
    settings.MZS_PROJECT_PURGES_ENABLED = True
    org = Organization.objects.create(title='B2')
    user = get_user_model().objects.create_user(email='b2@example.test', active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    seed_organization(org.pk)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='admin'))
    client = APIClient()
    client.force_authenticate(user)
    return org, user, client, access


def test_create_and_replay(actor):
    org, _, client, _ = actor
    path = f'{BASE}/projects'
    body = {'title': 'Test project', 'label_config': CONFIG, 'prelabel': {'enabled': False}}
    options = {'format': 'json', 'HTTP_IDEMPOTENCY_KEY': 'create'}
    response = client.post(path, body, **options)
    assert response.status_code == 201, response.content
    data = response.json()
    assert data['project']['status'] == 'pending'
    assert data['model_binding'] is None
    assert data['prelabel_policy']['enabled'] is False
    assert client.get(f"{path}/{data['project']['id']}").json() == data
    assert client.post(path, body, **options).json() == data
    assert client.post(path, {**body, 'title': 'Different project'}, **options).status_code == 409
    assert Project.objects.filter(organization=org).count() == 1


def test_invalid_policy_and_atomic_rollback(actor):
    org, _, client, _ = actor
    path = f'{BASE}/projects'
    body = {'title': 'Test project', 'label_config': CONFIG}
    options = {'format': 'json', 'HTTP_IDEMPOTENCY_KEY': 'create'}
    response = client.post(path, {**body, 'prelabel': {'enabled': True}}, **options)
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'PRELABEL_UNAVAILABLE'
    assert client.post(path, {**body, 'label_config': '<bad'}, **options).status_code == 400
    with patch('mzs.project_ops.api.P belabelPolicy.objects.create'.replace('P belabel', 'Prelabel'), side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            client.post(path, body, **options)
    assert not Project.objects.filter(organization=org).exists()


def native_model(org, **overrides):
    """A healthy native_v1 endpoint exactly as the registry stores it after a successful probe."""
    revision = overrides.pop('endpoint_revision', 1)
    return ModelEndpoint.objects.create(
        organization=org,
        name=overrides.pop('name', 'Detection'),
        endpoint='http://inference.test:8090',
        adapter='native_v1',
        model_key='synth-det',
        enabled=overrides.pop('enabled', True),
        endpoint_revision=revision,
        health_status=overrides.pop('health_status', Health.HEALTHY),
        health_revision=revision,
        observed_version='1.0.0',
        capabilities=overrides.pop(
            'capabilities',
            {
                'modalities': ['image'],
                'control_types': ['RectangleLabels'],
                'modes': ['batch', 'interactive'],
            },
        ),
        model_classes=['red', 'green', 'blue'],
        **overrides,
    )


def scoped_client(org, codes, email):
    """A caller holding exactly ``codes`` through a custom role."""
    user = get_user_model().objects.create_user(email=email, active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(
        Role.objects.create(
            organization=org, key=f'custom-{email}', name='Custom', permission_codes=list(codes)
        )
    )
    client = APIClient()
    client.force_authenticate(user)
    return client


def bound_body(endpoint, **policy):
    return {
        'title': 'Detection project',
        'label_config': IMAGE_CONFIG,
        'prelabel': {
            'enabled': True,
            'model_id': endpoint.pk,
            'label_map': LABEL_MAP,
            'expected_endpoint_revision': 1,
            **policy,
        },
    }


def test_create_binds_a_native_model_and_enables_prelabeling(actor):
    org, _, client, _ = actor
    endpoint = native_model(org)
    path = f'{BASE}/projects'
    body = bound_body(endpoint)
    options = {'format': 'json', 'HTTP_IDEMPOTENCY_KEY': 'create-bound'}
    response = client.post(path, body, **options)
    assert response.status_code == 201, response.content
    data = response.json()
    assert data['model_binding'] == {
        'model_id': endpoint.pk,
        'config_digest': config_digest(IMAGE_CONFIG),
        'endpoint_revision': 1,
        'model_version': '1.0.0',
        'label_map': LABEL_MAP,
        'requires_revalidation': False,
    }
    assert data['prelabel_policy']['enabled'] is True
    assert data['prelabel_policy']['version'] == 1
    # The committed project reads back exactly what the create reported, and replays identically.
    assert client.get(f"{path}/{data['project']['id']}").json() == data
    assert client.post(path, body, **options).json() == data
    assert client.post(path, {**body, 'title': 'Different project'}, **options).status_code == 409

    project = Project.objects.get(pk=data['project']['id'])
    assert ProjectModelBinding.objects.filter(project=project).count() == 1
    # The prelabel worker gate accepts the freshly created project without any further write.
    assert runnable_binding(project, mode='batch').model_id == endpoint.pk


def test_create_binding_needs_its_permissions_and_the_expected_revision(actor):
    from mzs.project_ops.models import PrelabelPolicy, ProjectProfile

    org, _, client, _ = actor
    endpoint = native_model(org)
    path = f'{BASE}/projects'
    options = {'format': 'json'}

    # projects.create alone never enables prelabeling; the model and policy capabilities are separate.
    limited = scoped_client(org, ['projects.create', 'projects.view'], 'limited@example.test')
    denied = limited.post(path, bound_body(endpoint), HTTP_IDEMPOTENCY_KEY='limited', **options)
    assert denied.status_code == 403

    manager = scoped_client(
        org, ['projects.create', 'projects.view', 'models.view', 'models.bind', 'prelabel.manage'], 'mgr@example.test'
    )
    auto = manager.post(
        path, bound_body(endpoint, auto_accept=True), HTTP_IDEMPOTENCY_KEY='auto', **options
    )
    assert auto.status_code == 403

    # A stale expected revision, an incompatible config and an unsupported trigger mode all reject the
    # whole create: nothing of the project survives.
    batch_only = native_model(
        org,
        name='Batch only',
        capabilities={'modalities': ['image'], 'control_types': ['RectangleLabels'], 'modes': ['batch']},
    )
    for key, body, status, code in [
        ('stale', bound_body(endpoint, expected_endpoint_revision=2), 409, 'MODEL_REVISION_CHANGED'),
        ('config', {**bound_body(endpoint), 'label_config': CONFIG}, 422, 'INCOMPATIBLE_CONFIG'),
        ('mode', bound_body(batch_only, trigger='on_open'), 422, 'INCOMPATIBLE_CONFIG'),
    ]:
        response = client.post(path, body, HTTP_IDEMPOTENCY_KEY=key, **options)
        assert response.status_code == status, (key, response.content)
        assert response.json()['error']['code'] == code
    assert not Project.objects.filter(organization=org).exists()
    assert not ProjectProfile.objects.exists()
    assert not PrelabelPolicy.objects.exists()
    assert not ProjectModelBinding.objects.exists()


def test_create_rolls_back_when_the_binding_write_fails(actor):
    from mzs.project_ops.models import PrelabelPolicy, ProjectProfile

    org, _, client, _ = actor
    endpoint = native_model(org)
    path = f'{BASE}/projects'
    with patch('mzs.project_ops.api.ProjectModelBinding.objects.create', side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            client.post(path, bound_body(endpoint), format='json', HTTP_IDEMPOTENCY_KEY='boom')
    assert not Project.objects.filter(organization=org).exists()
    assert not ProjectProfile.objects.exists()
    assert not PrelabelPolicy.objects.exists()
    assert not ProjectModelBinding.objects.exists()


def test_create_rejects_an_unusable_or_foreign_model(actor):
    org, _, client, _ = actor
    path = f'{BASE}/projects'
    options = {'format': 'json'}
    disabled = native_model(org, name='Disabled', enabled=False)
    response = client.post(path, bound_body(disabled), HTTP_IDEMPOTENCY_KEY='disabled', **options)
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'MODEL_UNAVAILABLE'

    stale = native_model(org, name='Stale', health_status=Health.UNHEALTHY)
    response = client.post(path, bound_body(stale), HTTP_IDEMPOTENCY_KEY='stale-health', **options)
    assert response.json()['error']['code'] == 'MODEL_UNAVAILABLE'

    foreign = native_model(Organization.objects.create(title='Other'), name='Foreign')
    response = client.post(path, bound_body(foreign), HTTP_IDEMPOTENCY_KEY='foreign', **options)
    assert response.status_code == 404
    assert not Project.objects.filter(organization=org).exists()


def test_detail_hides_the_binding_from_callers_without_models_view(actor):
    org, _, client, _ = actor
    endpoint = native_model(org)
    created = client.post(
        f'{BASE}/projects', bound_body(endpoint), format='json', HTTP_IDEMPOTENCY_KEY='create-bound'
    ).json()
    project_id = created['project']['id']

    viewer = scoped_client(org, ['projects.view'], 'viewer@example.test')
    detail = viewer.get(f'{BASE}/projects/{project_id}').json()
    assert detail['project'] == created['project']
    assert detail['model_binding'] is None
    assert viewer.get(f'{BASE}/projects/{project_id}/model-binding').status_code == 403
    # The binding itself is untouched.
    assert client.get(f'{BASE}/projects/{project_id}/model-binding').json() == created['model_binding']


def test_stats_and_start_are_scoped(actor):
    org, user, client, access = actor
    empty = client.get(f'{BASE}/overview').json()
    assert empty['completion_rate'] is None
    assert empty['storage']['bytes'] == 0
    assert empty['storage']['file_count'] == 0
    assert empty['storage']['coverage'] == 'managed_only'
    assert len(empty['trend']) == 14
    assert all(not bucket['task_count'] for bucket in empty['trend'])
    own = Project.objects.create(title='Own project', organization=org, created_by=user)
    other = Project.objects.create(title='Other project', organization=Organization.objects.create(title='Other'))
    own_task = Task.objects.create(project=own, data={})
    other_task = Task.objects.create(project=other, data={})
    Project.objects.create(title='Draft project', organization=org, is_draft=True)
    assert client.get(f'{BASE}/projects').json()['count'] == 1
    assert client.get(f'{BASE}/projects/{other.pk}').status_code == 404
    path = f'{BASE}/projects/{own.pk}/workbench/start'
    assert client.post(path, {'task_id': other_task.pk}, format='json').status_code == 404
    started = client.post(path, {'task_id': own_task.pk}, format='json').json()
    assert started == client.post(path, {}, format='json').json()
    assert client.get(f'{BASE}/projects?status=in_progress').json()['count'] == 1
    overview = client.get(f'{BASE}/overview').json()
    assert (overview['project_count'], overview['task_count'], overview['completion_rate']) == (1, 1, 0)
    assert overview['trend'][-1]['task_count'] == 1
    access.roles.clear()
    assert client.get(f'{BASE}/overview').status_code == 403


def test_prediction_purge_confirmation_and_worker(actor):
    from mzs.jobs.models import Job
    from mzs.jobs.worker import execute

    org, user, client, _ = actor
    project = Project.objects.create(title='Purge project', organization=org, created_by=user)
    task = Task.objects.create(project=project, data={})
    prediction = Prediction.objects.create(project=project, task=task, result=[])
    annotation = Annotation.objects.create(project=project, task=task, parent_prediction=prediction, result=[])
    root = f'{BASE}/projects/{project.pk}'
    preview = client.post(f'{root}/purge-preview', {'kind': 'predictions'}, format='json')
    assert preview.status_code == 200, preview.content
    assert preview.json()['counts']['predictions'] == 1
    body = {'confirm_token': preview.json()['confirm_token'], 'project_name': project.title}
    options = {'format': 'json', 'HTTP_IDEMPOTENCY_KEY': 'purge', 'HTTP_IF_MATCH': '"1"'}
    assert client.post(f'{root}/purges', {**body, 'project_name': 'incorrect'}, **options).status_code == 409
    with patch('mzs.project_ops.maintenance.timezone.now', return_value=timezone.now() + timedelta(minutes=20)):
        assert client.post(f'{root}/purges', body, **options).status_code == 409
    submitted = client.post(f'{root}/purges', body, **options)
    assert submitted.status_code == 202, submitted.content
    assert client.post(f'{root}/purges', body, **options).json() == submitted.json()
    assert client.patch(f'/api/projects/{project.pk}/', {'title': 'Changed'}, format='json').status_code == 409
    job = Job.objects.get(pk=submitted.json()['id'])
    execute(job.pk, job.generation, job.deployment_epoch)
    execute(job.pk, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert job.state == 'succeeded'
    assert not Prediction.objects.filter(pk=prediction.pk).exists()
    annotation.refresh_from_db()
    assert annotation.parent_prediction_id is None
    assert client.post(f'{root}/purges', body, **options).json() == submitted.json()
