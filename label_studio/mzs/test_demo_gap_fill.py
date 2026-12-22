import hashlib
import json
import zipfile
from datetime import datetime, timezone as dt_timezone
from io import BytesIO, StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.utils import timezone
from mzs.access.models import MemberAccess, Role
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.jobs.models import TERMINAL, DispatchState, Job, State
from mzs.model_registry.models import ModelEndpoint
from mzs.project_ops.services import annotated_projects, status_of
from organizations.models import Organization
from projects.models import Project, ProjectMember
from rest_framework.test import APIClient
from tasks.models import Annotation, AnnotationDraft, Prediction, Task

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def instance(settings, tmp_path):
    settings.MZS_DELIVERY_ROOT = str(tmp_path / 'delivery')
    settings.MZS_MODEL_ALLOWED_ORIGINS = []
    org = Organization.objects.create(title='演示组织')
    admin = get_user_model().objects.create_superuser('owner@example.com', 'test-only', active_organization=org)
    org.add_user(admin)
    access, _ = MemberAccess.objects.get_or_create(member=org.organizationmember_set.get(user=admin))
    access.roles.add(org.role_set.get(key='admin'))
    project = Project.objects.create(title='用户已有项目', organization=org, created_by=admin)
    Task.objects.create(project=project, data={'text': '既有任务'})
    call_command(
        'mzs_seed_demo',
        organization=org.pk,
        expect_database=str(connection.settings_dict['NAME']),
        expect_database_host=connection.settings_dict['HOST'] if connection.vendor == 'postgresql' else None,
        expect_database_port=connection.settings_dict['PORT'] if connection.vendor == 'postgresql' else None,
        expect_delivery_root=settings.MZS_DELIVERY_ROOT,
        stdout=StringIO(),
    )
    return org, admin, project


def fill(org):
    output = StringIO()
    call_command('mzs_fill_demo_gaps', organization=org.pk, stdout=output)
    return json.loads(output.getvalue())


def test_gap_fill_is_idempotent_and_preserves_baseline(instance):
    org, admin, existing = instance
    project_ids = list(Project.objects.order_by('pk').values_list('pk', flat=True))
    task_ids = list(Task.objects.order_by('pk').values_list('pk', flat=True))
    user_ids = list(get_user_model().objects.order_by('pk').values_list('pk', flat=True))
    original_files = {
        row['storage_key']: row['sha256']
        for row in DeliveryFile.objects.values('storage_key', 'sha256')
    }
    original_delivery_count = Delivery.objects.count()
    original_job_states = dict(Job.objects.values_list('pk', 'state'))
    admin_password = admin.password

    # Reproduce the audit's timestamp drift on the eight named tasks.
    event_at = datetime(2026, 12, 16, 18, 7, 23, tzinfo=dt_timezone.utc)
    drifted = list(Task.objects.filter(pk__in=[14, 15, 36, 37, 38, 39, 40, 41]))
    expected_event_times = {}
    for task in drifted:
        prediction = Prediction.objects.create(
            project_id=task.project_id,
            task=task,
            result=[
                {
                    'id': 'intent',
                    'from_name': 'label',
                    'to_name': 'text',
                    'type': 'choices',
                    'value': {'choices': ['咨询']},
                }
            ],
            model_version='offline-test',
            score=0.5,
        )
        Prediction.objects.filter(pk=prediction.pk).update(created_at=event_at, updated_at=event_at)
        task.updated_at = timezone.now()
        task.save(update_fields=['updated_at'])
    for task in Task.objects.filter(pk__in=[14, 15, 36, 37, 38, 39, 40, 41]):
        times = list(Prediction.objects.filter(task=task).values_list('updated_at', flat=True))
        times += list(Annotation.objects.filter(task=task).values_list('updated_at', flat=True))
        times += list(AnnotationDraft.objects.filter(task=task).values_list('updated_at', flat=True))
        expected_event_times[task.pk] = max(times)

    result = fill(org)
    assert len(result['created_projects']) == 4
    assert result['role_created'] == 1
    assert result['role_assigned'] == 2
    assert sorted(result['timeline_fixed']) == [14, 15, 36, 37, 38, 39, 40, 41]

    assert Project.objects.count() == 8
    assert Task.objects.count() == 47 + 45
    assert get_user_model().objects.count() == 9
    assert ModelEndpoint.objects.count() == 5
    assert Delivery.objects.count() == original_delivery_count + 3
    assert DeliveryFile.objects.count() == 8 + 6
    assert Job.objects.count() == 9 + 7
    assert not Job.objects.exclude(state__in=TERMINAL).exists()
    for job in Job.objects.all():
        assert job.items.count() == job.total
        assert job.processed == job.succeeded + job.failed + job.skipped
        assert job.jobaudit_set.filter(state=job.state).exists()
        assert set(job.outbox.values_list('dispatch_status', flat=True)) == {DispatchState.CLOSED}

    # Existing rows and files are untouched.
    assert list(Project.objects.order_by('pk').values_list('pk', flat=True))[:4] == project_ids[:4]
    assert set(Task.objects.filter(pk__in=task_ids).values_list('pk', flat=True)) == set(task_ids)
    assert set(get_user_model().objects.filter(pk__in=user_ids).values_list('pk', flat=True)) == set(user_ids)
    for key, digest in original_files.items():
        assert DeliveryFile.objects.get(storage_key=key).sha256 == digest
    for job_id, state in original_job_states.items():
        assert Job.objects.get(pk=job_id).state == state
    admin.refresh_from_db()
    assert admin.password == admin_password
    assert existing.tasks.count() == 1

    # The four new projects have the supported missing colors and real progress.
    new_projects = list(
        annotated_projects(org.pk)
        .filter(pk__in=Project.objects.exclude(pk__in=project_ids).values('pk'))
        .order_by('pk')
    )
    assert [p.color for p in new_projects] == ['#FF4C25', '#ECB800', '#9AC422', '#CC6FBE']
    assert all(p.created_at <= timezone.now() and p.updated_at <= timezone.now() for p in new_projects)
    assert not Task.objects.filter(
        project__in=new_projects, updated_at__gt=timezone.now()
    ).exists()
    assert sorted((status_of(p), p.mzs_total) for p in new_projects) == [
        ('completed', 8),
        ('completed', 12),
        ('in_progress', 15),
        ('pending', 10),
    ]
    assert Annotation.objects.filter(project__in=new_projects, was_cancelled=False).count() == 29
    assert Annotation.objects.filter(project__in=new_projects, was_cancelled=True).count() == 2
    assert AnnotationDraft.objects.filter(task__project__in=new_projects).count() == 2
    assert Prediction.objects.filter(project__in=new_projects).count() == 22
    assert ProjectMember.objects.filter(project__in=new_projects).exists()

    # Reviewer role is a real organization role and is assigned to two existing demo users.
    role = Role.objects.get(organization=org, key='reviewer')
    assert role.name == '审核员'
    assert role.enabled and not role.system
    assert 'annotations.change' in role.permission_codes
    assert 'models.manage' not in role.permission_codes
    reviewer_members = set(
        MemberAccess.objects.filter(roles=role).values_list('member__user__email', flat=True)
    )
    assert reviewer_members == {'mzs-demo-1-gu@example.invalid', 'mzs-demo-1-shen@example.invalid'}

    # The eight drifted task timestamps now follow their business events.
    for task in Task.objects.filter(pk__in=[14, 15, 36, 37, 38, 39, 40, 41]):
        assert task.updated_at == expected_event_times[task.pk]

    # Every new delivery downloads with matching SHA and exact frozen task IDs.
    client = APIClient()
    client.force_authenticate(admin)
    deliveries = client.get('/api/mzs/v1/deliveries').json()['results']
    new_delivery_ids = {
        str(value)
        for value in Delivery.objects.filter(
            project_id__in=[p.pk for p in new_projects]
        ).values_list('pk', flat=True)
    }
    assert len(deliveries) == 7
    checked_new = 0
    for item in deliveries:
        package_response = client.get(item['package']['download_path'])
        manifest_response = client.get(item['manifest']['download_path'])
        assert package_response.status_code == manifest_response.status_code == 200
        package = b''.join(package_response.streaming_content)
        manifest = json.loads(b''.join(manifest_response.streaming_content))
        assert manifest['package']['sha256'] == hashlib.sha256(package).hexdigest()
        assert manifest['task_count'] == item['task_count']
        if item['id'] in new_delivery_ids:
            checked_new += 1
            assert item['project_id'] in [p.pk for p in new_projects]
            if item['format'] == 'JSON':
                if zipfile.is_zipfile(BytesIO(package)):
                    with zipfile.ZipFile(BytesIO(package)) as archive:
                        package = archive.read(next(n for n in archive.namelist() if n.endswith('.json')))
                rows = json.loads(package)
                assert len(rows) == item['task_count']
                assert all(row['annotations'] for row in rows)
    assert checked_new == 3

    # Overview numbers match the database.
    overview = client.get('/api/mzs/v1/overview').json()
    finished = Task.objects.filter(is_labeled=True).count()
    assert overview['project_count'] == Project.objects.count() == 8
    assert overview['task_count'] == Task.objects.count() == 92
    assert overview['finished_task_count'] == finished
    assert overview['pending_task_count'] == 92 - finished
    assert overview['annotation_count'] == Annotation.objects.filter(was_cancelled=False).count()
    assert overview['model_count'] == 5
    assert overview['delivery_count'] == 7

    # A second run is a no-op.
    second = fill(org)
    assert second['created_projects'] == []
    assert second['role_assigned'] == 0
    assert second['timeline_fixed'] == []
    assert Project.objects.count() == 8
    assert Task.objects.count() == 92
    assert DeliveryFile.objects.count() == 14
    assert Job.objects.count() == 16
