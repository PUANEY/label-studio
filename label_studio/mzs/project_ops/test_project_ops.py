from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from mzs.access.models import MemberAccess, Role
from mzs.access.services import seed_organization
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.test import APIClient
from tasks.models import Annotation, Prediction, Task

pytestmark = pytest.mark.django_db
BASE = '/api/mzs/v1'
CONFIG = '<View><Text name="text" value="$text"/><Choices name="choice" toName="text"><Choice value="A"/></Choices></View>'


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
