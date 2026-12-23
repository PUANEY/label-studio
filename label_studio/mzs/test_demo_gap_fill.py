import csv
import hashlib
import os
import json
import shutil
import threading
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone as dt_timezone
from io import BytesIO, StringIO
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.utils import timezone
from mzs.access.models import AccessAudit, MemberAccess, Role
from mzs.demo_gap_builder import MODEL_NAME, TIMELINE_FIXES, DemoGapBuilder
from mzs.demo_gap_corpus import GAP_CORPORA
from mzs.demo_gap_manifest import (
    GapFillManifest,
    database_instance_identity,
    discard_manifest,
    ensure_db_root_owner,
    instance_identity_matches,
    mark_root_owner_committed,
    read_root_owner,
    reconcile_manifests,
    record_run_marker,
    run_marker_exists,
    write_root_owner,
)
from mzs.demo_gap_lock import GapLockTimeout, gap_fill_lock
from mzs.demo_models import DemoGapLedger
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.delivery.storage import artifact_path
from mzs.jobs.models import TERMINAL, DispatchState, Job, State
from mzs.model_registry.models import ModelEndpoint
from mzs.project_ops.services import annotated_projects, status_of
from organizations.models import Organization, OrganizationMember
from projects.models import Project, ProjectMember
from rest_framework.test import APIClient
from tasks.models import Annotation, AnnotationDraft, Prediction, Task

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _reset_sqlite_sequences():
    if connection.vendor == 'sqlite':
        with connection.cursor() as cursor:
            try:
                cursor.execute('DELETE FROM sqlite_sequence')
            except Exception:
                pass
    yield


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


def reviewer_emails(org):
    return {f'mzs-demo-{org.pk}-gu@example.invalid', f'mzs-demo-{org.pk}-shen@example.invalid'}


def fill(org, **overrides):
    output = StringIO()
    from django.conf import settings

    options = {
        'organization': org.pk,
        'expect_database': str(connection.settings_dict['NAME']),
        'expect_delivery_root': settings.MZS_DELIVERY_ROOT,
        'stdout': output,
    }
    if connection.vendor == 'postgresql':
        options['expect_database_host'] = connection.settings_dict['HOST']
        options['expect_database_port'] = connection.settings_dict['PORT']
    options.update(overrides)
    call_command('mzs_fill_demo_gaps', **options)
    return json.loads(output.getvalue())


def reconcile_command(org):
    output = StringIO()
    from django.conf import settings

    options = {
        'organization': org.pk,
        'expect_database': str(connection.settings_dict['NAME']),
        'expect_delivery_root': settings.MZS_DELIVERY_ROOT,
        'reconcile': True,
        'stdout': output,
    }
    if connection.vendor == 'postgresql':
        options['expect_database_host'] = connection.settings_dict['HOST']
        options['expect_database_port'] = connection.settings_dict['PORT']
    call_command('mzs_fill_demo_gaps', **options)
    return json.loads(output.getvalue())


def manifest_database_name():
    name = str(connection.settings_dict['NAME'])
    if connection.vendor == 'sqlite' and name != ':memory:' and not name.startswith('file:'):
        name = str(Path(name).resolve())
    return name


def manifest_database_instance():
    return database_instance_identity(connection)


def file_snapshot():
    from django.conf import settings

    root = Path(settings.MZS_DELIVERY_ROOT)
    if not root.exists():
        return {}
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob('*'))
        if path.is_file()
    }


def state_snapshot():
    return {
        'projects': list(Project.objects.order_by('pk').values_list('pk', flat=True)),
        'tasks': list(Task.objects.order_by('pk').values_list('pk', flat=True)),
        'roles': list(Role.objects.order_by('pk').values_list('pk', flat=True)),
        'models': list(ModelEndpoint.objects.order_by('pk').values_list('pk', flat=True)),
        'deliveries': [str(value) for value in Delivery.objects.order_by('pk').values_list('pk', flat=True)],
        'delivery_files': list(
            DeliveryFile.objects.order_by('storage_key').values_list('storage_key', 'sha256')
        ),
        'jobs': [str(value) for value in Job.objects.order_by('pk').values_list('pk', flat=True)],
        'ledger': list(DemoGapLedger.objects.order_by('pk').values_list('pk', flat=True)),
        'files': file_snapshot(),
    }


def prepare_drift():
    event_at = datetime(2026, 12, 20, 12, 0, tzinfo=dt_timezone.utc)
    task_ids = sorted(TIMELINE_FIXES)
    for task_id in task_ids:
        task = Task.objects.get(pk=task_id)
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
        Task.objects.filter(pk=task_id).update(updated_at=TIMELINE_FIXES[task_id][2])
    expected = {}
    for task_id in task_ids:
        task = Task.objects.get(pk=task_id)
        times = list(Prediction.objects.filter(task=task).values_list('updated_at', flat=True))
        times += list(Annotation.objects.filter(task=task).values_list('updated_at', flat=True))
        times += list(AnnotationDraft.objects.filter(task=task).values_list('updated_at', flat=True))
        expected[task_id] = max(times)
    return expected


def parse_delivery_rows(delivery, package):
    if delivery.format == 'JSON':
        if zipfile.is_zipfile(BytesIO(package)):
            with zipfile.ZipFile(BytesIO(package)) as archive:
                package = archive.read(next(n for n in archive.namelist() if n.endswith('.json')))
        return json.loads(package)
    if delivery.format == 'CSV':
        text = package.decode('utf-8-sig')
        return list(csv.DictReader(StringIO(text)))
    raise AssertionError(f'Unexpected format {delivery.format}')


def test_gap_fill_is_idempotent_and_preserves_baseline(instance):
    org, admin, existing = instance
    project_ids = list(Project.objects.order_by('pk').values_list('pk', flat=True))
    task_ids = list(Task.objects.order_by('pk').values_list('pk', flat=True))
    user_ids = list(get_user_model().objects.order_by('pk').values_list('pk', flat=True))
    original_files = {
        row['storage_key']: (row['sha256'], artifact_path(row['storage_key']).read_bytes())
        for row in DeliveryFile.objects.values('storage_key', 'sha256')
    }
    original_delivery_count = Delivery.objects.count()
    original_job_states = dict(Job.objects.values_list('pk', 'state'))
    admin_password = admin.password
    expected_event_times = prepare_drift()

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

    # Existing rows and files are untouched, byte for byte.
    assert list(Project.objects.order_by('pk').values_list('pk', flat=True))[:4] == project_ids[:4]
    assert set(Task.objects.filter(pk__in=task_ids).values_list('pk', flat=True)) == set(task_ids)
    assert set(get_user_model().objects.filter(pk__in=user_ids).values_list('pk', flat=True)) == set(user_ids)
    for key, (digest, content) in original_files.items():
        row = DeliveryFile.objects.get(storage_key=key)
        assert row.sha256 == digest
        assert artifact_path(key).read_bytes() == content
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

    # Every new task is at least as new as its creation and its latest prediction; the four
    # predicted green tasks must not be set back to task.created_at.
    green = Project.objects.get(organization=org, title=GAP_CORPORA[2].title)
    green_predicted = Task.objects.filter(project=green, predictions__isnull=False).distinct()
    assert green_predicted.count() == 4
    for task in green_predicted:
        latest_prediction = Prediction.objects.filter(task=task).order_by('-updated_at').values_list(
            'updated_at', flat=True
        ).first()
        task.refresh_from_db()
        assert task.updated_at >= latest_prediction
        assert task.updated_at >= task.created_at
    for task in Task.objects.filter(project__in=new_projects):
        assert task.updated_at >= task.created_at
        assert task.updated_at <= timezone.now()

    # Reviewer role is owned by the gap-fill ledger and assigned only to approved active members.
    role = Role.objects.get(organization=org, key='reviewer')
    assert role.name == '审核员'
    assert role.enabled and not role.system
    assert 'annotations.change' in role.permission_codes
    assert 'models.manage' not in role.permission_codes
    reviewer_members = set(
        MemberAccess.objects.filter(roles=role).values_list('member__user__email', flat=True)
    )
    assert reviewer_members == reviewer_emails(org)
    ledger = DemoGapLedger.objects.get(organization=org)
    assert ledger.role_id == role.pk
    assert ledger.model_endpoint_id == ModelEndpoint.objects.get(
        organization=org, name=MODEL_NAME
    ).pk
    assert set(ledger.projects) == {corpus.key for corpus in GAP_CORPORA}
    assert set(ledger.approved_members) == reviewer_emails(org)
    assert len(ledger.assigned_members) == 2
    assert AccessAudit.objects.filter(
        organization=org, action='role.assign', after__source='demo_gap_fill'
    ).count() == 2

    # The eight drifted task timestamps now follow their business events.
    for task in Task.objects.filter(pk__in=[14, 15, 36, 37, 38, 39, 40, 41]):
        assert task.updated_at == expected_event_times[task.pk]

    # Every new delivery downloads with matching SHA and exact frozen task IDs/fields/counts.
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
        delivery = Delivery.objects.get(pk=item['id'])
        frozen_ids = set(delivery.job.items.values_list('task_id', flat=True))
        assert set(delivery.selection['task_ids']) == frozen_ids
        if item['id'] in new_delivery_ids:
            checked_new += 1
            assert item['project_id'] in [p.pk for p in new_projects]
            rows = parse_delivery_rows(delivery, package)
            assert len(rows) == delivery.task_count == len(frozen_ids)
            if delivery.format == 'JSON':
                assert {row['id'] for row in rows} == frozen_ids
                assert all(row['annotations'] for row in rows)
                assert all('data' in row for row in rows)
                assert all(
                    'prediction' not in annotation
                    for row in rows
                    for annotation in row['annotations']
                )
            else:
                assert delivery.format == 'CSV'
                assert 'id' in rows[0]
                assert {int(row['id']) for row in rows} == frozen_ids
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

    # A second run is a no-op and keeps all bytes and counts unchanged.
    before_second = state_snapshot()
    second = fill(org)
    assert second['created_projects'] == []
    assert second['role_assigned'] == 0
    assert second['timeline_fixed'] == []
    assert state_snapshot() == before_second


def test_fill_rejects_wrong_targets_without_any_change(instance, settings, tmp_path):
    from django.db import connections

    org, admin, existing = instance
    baseline = state_snapshot()
    other_path = tmp_path / 'other.sqlite3'
    connections.databases['other'] = {**connections.databases['default'], 'NAME': str(other_path)}
    try:
        with pytest.raises(Exception, match='default database connection'):
            fill(org, database='other')
        assert not other_path.exists()
    finally:
        connections.databases.pop('other', None)

    with pytest.raises(Exception, match='Database target mismatch'):
        fill(org, expect_database=str(tmp_path / 'wrong.sqlite3'))
    with pytest.raises(Exception, match='Delivery root mismatch'):
        fill(org, expect_delivery_root=str(tmp_path / 'wrong-root'))
    if connection.vendor == 'postgresql':
        with pytest.raises(Exception, match='host, port or name mismatch'):
            fill(org, expect_database_host='127.0.0.1', expect_database_port=1)
    assert state_snapshot() == baseline
    assert not DemoGapLedger.objects.filter(organization=org).exists()


def test_unowned_reviewer_role_conflict_is_zero_write(instance):
    org, admin, existing = instance
    member = OrganizationMember.objects.get(
        organization=org, user__email='mzs-demo-1-gu@example.invalid'
    )
    access, _ = MemberAccess.objects.get_or_create(member=member)
    role = Role.objects.create(
        organization=org,
        key='reviewer',
        name='自定义审核',
        description='keep me',
        enabled=False,
        system=False,
        permission_codes=['projects.view'],
    )
    access.roles.add(role)
    role_count = Role.objects.count()
    baseline = state_snapshot()
    with pytest.raises(Exception, match='without a gap-fill ownership record'):
        fill(org)
    assert state_snapshot() == baseline
    role.refresh_from_db()
    assert role.name == '自定义审核'
    assert not role.enabled
    assert role.permission_codes == ['projects.view']
    assert Role.objects.count() == role_count
    assert role.pk in set(access.roles.values_list('pk', flat=True))
    assert not DemoGapLedger.objects.filter(organization=org).exists()


def test_reviewer_assignment_is_limited_to_active_same_org(instance, monkeypatch):
    org, admin, existing = instance
    inactive_user = get_user_model().objects.create_user(
        'inactive-reviewer@example.invalid', 'test-only', active_organization=org, is_active=False
    )
    inactive_member = OrganizationMember.objects.create(organization=org, user=inactive_user)
    original_emails = DemoGapBuilder.reviewer_emails
    monkeypatch.setattr(
        DemoGapBuilder,
        'reviewer_emails',
        lambda self: (*original_emails(self), 'inactive-reviewer@example.invalid'),
    )
    result = fill(org)
    assert result['role_assigned'] == 2
    role = Role.objects.get(organization=org, key='reviewer')
    assigned = set(
        MemberAccess.objects.filter(roles=role).values_list('member__user__email', flat=True)
    )
    assert assigned == reviewer_emails(org)
    ledger = DemoGapLedger.objects.get(organization=org)
    assert set(ledger.approved_members) == reviewer_emails(org)
    assert inactive_member.pk not in ledger.assigned_members


def test_timeline_fixes_are_org_scoped(instance):
    org, admin, existing = instance
    prepare_drift()
    other_org = Organization.objects.create(title='另一组织')
    DemoGapBuilder(other_org).fix_timelines()
    for task_id, (_, _, drift) in TIMELINE_FIXES.items():
        assert Task.objects.get(pk=task_id).updated_at == drift


def test_timeline_edited_task_is_not_overwritten_and_reports_skip(instance):
    org, admin, existing = instance
    prepare_drift()
    edited_at = datetime(2026, 12, 21, 12, 0, tzinfo=dt_timezone.utc)
    Task.objects.filter(pk=14).update(updated_at=edited_at)
    builder = DemoGapBuilder(org)
    builder.fix_timelines()
    assert Task.objects.get(pk=14).updated_at == edited_at
    assert {'id': 14, 'reason': 'not_original_drift'} in builder.timeline_skipped
    assert 15 in builder.timeline_fixed


def test_timeline_event_before_creation_is_rejected(instance):
    org, admin, existing = instance
    prepare_drift()
    task = Task.objects.get(pk=14)
    Prediction.objects.filter(task=task).delete()
    Annotation.objects.filter(task=task).delete()
    AnnotationDraft.objects.filter(task=task).delete()
    prediction = Prediction.objects.create(
        project_id=task.project_id, task=task, result=[], model_version='offline-test', score=0.5
    )
    early = task.created_at - timedelta(days=1)
    Prediction.objects.filter(pk=prediction.pk).update(created_at=early, updated_at=early)
    Task.objects.filter(pk=14).update(updated_at=TIMELINE_FIXES[14][2])
    builder = DemoGapBuilder(org)
    builder.fix_timelines()
    assert Task.objects.get(pk=14).updated_at == TIMELINE_FIXES[14][2]
    assert {'id': 14, 'reason': 'event_before_created'} in builder.timeline_skipped


def test_timeline_concurrent_update_is_preserved(instance, monkeypatch):
    org, admin, existing = instance
    prepare_drift()
    builder = DemoGapBuilder(org)
    original_update = DemoGapBuilder._conditional_timeline_update

    def racing_update(self, task, latest):
        concurrent = timezone.now()
        Task.objects.filter(pk=task.pk).update(updated_at=concurrent)
        return original_update(self, task, latest)

    monkeypatch.setattr(DemoGapBuilder, '_conditional_timeline_update', racing_update)
    builder.fix_timelines()
    task = Task.objects.get(pk=14)
    assert task.updated_at > TIMELINE_FIXES[14][2]
    assert {'id': 14, 'reason': 'concurrent_modification'} in builder.timeline_skipped


def test_unowned_same_name_project_or_model_conflicts(instance):
    org, admin, existing = instance
    project = Project.objects.create(
        organization=org, title=GAP_CORPORA[0].title, created_by=admin
    )
    baseline_with_project = state_snapshot()
    try:
        with pytest.raises(Exception, match='without a gap-fill ownership record'):
            fill(org)
        assert state_snapshot() == baseline_with_project
        assert not DemoGapLedger.objects.filter(organization=org).exists()
    finally:
        Project.objects.filter(pk=project.pk).delete()

    model = ModelEndpoint.objects.create(
        organization=org,
        name=MODEL_NAME,
        endpoint='https://example.invalid/model',
        adapter='ls_ml',
        model_key='unowned',
    )
    baseline_with_model = state_snapshot()
    try:
        with pytest.raises(Exception, match='without a gap-fill ownership record'):
            fill(org)
        assert state_snapshot() == baseline_with_model
        assert not DemoGapLedger.objects.filter(organization=org).exists()
    finally:
        ModelEndpoint.objects.filter(pk=model.pk).delete()


def test_owned_project_and_model_use_ledger_identity_after_rename(instance):
    org, admin, existing = instance
    result = fill(org)
    assert len(result['created_projects']) == 4
    project = Project.objects.get(organization=org, title=GAP_CORPORA[0].title)
    model = ModelEndpoint.objects.get(organization=org, name=MODEL_NAME)
    Project.objects.filter(pk=project.pk).update(title='已重命名的补齐项目')
    ModelEndpoint.objects.filter(pk=model.pk).update(name='已重命名的补齐模型')
    before = state_snapshot()
    second = fill(org)
    assert second['created_projects'] == []
    assert len(second['existing_projects']) == 4
    assert Project.objects.get(pk=project.pk).title == '已重命名的补齐项目'
    assert ModelEndpoint.objects.get(pk=model.pk).name == '已重命名的补齐模型'
    assert state_snapshot() == before


def test_incomplete_owned_state_is_rejected(instance):
    org, admin, existing = instance
    fill(org)
    project = Project.objects.get(organization=org, title=GAP_CORPORA[0].title)
    Task.objects.filter(project=project).first().delete()
    before = state_snapshot()
    with pytest.raises(Exception, match='incomplete'):
        fill(org)
    assert state_snapshot() == before


def test_incomplete_delivery_file_is_rejected(instance):
    org, admin, existing = instance
    fill(org)
    delivery_file = DeliveryFile.objects.filter(
        delivery__project_id=Project.objects.get(
            organization=org, title=GAP_CORPORA[0].title
        ).pk
    ).first()
    path = artifact_path(delivery_file.storage_key)
    path.write_bytes(b'corrupted!')
    before = state_snapshot()
    with pytest.raises(Exception, match='incomplete'):
        fill(org)
    assert state_snapshot() == before


def test_failure_in_current_project_rolls_back_db_and_files(instance, monkeypatch):
    org, admin, existing = instance
    baseline = state_snapshot()
    original_deliver = DemoGapBuilder.deliver

    def failing_deliver(self, corpus, project, tasks, spec):
        result = original_deliver(self, corpus, project, tasks, spec)
        if corpus.key == 'gap-red' and spec.format == 'JSON':
            raise RuntimeError('injected current project failure')
        return result

    monkeypatch.setattr(DemoGapBuilder, 'deliver', failing_deliver)
    with pytest.raises(RuntimeError, match='injected current project failure'):
        fill(org)
    assert state_snapshot() == baseline
    from django.conf import settings

    assert not (Path(settings.MZS_DELIVERY_ROOT) / '.mzs-gap-fill-runs').exists()


def test_failure_in_later_project_rolls_back_all_db_and_files(instance, monkeypatch):
    org, admin, existing = instance
    baseline = state_snapshot()
    original_create = DemoGapBuilder.create_project

    def failing_create(self, corpus, model):
        result = original_create(self, corpus, model)
        if corpus.key == 'gap-yellow':
            raise RuntimeError('injected later project failure')
        return result

    monkeypatch.setattr(DemoGapBuilder, 'create_project', failing_create)
    with pytest.raises(RuntimeError, match='injected later project failure'):
        fill(org)
    assert state_snapshot() == baseline


def test_commit_failure_cleans_all_registered_files(instance, monkeypatch):
    org, admin, existing = instance
    baseline = state_snapshot()
    original_build = DemoGapBuilder.build
    armed = {'value': False}

    def build_and_arm(self):
        result = original_build(self)
        armed['value'] = True
        return result

    monkeypatch.setattr(DemoGapBuilder, 'build', build_and_arm)
    original_commit = connection._commit

    def failing_commit():
        if armed['value']:
            raise DatabaseError('injected commit failure')
        return original_commit()

    monkeypatch.setattr(connection, '_commit', failing_commit)
    with pytest.raises(DatabaseError, match='injected commit failure'):
        fill(org)
    assert state_snapshot() == baseline


def test_interrupted_manifest_is_reconcilable(instance):
    org, admin, existing = instance
    from django.conf import settings

    database_name = manifest_database_name()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=database_name,
        database_vendor=connection.vendor,
        database_instance=manifest_database_instance(),
    )
    delivery_hex = uuid.uuid4().hex
    key = f'{delivery_hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"interrupted": true}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    assert manifest.path.exists()
    write_root_owner(
        Path(settings.MZS_DELIVERY_ROOT),
        identity=manifest_database_instance(),
        generation=manifest.data['root_generation'],
        state='prepared',
    )

    result = reconcile_command(org)
    assert not path.exists()
    assert not manifest.path.exists()
    assert result['reconciled']['cleaned']
    assert not (Path(settings.MZS_DELIVERY_ROOT) / '.mzs-gap-fill-runs').exists()


def test_reconcile_keeps_files_referenced_by_committed_rows(instance):
    org, admin, existing = instance
    fill(org)
    delivery_file = DeliveryFile.objects.first()
    path = artifact_path(delivery_file.storage_key)
    content = path.read_bytes()
    from django.conf import settings

    database_name = manifest_database_name()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=database_name,
        database_vendor=connection.vendor,
        database_instance=manifest_database_instance(),
    )
    manifest.register({delivery_file.storage_key: hashlib.sha256(content).hexdigest()})
    result = reconcile_command(org)
    assert path.read_bytes() == content
    assert not manifest.path.exists()
    assert result['reconciled']['kept']

def test_keyboard_interrupt_cleans_files_and_leaves_reconcilable_manifest(instance, monkeypatch):
    org, admin, existing = instance
    baseline = state_snapshot()
    original_deliver = DemoGapBuilder.deliver

    def interrupting_deliver(self, corpus, project, tasks, spec):
        result = original_deliver(self, corpus, project, tasks, spec)
        if corpus.key == 'gap-red' and spec.format == 'JSON':
            raise KeyboardInterrupt('injected interruption')
        return result

    monkeypatch.setattr(DemoGapBuilder, 'deliver', interrupting_deliver)
    with pytest.raises(KeyboardInterrupt):
        fill(org)
    after = state_snapshot()
    baseline_files = baseline['files']
    after_files = after['files']
    assert {k: v for k, v in after.items() if k != 'files'} == {
        k: v for k, v in baseline.items() if k != 'files'
    }
    assert {
        key: value for key, value in after_files.items() if not key.startswith('.mzs-gap-fill-runs/')
    } == baseline_files
    from django.conf import settings

    manifest_dir = Path(settings.MZS_DELIVERY_ROOT) / '.mzs-gap-fill-runs'
    manifests = list(manifest_dir.glob('*.json'))
    assert len(manifests) == 1
    data = json.loads(manifests[0].read_text(encoding='utf-8'))
    assert data['status'] == 'interrupted'
    assert data['artifact_keys']
    result = reconcile_command(org)
    assert data['run_id'] in result['reconciled']['cleaned']
    assert not manifests[0].exists()
    assert state_snapshot() == baseline


def test_next_fill_reconciles_stale_manifest_before_writing(instance):
    org, admin, existing = instance
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=manifest_database_instance(),
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"stale": true}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    from django.conf import settings
    write_root_owner(
        Path(settings.MZS_DELIVERY_ROOT),
        identity=manifest_database_instance(),
        generation=manifest.data['root_generation'],
        state='prepared',
    )
    result = fill(org)
    assert manifest.data['run_id'] in result['reconciled_manifests']['cleaned']
    assert not path.exists()
    assert len(result['created_projects']) == 4


def test_revoked_role_and_membership_are_reported_without_regrant(instance):
    org, admin, existing = instance
    fill(org)
    role = Role.objects.get(organization=org, key='reviewer')
    member = OrganizationMember.objects.get(
        organization=org, user__email=f'mzs-demo-{org.pk}-gu@example.invalid'
    )
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.remove(role)
    access.version += 3
    access.save(update_fields=['version'])
    role.enabled = False
    role.permission_codes = ['projects.view']
    role.version += 7
    role.save(update_fields=['enabled', 'permission_codes', 'version'])
    role_version = role.version
    access_version = access.version

    result = fill(org)

    role.refresh_from_db()
    access.refresh_from_db()
    assert role.enabled is False
    assert role.permission_codes == ['projects.view']
    assert role.version == role_version
    assert not access.roles.filter(pk=role.pk).exists()
    assert access.version == access_version
    assert result['role_drift']
    assert any(item['reason'] == 'role_removed' for item in result['member_drift'])


def test_timeline_same_second_different_microsecond_is_not_matched(instance):
    org, admin, existing = instance
    prepare_drift()
    expected = TIMELINE_FIXES[14][2]
    altered = expected + timedelta(microseconds=37)
    Task.objects.filter(pk=14).update(updated_at=altered)
    builder = DemoGapBuilder(org)
    builder.fix_timelines()
    assert Task.objects.get(pk=14).updated_at == altered
    assert {'id': 14, 'reason': 'not_original_drift'} in builder.timeline_skipped


def test_timeline_whole_second_precision_requires_confirmation(instance, monkeypatch):
    org, admin, existing = instance
    prepare_drift()
    whole = TIMELINE_FIXES[14][2].replace(microsecond=0)
    monkeypatch.setitem(TIMELINE_FIXES, 14, (2, 13, whole))
    Task.objects.filter(pk=14).update(updated_at=whole)
    builder = DemoGapBuilder(org)
    builder.fix_timelines()
    assert Task.objects.get(pk=14).updated_at == whole
    assert {
        'id': 14,
        'reason': 'timestamp_precision_requires_confirmation',
    } in builder.timeline_skipped


def test_non_approved_organization_is_rejected_without_writes(instance):
    org, admin, existing = instance
    other = Organization.objects.create(title='未批准组织')
    baseline = state_snapshot()
    with pytest.raises(Exception, match='only approved for organization'):
        fill(other)
    assert state_snapshot() == baseline


def test_non_approved_org_emails_do_not_fall_back_to_approved_org(instance):
    org, admin, existing = instance
    other = Organization.objects.create(title='另一组织')
    builder = DemoGapBuilder(other)
    assert builder.reviewer_emails() == (
        f'mzs-demo-{other.pk}-gu@example.invalid',
        f'mzs-demo-{other.pk}-shen@example.invalid',
    )


def test_integrity_rejects_same_count_task_replacement(instance):
    org, admin, existing = instance
    fill(org)
    project = Project.objects.get(organization=org, title=GAP_CORPORA[0].title)
    first = Task.objects.filter(project=project).order_by('inner_id').first()
    first.delete()
    Task.objects.create(
        project=project,
        data={'text': 'replacement'},
        meta={'demo_gap_case': 'REPLACEMENT'},
        inner_id=999,
    )
    before = state_snapshot()
    with pytest.raises(Exception, match='incomplete'):
        fill(org)
    assert state_snapshot() == before


def test_integrity_allows_expired_artifacts_but_rejects_unexpired_missing(instance):
    org, admin, existing = instance
    fill(org)
    project = Project.objects.get(organization=org, title=GAP_CORPORA[0].title)
    deliveries = list(Delivery.objects.filter(project_id=project.pk).order_by('format'))
    expired_delivery = deliveries[0]
    shutil.rmtree(artifact_path(expired_delivery.snapshot_key))
    expired_file = expired_delivery.files.first()
    artifact_path(expired_file.storage_key).unlink()
    now = timezone.now()
    Delivery.objects.filter(pk=expired_delivery.pk).update(
        snapshot_expires_at=now - timedelta(seconds=1)
    )
    DeliveryFile.objects.filter(pk=expired_file.pk).update(
        expires_at=now - timedelta(seconds=1)
    )
    result = fill(org)
    assert expired_delivery.snapshot_key in result['expired_artifacts']
    assert expired_file.storage_key in result['expired_artifacts']

    other_delivery = deliveries[1]
    shutil.rmtree(artifact_path(other_delivery.snapshot_key))
    before = state_snapshot()
    with pytest.raises(Exception, match='snapshot files are missing before expiry'):
        fill(org)
    assert state_snapshot() == before


def test_reconcile_keeps_manifest_for_different_instance_on_shared_root(instance):
    org, admin, existing = instance
    identity_a = {
        'vendor': 'postgresql',
        'database': 'shared_db',
        'host': 'db-a.internal',
        'port': 5432,
        'system_id': 'cluster-a',
        'database_oid': 1001,
        'complete': True,
        'in_recovery': False,
        'recovery_generation': 'cluster-a:1:1001',
        'timeline_id': 1,
    }
    identity_b = {
        'vendor': 'postgresql',
        'database': 'shared_db',
        'host': 'db-b.internal',
        'port': 5432,
        'system_id': 'cluster-b',
        'database_oid': 1002,
        'complete': True,
        'in_recovery': False,
        'recovery_generation': 'cluster-b:1:1002',
        'timeline_id': 1,
    }
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name='shared_db',
        database_vendor='postgresql',
        database_host='db-a.internal',
        database_port=5432,
        database_instance=identity_a,
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"owner": "instance-a"}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})

    result_b = reconcile_manifests(
        organization_id=org.pk,
        database_name='shared_db',
        database_vendor='postgresql',
        database_instance=identity_b,
    )
    assert manifest.data['run_id'] in result_b['kept']
    assert result_b['warnings']
    assert path.exists()
    assert manifest.path.exists()

    from django.conf import settings
    write_root_owner(
        Path(settings.MZS_DELIVERY_ROOT),
        identity=identity_a,
        generation=manifest.data['root_generation'],
        state='prepared',
    )
    result_a = reconcile_manifests(
        organization_id=org.pk,
        database_name='shared_db',
        database_vendor='postgresql',
        database_instance=identity_a,
    )
    assert manifest.data['run_id'] in result_a['cleaned']
    assert not path.exists()
    assert not manifest.path.exists()


def test_reconcile_keeps_manifest_with_missing_instance_identity(instance):
    org, admin, existing = instance
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name='shared_db',
        database_vendor='postgresql',
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"owner": "unknown"}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    current = {
        'vendor': 'postgresql',
        'database': 'shared_db',
        'host': 'db-a.internal',
        'port': 5432,
        'system_id': 'cluster-a',
    }
    result = reconcile_manifests(
        organization_id=org.pk,
        database_name='shared_db',
        database_vendor='postgresql',
        database_instance=current,
    )
    assert manifest.data['run_id'] in result['kept']
    assert result['warnings']
    assert path.exists()
    assert manifest.path.exists()


def test_commit_receipt_loss_keeps_committed_files_for_reconciliation(instance, monkeypatch):
    org, admin, existing = instance
    original_commit = connection._commit
    armed = {'value': True}

    def commit_then_raise():
        if armed['value']:
            armed['value'] = False
            original_commit()
            raise DatabaseError('injected receipt loss after commit')
        return original_commit()

    monkeypatch.setattr(connection, '_commit', commit_then_raise)
    result = fill(org)
    assert result['warnings']

    new_project_ids = Project.objects.filter(
        organization=org, title__in=[corpus.title for corpus in GAP_CORPORA]
    ).values_list('pk', flat=True)
    new_delivery_ids = Delivery.objects.filter(
        project_id__in=new_project_ids
    ).values_list('pk', flat=True)
    new_files = list(DeliveryFile.objects.filter(delivery_id__in=new_delivery_ids))
    assert len(new_files) == 6
    for row in new_files:
        assert artifact_path(row.storage_key).is_file()

    from django.conf import settings

    manifest_dir = Path(settings.MZS_DELIVERY_ROOT) / '.mzs-gap-fill-runs'
    manifests = list(manifest_dir.glob('*.json'))
    assert len(manifests) == 1
    data = json.loads(manifests[0].read_text(encoding='utf-8'))
    assert data['status'] in {'committed', 'commit_unknown'}
    assert run_marker_exists(org.pk, data['run_id'])

    reconciled = reconcile_command(org)
    assert data['run_id'] in reconciled['reconciled']['kept']
    assert not manifests[0].exists()
    for row in new_files:
        assert artifact_path(row.storage_key).is_file()


def test_publish_write_ahead_survives_interrupt_after_rename_before_register(instance, monkeypatch):
    org, admin, existing = instance
    from django.conf import settings
    import mzs.delivery.storage as storage

    baseline_files = file_snapshot()
    root_dir = Path(settings.MZS_DELIVERY_ROOT).resolve()
    original_rename = storage.os.rename

    def rename_then_interrupt(src, dst):
        original_rename(src, dst)
        dst_path = Path(dst)
        if dst_path.parent.parent == root_dir and dst_path.name.startswith('snapshot-'):
            raise KeyboardInterrupt('injected hard interrupt after rename before register')

    monkeypatch.setattr(storage.os, 'rename', rename_then_interrupt)
    with pytest.raises(KeyboardInterrupt):
        fill(org)

    after_files = file_snapshot()
    assert {
        key: value for key, value in after_files.items() if not key.startswith('.mzs-gap-fill-runs/')
    } == baseline_files
    manifest_dir = root_dir / '.mzs-gap-fill-runs'
    manifests = list(manifest_dir.glob('*.json'))
    assert len(manifests) == 1
    data = json.loads(manifests[0].read_text(encoding='utf-8'))
    assert data['status'] == 'interrupted'
    assert data['planned_keys'] or data['artifact_keys']

    result = reconcile_command(org)
    assert data['run_id'] in result['reconciled']['cleaned']
    assert not manifests[0].exists()


def test_sqlite_manifest_without_file_id_is_kept(instance):
    org, admin, existing = instance
    current = manifest_database_instance()
    assert current['vendor'] == 'sqlite'
    stored = {'vendor': 'sqlite', 'database': current['database']}
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=current['database'],
        database_vendor='sqlite',
        database_instance=stored,
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"owner": "missing-file-id"}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    result = reconcile_manifests(
        organization_id=org.pk,
        database_name=current['database'],
        database_vendor='sqlite',
        database_instance=current,
    )
    assert manifest.data['run_id'] in result['kept']
    assert result['warnings']
    assert path.exists()
    assert manifest.path.exists()
    assert not instance_identity_matches(stored, current)

    # A legacy manifest with only the normalized path and no database_instance
    # must also be kept; missing file identity is not proof of ownership.
    legacy = GapFillManifest.start(
        organization_id=org.pk,
        database_name=current['database'],
        database_vendor='sqlite',
        database_instance=current,
    )
    legacy_key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    legacy_path = artifact_path(legacy_key)
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    legacy_content = b'{"owner": "legacy-path-only"}\n'
    legacy_path.write_bytes(legacy_content)
    legacy.register({legacy_key: hashlib.sha256(legacy_content).hexdigest()})
    legacy.data.pop('database_instance', None)
    legacy.data['schema_version'] = 1
    legacy.data['database_name'] = current['database']
    legacy.data['database_vendor'] = 'sqlite'
    legacy._write()
    result_legacy = reconcile_manifests(
        organization_id=org.pk,
        database_name=current['database'],
        database_vendor='sqlite',
        database_instance=current,
    )
    assert legacy.data['run_id'] in result_legacy['kept']
    assert legacy_path.exists()
    assert legacy.path.exists()


def test_sqlite_uri_and_memory_identity():
    import tempfile

    class FakeConnection:
        vendor = 'sqlite'

        def __init__(self, name):
            self.settings_dict = {'NAME': name}

        def ensure_connection(self):
            pass

    with tempfile.TemporaryDirectory() as tmp:
        db_file = Path(tmp) / 'gap.db'
        db_file.write_bytes(b'')
        identity = database_instance_identity(FakeConnection(f'file:{db_file}?mode=rwc'))
        assert identity['vendor'] == 'sqlite'
        assert identity['database'] == str(db_file.resolve())
        assert identity.get('file_id')
        memory = database_instance_identity(FakeConnection('file:memorydb_gap?mode=memory&cache=shared'))
        assert memory.get('memory') is True
        assert 'file_id' not in memory
        assert memory.get('process_token')


def test_postgres_identity_requires_system_id():
    base = {'vendor': 'postgresql', 'database': 'db', 'host': 'proxy', 'port': 5432}
    assert not instance_identity_matches(base, base)
    assert instance_identity_matches({**base, 'system_id': 'a'}, {**base, 'system_id': 'a'})
    assert instance_identity_matches(
        {**base, 'system_id': 'a', 'host': 'x'},
        {**base, 'system_id': 'a', 'host': 'y'},
    )
    assert not instance_identity_matches(
        {**base, 'system_id': 'a'}, {**base, 'system_id': 'b'}
    )


def test_lock_timeout_keeps_manifest_and_files(instance, settings):
    org, admin, existing = instance
    settings.MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS = 1
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=manifest_database_instance(),
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"locked": true}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    write_root_owner(
        Path(settings.MZS_DELIVERY_ROOT),
        identity=manifest_database_instance(),
        generation=manifest.data['root_generation'],
        state='prepared',
    )
    outcome = {}

    def run_reconcile():
        try:
            outcome['result'] = reconcile_command(org)
        except Exception as exc:  # noqa: BLE001
            outcome['error'] = exc

    with gap_fill_lock(Path(settings.MZS_DELIVERY_ROOT), timeout=1):
        thread = threading.Thread(target=run_reconcile)
        thread.start()
        thread.join(4)
        assert 'error' in outcome
        assert 'lock' in str(outcome['error']).lower()
        assert path.exists()
        assert manifest.path.exists()
    result = reconcile_command(org)
    assert manifest.data['run_id'] in result['reconciled']['cleaned']
    assert not path.exists()


def test_commit_receipt_loss_on_idempotent_run_uses_run_marker(instance, monkeypatch):
    org, admin, existing = instance
    fill(org)
    baseline_files = file_snapshot()
    original_commit = connection._commit
    armed = {'value': True}

    def commit_then_raise():
        if armed['value']:
            armed['value'] = False
            original_commit()
            raise DatabaseError('injected receipt loss after idempotent commit')
        return original_commit()

    monkeypatch.setattr(connection, '_commit', commit_then_raise)
    result = fill(org)
    assert result['created_projects'] == []
    assert result['warnings']
    from django.conf import settings

    manifest_dir = Path(settings.MZS_DELIVERY_ROOT) / '.mzs-gap-fill-runs'
    manifests = list(manifest_dir.glob('*.json'))
    assert len(manifests) == 1
    data = json.loads(manifests[0].read_text(encoding='utf-8'))
    assert run_marker_exists(org.pk, data['run_id'])
    artifact_snapshot = lambda: {  # noqa: E731
        k: v for k, v in file_snapshot().items() if not k.startswith('.mzs-gap-fill-runs/')
    }
    assert artifact_snapshot() == baseline_files
    reconciled = reconcile_command(org)
    assert data['run_id'] in reconciled['reconciled']['kept']
    assert not manifests[0].exists()
    assert artifact_snapshot() == baseline_files


def test_manifest_io_failure_after_commit_still_returns_result(instance, monkeypatch):
    org, admin, existing = instance
    original_mark = GapFillManifest.mark_committed
    calls = {'value': 0}

    def failing_mark(self):
        calls['value'] += 1
        if calls['value'] == 1:
            raise OSError('injected manifest I/O failure')
        return original_mark(self)

    monkeypatch.setattr(GapFillManifest, 'mark_committed', failing_mark)
    result = fill(org)
    assert result['created_projects']
    assert result['warnings']
    assert DeliveryFile.objects.count() == 14
    for row in DeliveryFile.objects.all():
        assert artifact_path(row.storage_key).is_file()


def test_same_content_task_replacement_is_rejected(instance):
    org, admin, existing = instance
    fill(org)
    project = Project.objects.get(organization=org, title=GAP_CORPORA[0].title)
    original = Task.objects.filter(project=project).order_by('inner_id').first()
    inner_id = original.inner_id
    data = original.data
    meta = original.meta
    original.delete()
    Task.objects.create(
        project=project,
        data=data,
        meta=meta,
        inner_id=inner_id,
        overlap=1,
    )
    before = state_snapshot()
    with pytest.raises(Exception, match='incomplete'):
        fill(org)
    assert state_snapshot() == before


def test_missing_snapshot_key_before_expiry_is_rejected(instance):
    org, admin, existing = instance
    fill(org)
    project = Project.objects.get(organization=org, title=GAP_CORPORA[0].title)
    delivery = Delivery.objects.filter(project_id=project.pk).first()
    delivery.snapshot_key = ''
    delivery.snapshot_expires_at = timezone.now() + timedelta(days=1)
    delivery.save(update_fields=['snapshot_key', 'snapshot_expires_at'])
    before = state_snapshot()
    with pytest.raises(Exception, match='snapshot key is missing before expiry'):
        fill(org)
    assert state_snapshot() == before
    Delivery.objects.filter(pk=delivery.pk).update(
        snapshot_expires_at=timezone.now() - timedelta(seconds=1)
    )
    result = fill(org)
    assert f'{delivery.pk}:snapshot' in result['expired_artifacts']


def test_hard_exit_boundaries_use_run_marker(instance):
    org, admin, existing = instance
    identity = manifest_database_instance()
    # Uncommitted hard exit: no run marker, reconcile cleans the published file.
    uncommitted = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
    )
    key1 = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path1 = artifact_path(key1)
    path1.parent.mkdir(parents=True, exist_ok=True)
    content1 = b'{"hard_exit": "uncommitted"}\n'
    path1.write_bytes(content1)
    uncommitted.register({key1: hashlib.sha256(content1).hexdigest()})
    from django.conf import settings
    write_root_owner(
        Path(settings.MZS_DELIVERY_ROOT),
        identity=identity,
        generation=uncommitted.data['root_generation'],
        state='prepared',
    )
    result1 = reconcile_command(org)
    assert uncommitted.data['run_id'] in result1['reconciled']['cleaned']
    assert not path1.exists()

    # Committed hard exit after receipt loss: run marker persists, files stay.
    committed = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
    )
    key2 = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path2 = artifact_path(key2)
    path2.parent.mkdir(parents=True, exist_ok=True)
    content2 = b'{"hard_exit": "committed"}\n'
    path2.write_bytes(content2)
    committed.register({key2: hashlib.sha256(content2).hexdigest()})
    from django.conf import settings
    write_root_owner(
        Path(settings.MZS_DELIVERY_ROOT),
        identity=identity,
        generation=committed.data['root_generation'],
        state='committed',
    )
    ensure_db_root_owner(org.pk, identity, committed.data['root_generation'])
    record_run_marker(org.pk, committed.data['run_id'], root_generation=committed.data['root_generation'])
    result2 = reconcile_command(org)
    assert committed.data['run_id'] in result2['reconciled']['kept']
    assert not committed.path.exists()
    assert path2.read_bytes() == content2


def test_first_run_records_task_primary_key_map(instance):
    org, admin, existing = instance
    fill(org)
    from mzs.access.models import AccessAudit

    rows = list(
        AccessAudit.objects.filter(organization=org, action='demo_gap_fill.task_map').values_list(
            'after', flat=True
        )
    )
    assert len(rows) == 4
    for row in rows:
        assert row['project_id']
        assert set(row['task_ids']) == {str(i) for i in range(1, len(row['task_ids']) + 1)}
        assert len(set(row['task_ids'].values())) == len(row['task_ids'])


def test_snapshot_content_digest_is_verified(instance):
    org, admin, existing = instance
    fill(org)
    project = Project.objects.get(organization=org, title=GAP_CORPORA[0].title)
    delivery = Delivery.objects.filter(project_id=project.pk).first()
    snapshot_file = artifact_path(delivery.snapshot_key) / 'tasks.json'
    snapshot_file.write_bytes(snapshot_file.read_bytes() + b' ')
    before = state_snapshot()
    with pytest.raises(Exception, match='snapshot content digest'):
        fill(org)
    assert state_snapshot() == before


def test_legacy_r3_ledger_without_task_map_has_actionable_diagnostic(instance):
    org, admin, existing = instance
    fill(org)
    AccessAudit.objects.filter(organization=org, action='demo_gap_fill.task_map').delete()
    before = state_snapshot()
    with pytest.raises(Exception, match=r'legacy R3.*task-map backfill'):
        fill(org)
    assert state_snapshot() == before


def test_legacy_demo_conflict_explains_backfill_requirement(instance):
    org, admin, existing = instance
    Role.objects.create(
        organization=org,
        key='reviewer',
        name='旧审核员',
        description='legacy',
        enabled=True,
        system=False,
        permission_codes=['projects.view'],
    )
    before = state_snapshot()
    with pytest.raises(Exception, match=r'legacy demo data.*backfill plan'):
        fill(org)
    assert state_snapshot() == before


def test_memory_database_identity_is_per_connection():
    class MemoryConnection:
        vendor = 'sqlite'

        def __init__(self, name):
            self.settings_dict = {'NAME': name}

        def ensure_connection(self):
            return None

    first = database_instance_identity(MemoryConnection('file:memdb_r5?mode=memory&cache=shared'))
    second = database_instance_identity(MemoryConnection('file:memdb_r5?mode=memory&cache=shared'))
    assert first['memory'] is True and second['memory'] is True
    assert first['connection_token'] != second['connection_token']
    assert not instance_identity_matches(first, second)


def test_commit_unknown_manifest_is_kept(instance):
    org, admin, existing = instance
    identity = manifest_database_instance()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"unknown": true}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    manifest.mark_commit_unknown(RuntimeError('injected unknown result'))
    result = reconcile_command(org)
    assert manifest.data['run_id'] in result['reconciled']['kept']
    assert result['reconciled']['warnings']
    assert path.exists()
    assert manifest.path.exists()


def test_reconcile_keeps_manifest_when_root_marker_is_lost_but_db_marker_exists(instance):
    from django.conf import settings

    org, _, _ = instance
    fill(org)
    root_marker_file = Path(settings.MZS_DELIVERY_ROOT) / '.root-owner'
    assert root_marker_file.exists()
    root_marker_file.unlink()
    with pytest.raises(Exception, match='owner marker is missing'):
        fill(org)
    assert not root_marker_file.exists()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=manifest_database_instance(),
    )
    result = reconcile_manifests(organization_id=org.pk)
    assert manifest.path.exists()
    assert manifest.data['run_id'] in result['kept']


def test_root_owner_marker_blocks_other_database_instance(instance, tmp_path):
    from mzs.demo_gap_manifest import validate_root_ownership, write_root_owner

    org, admin, existing = instance
    root_path = tmp_path / 'shared-root'
    root_path.mkdir(mode=0o700)
    identity_a = {
        'vendor': 'sqlite',
        'database': str(tmp_path / 'a.sqlite3'),
        'file_id': '1:2',
        'complete': True,
    }
    identity_b = {
        'vendor': 'sqlite',
        'database': str(tmp_path / 'b.sqlite3'),
        'file_id': '3:4',
        'complete': True,
    }
    write_root_owner(root_path, identity=identity_a, generation='gen-a')
    assert not validate_root_ownership(
        org.pk, root_path, identity_b, for_write=True
    )['ok']
    assert validate_root_ownership(org.pk, root_path, identity_a, for_write=True)['ok']


def test_0018_migration_name_dependency_and_operations_are_stable():
    import importlib.util

    migration_path = (
        Path(__file__).with_name('migrations') / '0018_demo_gap_ledger.py'
    )
    spec = importlib.util.spec_from_file_location('gap_0018_under_test', migration_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    migration = module.Migration
    assert migration.dependencies == [('mzs', '0017_menu_directories')]
    assert len(migration.operations) == 1
    operation = migration.operations[0]
    assert operation.__class__.__name__ == 'SeparateDatabaseAndState'
    assert len(operation.state_operations) == 1
    create_model = operation.state_operations[0]
    assert create_model.__class__.__name__ == 'CreateModel'
    assert create_model.name == 'DemoGapLedger'
    assert create_model.options['db_table'] == 'mzs_demo_gap_ledger'
    assert len(operation.database_operations) == 1
    assert operation.database_operations[0].__class__.__name__ == 'EnsureDemoGapLedgerTable'


def test_merge_0020_plan_keeps_0018_as_history_without_rebuild(settings, tmp_path, monkeypatch):
    import shutil
    import sys

    package = tmp_path / 'gap_merge_migrations'
    package.mkdir()
    (package / '__init__.py').write_text('')
    migration_src = Path(__file__).with_name('migrations')
    shutil.copy2(migration_src / '0018_demo_gap_ledger.py', package / '0018_demo_gap_ledger.py')
    (package / '0017_menu_directories.py').write_text(
        'from django.db import migrations\n\n'
        'class Migration(migrations.Migration):\n'
        '    dependencies = []\n'
        '    operations = []\n'
    )
    (package / '0019_stub_menu.py').write_text(
        'from django.db import migrations\n\n'
        'class Migration(migrations.Migration):\n'
        '    dependencies = [(\'mzs\', \'0017_menu_directories\')]\n'
        '    operations = []\n'
    )
    (package / '0020_merge_gap_ledger.py').write_text(
        'from django.db import migrations\n\n'
        'class Migration(migrations.Migration):\n'
        '    dependencies = [(\'mzs\', \'0019_stub_menu\'), (\'mzs\', \'0018_demo_gap_ledger\')]\n'
        '    operations = []\n'
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    with monkeypatch.context() as patch:
        patch.setattr(settings, 'MIGRATION_MODULES', {'mzs': 'gap_merge_migrations'})
        from django.db.migrations.loader import MigrationLoader

        loader = MigrationLoader(connection, ignore_no_migrations=True)
        assert loader.graph.leaf_nodes('mzs') == [('mzs', '0020_merge_gap_ledger')]
        plan = loader.graph.forwards_plan(('mzs', '0020_merge_gap_ledger'))
        assert ('mzs', '0018_demo_gap_ledger') in plan
        assert plan.index(('mzs', '0018_demo_gap_ledger')) < plan.index(
            ('mzs', '0020_merge_gap_ledger')
        )
        merge = loader.disk_migrations[('mzs', '0020_merge_gap_ledger')]
        assert merge.operations == []


def test_0018_upgrade_and_empty_merge_preserve_ledger_row(tmp_path):
    """Run 0018 CreateModel and an empty 0020 merge on an isolated SQLite file."""
    import importlib.util
    from django.db.backends.sqlite3.base import DatabaseWrapper
    from django.apps import apps as global_apps
    from django.db.migrations.state import ProjectState

    migration_path = Path(__file__).with_name('migrations') / '0018_demo_gap_ledger.py'
    spec = importlib.util.spec_from_file_location('gap_0018_db_under_test', migration_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    operation = module.Migration.operations[0]

    db_file = tmp_path / 'migration-history.sqlite3'
    from django.db import connections

    settings_dict = dict(connections.databases['default'])
    settings_dict.update(
        {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': str(db_file),
            'OPTIONS': {},
        }
    )
    wrapper = DatabaseWrapper(settings_dict)
    wrapper.ensure_connection()
    try:
        with wrapper.cursor() as cursor:
            cursor.execute("CREATE TABLE organization (id integer PRIMARY KEY AUTOINCREMENT, title varchar(1000) NOT NULL)")
            cursor.execute("INSERT INTO organization (title) VALUES ('legacy-org')")
        state = ProjectState.from_apps(global_apps)
        with wrapper.schema_editor() as editor:
            operation.database_forwards('mzs', editor, state, state)
        with wrapper.cursor() as cursor:
            cursor.execute(
                "INSERT INTO mzs_demo_gap_ledger "
                "(organization_id, projects, approved_members, assigned_members, created_at, updated_at) "
                "VALUES (1, '{\"1\": {\"inner_ids\": [1]}}', '{\"reviewer\": 7}', '[1]', "
                "'2026-12-22T00:00:00+00:00', '2026-12-22T00:00:00+00:00')"
            )
            cursor.execute('SELECT id, organization_id, projects, approved_members, assigned_members FROM mzs_demo_gap_ledger')
            before = cursor.fetchall()
            assert before[0][0] == 1
            assert before[0][2] == '{"1": {"inner_ids": [1]}}'
        # An empty merge migration performs no schema or data operation.
        assert module.Migration.operations[0].__class__.__name__ == 'SeparateDatabaseAndState'
        with wrapper.cursor() as cursor:
            cursor.execute('SELECT id, organization_id, projects, approved_members, assigned_members FROM mzs_demo_gap_ledger')
            after = cursor.fetchall()
            assert after == before
    finally:
        wrapper.close()


def test_0018_rejects_deformed_legacy_ledger_schema_variants(tmp_path):
    import importlib.util

    from django.apps import apps as global_apps
    from django.db import connections
    from django.db.backends.sqlite3.base import DatabaseWrapper
    from django.db.migrations.state import ProjectState

    migration_path = Path(__file__).with_name('migrations') / '0018_demo_gap_ledger.py'
    spec = importlib.util.spec_from_file_location('gap_0018_schema_variants', migration_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    operation = module.Migration.operations[0].database_operations[0]

    db_file = tmp_path / 'schema-variants.sqlite3'
    settings_dict = dict(connections.databases['default'])
    settings_dict.update(
        {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': str(db_file),
            'OPTIONS': {},
        }
    )
    wrapper = DatabaseWrapper(settings_dict)
    wrapper.ensure_connection()
    state = ProjectState.from_apps(global_apps)

    def table_sql():
        with wrapper.cursor() as cursor:
            cursor.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='mzs_demo_gap_ledger'"
            )
            return cursor.fetchone()[0]

    def expect_reject(match):
        before = table_sql()
        with pytest.raises(ValueError, match=match):
            with wrapper.schema_editor() as editor:
                operation.database_forwards('mzs', editor, state, state)
        assert table_sql() == before

    try:
        with wrapper.cursor() as cursor:
            cursor.execute(
                'CREATE TABLE organization '
                '(id integer PRIMARY KEY AUTOINCREMENT, title varchar(1000) NOT NULL)'
            )
            cursor.execute("INSERT INTO organization (title) VALUES ('legacy-org')")
        with wrapper.schema_editor() as editor:
            operation.database_forwards('mzs', editor, state, state)
        with wrapper.cursor() as cursor:
            cursor.execute(
                'INSERT INTO mzs_demo_gap_ledger '
                '(organization_id, projects, approved_members, assigned_members, created_at, updated_at) '
                "VALUES (1, '{}', '{}', '[]', '2026-12-22', '2026-12-22')"
            )
            generated_id = cursor.lastrowid
        assert generated_id is not None

        # CTAS copy with only the organization unique index: no primary key,
        # no foreign key, and nullable columns.
        with wrapper.cursor() as cursor:
            cursor.execute(
                'CREATE TABLE mzs_demo_gap_ledger_copy AS '
                'SELECT * FROM mzs_demo_gap_ledger'
            )
            cursor.execute('DROP TABLE mzs_demo_gap_ledger')
            cursor.execute('ALTER TABLE mzs_demo_gap_ledger_copy RENAME TO mzs_demo_gap_ledger')
            cursor.execute(
                'CREATE UNIQUE INDEX mzs_demo_gap_ledger_organization_id_uniq '
                'ON mzs_demo_gap_ledger (organization_id)'
            )
        expect_reject('primary key')

        # Valid primary key/unique/not-null but missing organization foreign key.
        with wrapper.cursor() as cursor:
            cursor.execute('DROP TABLE mzs_demo_gap_ledger')
            cursor.execute(
                'CREATE TABLE mzs_demo_gap_ledger ('
                'id integer PRIMARY KEY AUTOINCREMENT NOT NULL, '
                'organization_id integer NOT NULL, '
                'role_id bigint, model_endpoint_id bigint, '
                "projects text NOT NULL, approved_members text NOT NULL, "
                "assigned_members text NOT NULL, created_at datetime NOT NULL, "
                'updated_at datetime NOT NULL, '
                'CONSTRAINT mzs_demo_gap_ledger_org_uniq UNIQUE (organization_id))'
            )
        expect_reject('foreign key')

        # Nullable organization_id is not a compatible one-to-one ownership key.
        with wrapper.cursor() as cursor:
            cursor.execute('DROP TABLE mzs_demo_gap_ledger')
            cursor.execute(
                'CREATE TABLE mzs_demo_gap_ledger ('
                'id integer PRIMARY KEY AUTOINCREMENT, '
                'organization_id integer NULL REFERENCES organization(id), '
                'role_id bigint, model_endpoint_id bigint, '
                "projects text NOT NULL, approved_members text NOT NULL, "
                "assigned_members text NOT NULL, created_at datetime NOT NULL, "
                'updated_at datetime NOT NULL, '
                'CONSTRAINT mzs_demo_gap_ledger_org_uniq UNIQUE (organization_id))'
            )
        expect_reject('nullable')

        # A text primary key cannot auto-generate integer ledger ids.
        with wrapper.cursor() as cursor:
            cursor.execute('DROP TABLE mzs_demo_gap_ledger')
            cursor.execute(
                'CREATE TABLE mzs_demo_gap_ledger ('
                'id text PRIMARY KEY NOT NULL, '
                'organization_id integer NOT NULL REFERENCES organization(id), '
                'role_id bigint, model_endpoint_id bigint, '
                "projects text NOT NULL, approved_members text NOT NULL, "
                "assigned_members text NOT NULL, created_at datetime NOT NULL, "
                'updated_at datetime NOT NULL, '
                'CONSTRAINT mzs_demo_gap_ledger_org_uniq UNIQUE (organization_id))'
            )
        expect_reject('auto-generate')
    finally:
        wrapper.close()


def test_migration_history_empty_old17_and_old18_upgrade():
    import os
    import subprocess
    import sys

    script = Path(__file__).with_name('verify_gap_migration_history.py')
    polluted_env = dict(os.environ)
    polluted_env.update(
        {
            'DJANGO_DB': 'postgresql',
            'DATABASE_NAME': '/tmp/mzs-history-parent-should-not-be-used.sqlite3',
            'LABEL_STUDIO_DATABASE_NAME': '/tmp/mzs-history-parent-ls.sqlite3',
            'HEARTEX_DATABASE_NAME': '/tmp/mzs-history-parent-he.sqlite3',
            'BASE_DATA_DIR': '/tmp/mzs-history-parent-data',
            'LABEL_STUDIO_BASE_DATA_DIR': '/tmp/mzs-history-parent-ls-data',
            'HEARTEX_BASE_DATA_DIR': '/tmp/mzs-history-parent-he-data',
            'POSTGRE_PORT': 'not-a-port',
            'MYSQL_PORT': 'not-a-port',
        }
    )
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
        env=polluted_env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'OK empty' in result.stdout
    assert 'OK old17' in result.stdout
    assert 'OK old18' in result.stdout
    assert 'OK old0020' in result.stdout
    assert 'OK old0020_nopk' in result.stdout


def test_sqlite_identity_tracks_connection_handle_through_atomic_swap_back(instance, tmp_path):
    import os
    import sqlite3
    from mzs.demo_gap_manifest import refresh_connection_identity

    root = tmp_path / 'swap-root'
    root.mkdir(mode=0o700)
    path = tmp_path / 'db.sqlite3'

    class FakeConnection:
        vendor = 'sqlite'
        in_atomic_block = False

        def __init__(self, name):
            self.settings_dict = {'NAME': str(name)}
            self.connection = None

        def ensure_connection(self):
            if self.connection is None:
                self.connection = sqlite3.connect(str(self.settings_dict['NAME']))

        def cursor(self):
            self.ensure_connection()
            return self.connection.cursor()

        def close(self):
            if self.connection is not None:
                self.connection.close()
                self.connection = None

    def make_db(target):
        connection = sqlite3.connect(str(target))
        connection.execute('CREATE TABLE t (x INTEGER)')
        connection.execute('INSERT INTO t VALUES (1)')
        connection.commit()
        connection.close()

    make_db(path)
    fake = FakeConnection(path)
    identity_a = database_instance_identity(fake)
    assert identity_a['file_id']

    backup_a = tmp_path / 'db-a.sqlite3'
    os.rename(path, backup_a)
    make_db(path)  # B occupies the same path
    identity_b = refresh_connection_identity(fake)[0]
    assert identity_b['file_id'] != identity_a['file_id']

    # Atomically swap A back while the old connection handle to B is still live.
    os.rename(path, tmp_path / 'db-b.sqlite3')
    os.rename(backup_a, path)
    old_handle_identity = database_instance_identity(fake)
    assert old_handle_identity['file_id'] == identity_b['file_id']
    assert not instance_identity_matches(identity_a, old_handle_identity)

    # A fresh connection sees A again, but the old handle is still bound to B.
    fresh = FakeConnection(path)
    assert database_instance_identity(fresh)['file_id'] == identity_a['file_id']


def test_ordinary_collection_refuses_missing_db_owner_marker(instance, settings):
    from django.core.management.base import CommandError
    from mzs.demo_gap_manifest import ROOT_OWNER_ACTION
    from mzs.access.models import AccessAudit

    org, _, _ = instance
    fill(org)
    root = Path(settings.MZS_DELIVERY_ROOT)
    AccessAudit.objects.filter(action=ROOT_OWNER_ACTION, object_id=0).delete()
    stale = root / 'staging-old'
    stale.mkdir()
    (stale / 'left.txt').write_text('keep me')
    old_time = time.time() - 200000
    os.utime(stale, (old_time, old_time))
    with pytest.raises(CommandError, match='database owner marker is missing'):
        call_command('mzs_collect_deliveries')
    assert stale.exists()
    assert not AccessAudit.objects.filter(action=ROOT_OWNER_ACTION, object_id=0).exists()


def test_ordinary_collection_refuses_uncommitted_root_marker(instance, settings):
    from django.core.management.base import CommandError
    from mzs.demo_gap_manifest import mark_root_owner_prepared

    org, _, _ = instance
    fill(org)
    root = Path(settings.MZS_DELIVERY_ROOT)
    mark_root_owner_prepared(root)
    stale = root / 'staging-old'
    stale.mkdir()
    old_time = time.time() - 200000
    os.utime(stale, (old_time, old_time))
    with pytest.raises(CommandError, match='not committed'):
        call_command('mzs_collect_deliveries')
    assert stale.exists()


def test_verified_delivery_root_rejects_fresh_connection_mismatch(instance, settings, monkeypatch):
    from django.core.management.base import CommandError
    import mzs.demo_gap_manifest as manifest_module
    from mzs.demo_gap_manifest import verified_delivery_root

    org, _, _ = instance
    fill(org)
    identity = manifest_database_instance()
    other = dict(identity)
    if identity['vendor'] == 'sqlite' and identity.get('memory'):
        other['connection_token'] = 'different-connection'
    elif identity['vendor'] == 'sqlite':
        other['file_id'] = '999:999'
    else:
        other['database_oid'] = int(identity.get('database_oid') or 1) + 1
        other['recovery_generation'] = f"{identity['system_id']}:{int(identity.get('timeline_id') or 1) + 1}:{other['database_oid']}"
    monkeypatch.setattr(
        manifest_module,
        'refresh_connection_identity',
        lambda connection: (other, None),
    )
    with pytest.raises(CommandError, match='refusing ordinary collection'):
        with verified_delivery_root(None, Path(settings.MZS_DELIVERY_ROOT)):
            pass


def test_commit_receipt_loss_with_probe_unavailable_preserves_prepared_owner(instance, monkeypatch):
    from django.conf import settings
    from django.db import DatabaseError
    import mzs.demo_gap_manifest as manifest_module
    from mzs.demo_gap_manifest import load_db_root_owner, read_root_owner

    org, _, _ = instance
    original_commit = connection._commit
    armed = {'value': True}

    def commit_then_raise():
        if armed['value']:
            armed['value'] = False
            original_commit()
            raise DatabaseError('injected receipt loss after commit')
        return original_commit()

    monkeypatch.setattr(connection, '_commit', commit_then_raise)
    original_refresh = manifest_module.refresh_connection_identity

    def refresh_fail_after_commit(db_connection):
        if not armed['value']:
            return None, 'injected probe reconnect failure'
        return original_refresh(db_connection)

    monkeypatch.setattr(manifest_module, 'refresh_connection_identity', refresh_fail_after_commit)
    with pytest.raises(DatabaseError, match='injected receipt loss'):
        fill(org)

    root = Path(settings.MZS_DELIVERY_ROOT)
    marker = read_root_owner(root)
    assert marker is not None
    assert marker['transaction_state'] == 'prepared'
    assert load_db_root_owner(org.pk) is not None

    manifest_dir = root / '.mzs-gap-fill-runs'
    manifests = list(manifest_dir.glob('*.json'))
    assert len(manifests) == 1
    data = json.loads(manifests[0].read_text(encoding='utf-8'))
    assert data['status'] == 'commit_unknown'
    assert data['phase'] == 'commit_unknown'
    artifact_keys = list(data['artifact_keys'])
    assert artifact_keys
    assert all(artifact_path(key).exists() for key in artifact_keys)

    reconciled = reconcile_command(org)
    assert data['run_id'] in reconciled['reconciled']['kept']
    assert not manifests[0].exists()
    assert read_root_owner(root)['transaction_state'] == 'committed'
    assert all(artifact_path(key).exists() for key in artifact_keys)


def test_commit_prepared_hard_exit_requires_controlled_discard(instance, settings):
    from mzs.demo_gap_manifest import read_root_owner

    org, _, _ = instance
    identity = manifest_database_instance()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"hard_exit": "commit_prepared"}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    manifest.mark_commit_prepared()
    root = Path(settings.MZS_DELIVERY_ROOT)
    write_root_owner(root, identity=identity, generation=manifest.data['root_generation'], state='prepared')

    result = reconcile_command(org)
    assert manifest.data['run_id'] in result['reconciled']['kept']
    assert result['reconciled']['warnings']
    assert path.exists()
    assert manifest.path.exists()
    assert read_root_owner(root)['transaction_state'] == 'prepared'

    output = StringIO()
    options = {
        'organization': org.pk,
        'expect_database': str(connection.settings_dict['NAME']),
        'expect_delivery_root': settings.MZS_DELIVERY_ROOT,
        'discard_manifest': manifest.data['run_id'],
        'stdout': output,
    }
    if connection.vendor == 'postgresql':
        options['expect_database_host'] = connection.settings_dict['HOST']
        options['expect_database_port'] = connection.settings_dict['PORT']
    call_command('mzs_fill_demo_gaps', **options)
    assert not path.exists()
    assert not manifest.path.exists()
    assert read_root_owner(root) is None


def test_old_manifest_missing_root_generation_retires_only_manifest(instance):
    org, _, _ = instance
    identity = manifest_database_instance()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"legacy": "committed"}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    manifest.data['schema_version'] = 3
    manifest.data['root_generation'] = None
    manifest._write()
    record_run_marker(org.pk, manifest.data['run_id'])

    result = reconcile_command(org)
    assert manifest.data['run_id'] in result['reconciled']['kept']
    assert result['reconciled']['warnings']
    assert not manifest.path.exists()
    assert path.read_bytes() == content


def test_old_manifest_missing_root_generation_without_commit_evidence_is_retained(instance):
    org, _, _ = instance
    identity = manifest_database_instance()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"legacy": "unknown"}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    manifest.data['schema_version'] = 3
    manifest.data['root_generation'] = None
    manifest._write()

    result = reconcile_command(org)
    assert manifest.data['run_id'] in result['reconciled']['kept']
    assert result['reconciled']['warnings']
    assert manifest.path.exists()
    assert path.exists()


def test_committed_root_db_owner_loss_does_not_rebuild_ownership(instance, settings):
    from mzs.demo_gap_manifest import (
        ROOT_OWNER_ACTION,
        load_db_root_owner,
        read_root_owner,
        validate_root_ownership,
    )
    from mzs.access.models import AccessAudit

    org, _, _ = instance
    fill(org)
    root = Path(settings.MZS_DELIVERY_ROOT)
    root_marker = read_root_owner(root)
    identity = root_marker['database_instance']
    generation = root_marker['root_generation']
    AccessAudit.objects.filter(action=ROOT_OWNER_ACTION, object_id=0).delete()
    assert load_db_root_owner(org.pk) is None
    assert not validate_root_ownership(org.pk, root, identity, for_write=True)['ok']

    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
        root_generation=generation,
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"committed": "db-owner-lost"}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    manifest.mark_committed()
    record_run_marker(org.pk, manifest.data['run_id'], root_generation=generation)

    result = reconcile_command(org)
    assert manifest.data['run_id'] in result['reconciled']['kept']
    assert result['reconciled']['warnings']
    assert manifest.path.exists()
    assert path.exists()
    assert load_db_root_owner(org.pk) is None
    assert read_root_owner(root)['transaction_state'] == 'committed'


def test_same_db_name_new_oid_is_rejected(instance, settings):
    from mzs.demo_gap_manifest import validate_root_ownership

    org, _, _ = instance
    root = Path(settings.MZS_DELIVERY_ROOT)
    identity_a = {
        'vendor': 'postgresql',
        'database': 'shared_db',
        'host': 'db-a.internal',
        'port': 5432,
        'system_id': 'cluster-a',
        'database_oid': 1001,
        'complete': True,
        'in_recovery': False,
        'recovery_generation': 'cluster-a:1:1001',
        'timeline_id': 1,
    }
    identity_b = dict(identity_a)
    identity_b['database_oid'] = 1002
    identity_b['recovery_generation'] = 'cluster-a:1:1002'
    assert not instance_identity_matches(identity_a, identity_b)
    write_root_owner(root, identity=identity_a, generation='gen-a', state='committed')
    assert not validate_root_ownership(org.pk, root, identity_b, for_write=True)['ok']

    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name='shared_db',
        database_vendor='postgresql',
        database_host='db-a.internal',
        database_port=5432,
        database_instance=identity_a,
        root_generation='gen-a',
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"owner": "old-oid"}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    result = reconcile_manifests(
        organization_id=org.pk,
        database_name='shared_db',
        database_vendor='postgresql',
        database_instance=identity_b,
        connection_refreshed=True,
    )
    assert manifest.data['run_id'] in result['kept']
    assert result['warnings']
    assert path.exists()
    assert manifest.path.exists()


def test_legacy_pg_manifest_archives_without_deleting_artifacts(instance):
    org, _, _ = instance
    current = {
        'vendor': 'postgresql',
        'database': 'shared_db',
        'host': 'db-a.internal',
        'port': 5432,
        'system_id': 'cluster-a',
        'database_oid': 1001,
        'complete': True,
        'in_recovery': False,
        'recovery_generation': 'cluster-a:1:1001',
        'timeline_id': 1,
    }
    legacy_identity = {
        'vendor': 'postgresql',
        'database': 'shared_db',
        'host': 'db-a.internal',
        'port': 5432,
        'system_id': 'cluster-a',
    }
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name='shared_db',
        database_vendor='postgresql',
        database_host='db-a.internal',
        database_port=5432,
        database_instance=legacy_identity,
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"legacy": "pg"}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    manifest.data['schema_version'] = 3
    manifest.data['root_generation'] = None
    manifest._write()

    result = reconcile_manifests(
        organization_id=org.pk,
        database_name='shared_db',
        database_vendor='postgresql',
        database_instance=current,
        connection_refreshed=True,
    )
    assert manifest.data['run_id'] in result['archived']
    assert not manifest.path.exists()
    assert path.read_bytes() == content
    assert (manifest.path.parent / 'archive' / manifest.path.name).exists()


def test_read_only_replica_reconcile_keeps_manifests(instance):
    org, _, _ = instance
    identity = manifest_database_instance()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"replica": true}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})
    replica = {
        'vendor': 'postgresql',
        'database': 'shared_db',
        'host': 'db-a.internal',
        'port': 5432,
        'system_id': 'cluster-a',
        'database_oid': 1001,
        'complete': True,
        'in_recovery': True,
        'recovery_generation': 'cluster-a:1:1001',
        'timeline_id': 1,
    }
    result = reconcile_manifests(
        organization_id=org.pk,
        database_name='shared_db',
        database_vendor='postgresql',
        database_instance=replica,
        connection_refreshed=True,
        read_only=True,
    )
    assert manifest.data['run_id'] in result['kept']
    assert result['warnings']
    assert manifest.path.exists()
    assert path.exists()


def test_snapshot_digest_is_fixed_at_staging_and_validated_after_publish(instance, monkeypatch):
    org, _, _ = instance
    baseline = state_snapshot()
    import mzs.demo_gap_builder as builder_module

    original_digest = builder_module.snapshot_content_digest
    calls = {'count': 0}

    def stale_second_digest(directory):
        calls['count'] += 1
        if calls['count'] == 1:
            return original_digest(directory)
        return '0' * 64

    monkeypatch.setattr(builder_module, 'snapshot_content_digest', stale_second_digest)
    with pytest.raises(Exception, match='snapshot content changed during publish'):
        fill(org)
    assert calls['count'] >= 2
    assert state_snapshot() == baseline


def test_first_run_os_exit_76_then_normal_fill_recovers(instance, settings, tmp_path):
    if connection.vendor != 'sqlite':
        pytest.skip('os._exit live child uses a SQLite database backup')
    import sqlite3
    import subprocess
    import sys
    import textwrap

    org, _, _ = instance
    parent_identity = manifest_database_instance()
    root = Path(settings.MZS_DELIVERY_ROOT)
    db_copy = tmp_path / 'hard-exit-copy.sqlite3'

    source = connection.connection
    assert source is not None
    destination = sqlite3.connect(str(db_copy))
    try:
        source.backup(destination)
    finally:
        destination.close()

    script = textwrap.dedent(
        '''
        import os
        import sys
        from io import StringIO

        os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.settings.label_studio')
        import django
        django.setup()

        from django.conf import settings
        from django.core.management import call_command
        from django.db import connections

        db_path, root_path, org_pk, identity_json = sys.argv[1:5]
        settings.DATABASES['default']['NAME'] = db_path
        settings.DATABASES['default']['ENGINE'] = 'django.db.backends.sqlite3'
        settings.DATABASES['default']['OPTIONS'] = {}
        settings.MZS_DELIVERY_ROOT = root_path
        settings.MZS_MODEL_ALLOWED_ORIGINS = []
        connections.databases['default']['NAME'] = db_path
        connections['default'].close()

        import json
        parent_identity = json.loads(identity_json)
        import mzs.demo_gap_manifest as manifest_module
        import mzs.demo_gap_builder as builder_module
        import mzs.management.commands.mzs_fill_demo_gaps as fill_command_module

        def fake_identity(connection):
            return dict(parent_identity)

        manifest_module.database_instance_identity = fake_identity
        fill_command_module.database_instance_identity = fake_identity

        original_deliver = builder_module.DemoGapBuilder.deliver
        calls = {'count': 0}

        def deliver_then_exit(self, corpus, project, tasks, spec):
            result = original_deliver(self, corpus, project, tasks, spec)
            calls['count'] += 1
            if calls['count'] == 1:
                sys.stdout.flush()
                os._exit(76)
            return result

        builder_module.DemoGapBuilder.deliver = deliver_then_exit

        call_command(
            'mzs_fill_demo_gaps',
            organization=int(org_pk),
            expect_database=db_path,
            expect_delivery_root=root_path,
            stdout=StringIO(),
        )
        '''
    )
    script_path = tmp_path / 'hard_exit_child.py'
    script_path.write_text(script, encoding='utf-8')
    env = os.environ.copy()
    label_studio_dir = str(Path(__file__).resolve().parents[1])
    env['PYTHONPATH'] = label_studio_dir + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    result = subprocess.run(
        [
            sys.executable,
            str(script_path),
            str(db_copy),
            str(root),
            str(org.pk),
            json.dumps(parent_identity),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=env,
        cwd=str(Path(__file__).resolve().parents[2]),
    )
    assert result.returncode == 76, result.stdout + result.stderr

    marker = read_root_owner(root)
    assert marker is not None
    assert marker['transaction_state'] == 'prepared'
    manifest_dir = root / '.mzs-gap-fill-runs'
    manifests = list(manifest_dir.glob('*.json'))
    assert len(manifests) == 1
    data = json.loads(manifests[0].read_text(encoding='utf-8'))
    assert data['phase'] == 'building'
    assert data['artifact_keys']
    assert all(artifact_path(key).exists() for key in data['artifact_keys'])

    reconciled = reconcile_command(org)
    assert data['run_id'] in reconciled['reconciled']['cleaned']
    assert not manifests[0].exists()
    assert read_root_owner(root) is None
    assert all(not artifact_path(key).exists() for key in data['artifact_keys'])

    filled = fill(org)
    assert len(filled['created_projects']) == 4
    assert read_root_owner(root)['transaction_state'] == 'committed'


def test_ordinary_collection_preserves_committed_gap_deliveries(instance, settings):
    org, _, _ = instance
    fill(org)
    root = Path(settings.MZS_DELIVERY_ROOT)
    delivery = Delivery.objects.first()
    delivery_dir = root / delivery.id.hex
    assert delivery_dir.exists()
    delivery_files = list(DeliveryFile.objects.filter(delivery=delivery))
    assert delivery_files
    for row in delivery_files:
        assert artifact_path(row.storage_key).exists()
    old_time = time.time() - 200000
    for path in [delivery_dir, *[artifact_path(row.storage_key).parent for row in delivery_files]]:
        os.utime(path, (old_time, old_time))
    stale = root / 'staging-old'
    stale.mkdir()
    (stale / 'x.txt').write_text('x')
    os.utime(stale, (old_time, old_time))

    call_command('mzs_collect_deliveries')

    assert stale.exists() is False
    assert delivery_dir.exists()
    for row in delivery_files:
        assert artifact_path(row.storage_key).exists()


def test_reconcile_and_collect_keep_foreign_root_owner_without_manifests(instance, settings):
    from django.core.management.base import CommandError
    from mzs.demo_gap_manifest import reconcile_manifests

    org, _, _ = instance
    root = Path(settings.MZS_DELIVERY_ROOT)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    (root / '.mzs-gap-fill-runs').mkdir(mode=0o700, exist_ok=True)
    current = manifest_database_instance()
    foreign = dict(current)
    if current.get('memory'):
        foreign['connection_token'] = 'foreign-database'
    elif current.get('vendor') == 'sqlite':
        foreign['file_id'] = '999:999'
    else:
        foreign['database_oid'] = int(current.get('database_oid') or 1) + 1
        foreign['recovery_generation'] = (
            f"{current.get('system_id')}:{int(current.get('timeline_id') or 1)}:{foreign['database_oid']}"
        )
    write_root_owner(root, identity=foreign, generation='foreign-generation', state='committed')

    result = reconcile_manifests(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=current,
        connection_refreshed=True,
    )
    assert result['scanned'] == 0
    assert result['warnings']
    assert read_root_owner(root) is not None
    assert (root / '.mzs-gap-fill-runs').exists()

    with pytest.raises(CommandError):
        call_command('mzs_collect_deliveries')
    assert read_root_owner(root) is not None


def test_reconcile_keeps_prepared_root_marker_without_manifest_or_db_owner(instance, settings):
    from mzs.demo_gap_manifest import reconcile_manifests

    org, _, _ = instance
    root = Path(settings.MZS_DELIVERY_ROOT)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    identity = manifest_database_instance()
    write_root_owner(root, identity=identity, generation='gen-no-manifest', state='prepared')
    result = reconcile_manifests(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
        connection_refreshed=True,
    )
    assert result['scanned'] == 0
    marker = read_root_owner(root)
    assert marker is not None
    assert marker['transaction_state'] == 'prepared'


def test_discard_on_committed_root_keeps_committed_owner_markers(instance, settings):
    from mzs.demo_gap_manifest import load_db_root_owner

    org, _, _ = instance
    fill(org)
    root = Path(settings.MZS_DELIVERY_ROOT)
    marker = read_root_owner(root)
    assert marker is not None and marker['transaction_state'] == 'committed'
    identity = manifest_database_instance()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
        root_generation=marker['root_generation'],
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = b'{"new-run": true}\n'
    path.write_bytes(content)
    manifest.register({key: hashlib.sha256(content).hexdigest()})

    result = discard_manifest(
        org.pk,
        manifest.data['run_id'],
        database_instance=identity,
    )
    assert result['discarded'] == manifest.data['run_id']
    assert not path.exists()
    assert not manifest.path.exists()
    kept = read_root_owner(root)
    assert kept is not None and kept['transaction_state'] == 'committed'
    assert load_db_root_owner(org.pk) is not None


def test_sqlite_identity_first_capture_after_atomic_swap_back(instance, tmp_path):
    import os
    import sqlite3

    from mzs.demo_gap_manifest import database_instance_identity

    root = tmp_path / 'swap-first-root'
    root.mkdir(mode=0o700)
    path = tmp_path / 'db.sqlite3'

    class FakeConnection:
        vendor = 'sqlite'
        in_atomic_block = False

        def __init__(self, name):
            self.settings_dict = {'NAME': str(name)}
            self.connection = None

        def ensure_connection(self):
            if self.connection is None:
                self.connection = sqlite3.connect(str(self.settings_dict['NAME']))

        def cursor(self):
            self.ensure_connection()
            return self.connection.cursor()

    def make_db(target):
        db = sqlite3.connect(str(target))
        db.execute('CREATE TABLE t (x INTEGER)')
        db.execute('INSERT INTO t VALUES (1)')
        db.commit()
        db.close()

    make_db(path)
    old_stat = os.stat(path)
    conn = FakeConnection(path)
    conn.ensure_connection()

    backup_a = tmp_path / 'db-a.sqlite3'
    os.rename(path, backup_a)
    make_db(path)  # B occupies the same path before the first identity read.
    new_stat = os.stat(path)

    identity = database_instance_identity(conn)
    assert identity['file_id'] == f'{old_stat.st_dev}:{old_stat.st_ino}'
    assert identity['file_id'] != f'{new_stat.st_dev}:{new_stat.st_ino}'
    conn.connection.close()


def test_snapshot_replacement_between_conversion_and_digest_is_rejected(instance, monkeypatch):
    import mzs.demo_gap_builder as builder_module

    org, _, _ = instance
    baseline = state_snapshot()
    original_convert = builder_module.artifacts.convert

    def convert_then_replace(delivery, snapshot, work):
        result = original_convert(delivery, snapshot, work)
        original_snapshot = Path(work) / 'snapshot'
        (original_snapshot / 'tasks.json').write_bytes(
            b'[{"id": 999999, "annotations": []}]'
        )
        return result

    monkeypatch.setattr(builder_module.artifacts, 'convert', convert_then_replace)
    with pytest.raises(Exception, match='snapshot content changed during publish'):
        fill(org)
    assert state_snapshot() == baseline


def test_0018_rejects_int_primary_key_and_partial_unique_org_index(tmp_path):
    import importlib.util

    from django.apps import apps as global_apps
    from django.db import connections
    from django.db.backends.sqlite3.base import DatabaseWrapper
    from django.db.migrations.state import ProjectState

    migration_path = Path(__file__).with_name('migrations') / '0018_demo_gap_ledger.py'
    spec = importlib.util.spec_from_file_location('gap_0018_pk_variants', migration_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    operation = module.Migration.operations[0].database_operations[0]

    db_file = tmp_path / 'pk-variants.sqlite3'
    settings_dict = dict(connections.databases['default'])
    settings_dict.update(
        {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': str(db_file),
            'OPTIONS': {},
        }
    )
    wrapper = DatabaseWrapper(settings_dict)
    wrapper.ensure_connection()
    state = ProjectState.from_apps(global_apps)

    def expect_reject(match):
        with pytest.raises(ValueError, match=match):
            with wrapper.schema_editor() as editor:
                operation.database_forwards('mzs', editor, state, state)

    try:
        with wrapper.cursor() as cursor:
            cursor.execute(
                'CREATE TABLE organization '
                '(id integer PRIMARY KEY AUTOINCREMENT, title varchar(1000) NOT NULL)'
            )
            cursor.execute("INSERT INTO organization (title) VALUES ('legacy-org')")
            cursor.execute(
                'CREATE TABLE mzs_demo_gap_ledger ('
                'id INT NOT NULL PRIMARY KEY, '
                'organization_id integer NOT NULL REFERENCES organization(id), '
                'role_id bigint, model_endpoint_id bigint, '
                "projects text NOT NULL, approved_members text NOT NULL, "
                "assigned_members text NOT NULL, created_at datetime NOT NULL, "
                'updated_at datetime NOT NULL, '
                'CONSTRAINT mzs_demo_gap_ledger_org_uniq UNIQUE (organization_id))'
            )
        expect_reject('auto-generate|rowid')

        with wrapper.cursor() as cursor:
            cursor.execute('DROP TABLE mzs_demo_gap_ledger')
            cursor.execute(
                'CREATE TABLE mzs_demo_gap_ledger ('
                'id integer PRIMARY KEY AUTOINCREMENT NOT NULL, '
                'organization_id integer NOT NULL REFERENCES organization(id), '
                'role_id bigint, model_endpoint_id bigint, '
                "projects text NOT NULL, approved_members text NOT NULL, "
                "assigned_members text NOT NULL, created_at datetime NOT NULL, "
                'updated_at datetime NOT NULL)'
            )
            cursor.execute(
                'CREATE UNIQUE INDEX mzs_demo_gap_ledger_org_partial '
                'ON mzs_demo_gap_ledger (organization_id) '
                'WHERE organization_id IS NOT NULL'
            )
        expect_reject('partial unique')
    finally:
        wrapper.close()


def test_0018_pg_rejects_no_serial_default_and_partial_unique_org_index(instance):
    if connection.vendor != 'postgresql':
        pytest.skip('PostgreSQL-only ledger schema probe')

    import importlib.util
    from types import SimpleNamespace

    from django.apps import apps as global_apps

    migration_path = Path(__file__).with_name('migrations') / '0018_demo_gap_ledger.py'
    spec = importlib.util.spec_from_file_location('gap_0018_pg_variants', migration_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    ensure = module.ensure_demo_gap_ledger_table

    probe = 'mzs_demo_gap_ledger_probe'
    org_table = Organization._meta.db_table
    q_probe = connection.ops.quote_name(probe)
    q_org = connection.ops.quote_name(org_table)
    q_uniq = connection.ops.quote_name('mzs_demo_gap_ledger_probe_org_uniq')

    def create_table(*, unique=True):
        with connection.cursor() as cursor:
            cursor.execute(f'DROP TABLE IF EXISTS {q_probe}')
            unique_sql = f', CONSTRAINT {q_uniq} UNIQUE (organization_id)' if unique else ''
            cursor.execute(
                f'CREATE TABLE {q_probe} ('
                'id serial PRIMARY KEY, '
                f'organization_id bigint NOT NULL REFERENCES {q_org} (id), '
                'role_id bigint NULL, model_endpoint_id bigint NULL, '
                'projects jsonb NOT NULL, approved_members jsonb NOT NULL, '
                'assigned_members jsonb NOT NULL, '
                'created_at timestamp with time zone NOT NULL, '
                'updated_at timestamp with time zone NOT NULL'
                f'{unique_sql})'
            )

    def check():
        ensure(
            global_apps,
            SimpleNamespace(connection=connection),
            table=probe,
        )

    try:
        create_table()
        with connection.cursor() as cursor:
            cursor.execute(f'ALTER TABLE {q_probe} ALTER COLUMN id DROP DEFAULT')
        with pytest.raises(ValueError, match='auto-generated'):
            check()

        create_table(unique=False)
        with connection.cursor() as cursor:
            cursor.execute(
                f'CREATE UNIQUE INDEX mzs_demo_gap_ledger_probe_org_partial '
                f'ON {q_probe} (organization_id) WHERE organization_id IS NOT NULL'
            )
        with pytest.raises(ValueError, match='partial unique'):
            check()
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f'DROP TABLE IF EXISTS {q_probe}')


def test_r8_discard_preserves_historical_prepared_owner_and_artifacts(instance, settings):
    from mzs.demo_gap_manifest import load_db_root_owner, read_root_owner

    org, _, _ = instance
    fill(org)
    root = Path(settings.MZS_DELIVERY_ROOT)
    marker = read_root_owner(root)
    assert marker is not None and marker['transaction_state'] == 'committed'
    identity = manifest_database_instance()
    # Simulate the historical R6 state: an established root downgraded to
    # prepared with a new commit_prepared manifest.
    write_root_owner(
        root,
        identity=marker['database_instance'],
        generation=marker['root_generation'],
        state='prepared',
    )
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
        root_generation=marker['root_generation'],
    )
    paths = []
    for index in range(6):
        key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
        path = artifact_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f'{{"historical": {index}}}\n'.encode())
        manifest.register({key: hashlib.sha256(path.read_bytes()).hexdigest()})
        paths.append(path)
    manifest.mark_commit_prepared()

    result = discard_manifest(org.pk, manifest.data['run_id'], database_instance=identity)
    assert result['discarded'] is None
    assert result['warnings']
    assert all(path.exists() for path in paths)
    assert manifest.path.exists()
    kept = read_root_owner(root)
    assert kept is not None
    assert kept['transaction_state'] == 'prepared'
    assert load_db_root_owner(org.pk) is not None


def test_r8_discard_repairs_prepared_owner_only_when_commit_is_proven(instance, settings):
    from mzs.demo_gap_manifest import load_db_root_owner, read_root_owner

    org, _, _ = instance
    fill(org)
    root = Path(settings.MZS_DELIVERY_ROOT)
    marker = read_root_owner(root)
    identity = manifest_database_instance()
    write_root_owner(
        root,
        identity=marker['database_instance'],
        generation=marker['root_generation'],
        state='prepared',
    )
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
        root_generation=marker['root_generation'],
    )
    key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
    path = artifact_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'{"proven": true}\n')
    manifest.register({key: hashlib.sha256(path.read_bytes()).hexdigest()})
    record_run_marker(org.pk, manifest.data['run_id'], root_generation=marker['root_generation'])

    result = discard_manifest(org.pk, manifest.data['run_id'], database_instance=identity)
    assert result['discarded'] is None
    assert path.exists()
    assert manifest.path.exists()
    kept = read_root_owner(root)
    assert kept is not None and kept['transaction_state'] == 'committed'
    assert load_db_root_owner(org.pk) is not None


def test_r8_ordinary_collection_respects_active_manifest_keys(instance, settings):
    org, _, _ = instance
    fill(org)
    root = Path(settings.MZS_DELIVERY_ROOT)
    marker = read_root_owner(root)
    identity = manifest_database_instance()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
        root_generation=marker['root_generation'],
    )
    protected_paths = []
    old_time = time.time() - 200000
    for index in range(6):
        key = f'{uuid.uuid4().hex}/snapshot-{uuid.uuid4().hex}/snapshot.json'
        path = artifact_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f'{{"active": {index}}}\n'.encode())
        manifest.register({key: hashlib.sha256(path.read_bytes()).hexdigest()})
        os.utime(path.parent, (old_time, old_time))
        protected_paths.append(path)
    manifest.mark_commit_unknown(RuntimeError('r8 keep active manifest'))

    stale_delivery = root / uuid.uuid4().hex
    stale_sub = stale_delivery / 'snapshot-stale'
    stale_sub.mkdir(parents=True)
    (stale_sub / 'snapshot.json').write_bytes(b'{}')
    os.utime(stale_sub, (old_time, old_time))

    call_command('mzs_collect_deliveries')

    assert all(path.exists() for path in protected_paths)
    assert manifest.path.exists()
    assert not stale_sub.exists()


def test_r8_ordinary_collection_rejects_pending_manifest(instance, settings):
    from django.core.management.base import CommandError

    org, _, _ = instance
    fill(org)
    root = Path(settings.MZS_DELIVERY_ROOT)
    marker = read_root_owner(root)
    identity = manifest_database_instance()
    manifest = GapFillManifest.start(
        organization_id=org.pk,
        database_name=manifest_database_name(),
        database_vendor=connection.vendor,
        database_instance=identity,
        root_generation=marker['root_generation'],
    )
    manifest.data['status'] = 'pending'
    manifest._write()

    with pytest.raises(CommandError, match='pending or unknown state'):
        call_command('mzs_collect_deliveries')
    assert manifest.path.exists()


def test_r8_sqlite_empty_file_and_two_handles_bind_their_own_inodes(tmp_path):
    import os
    import sqlite3

    from mzs.demo_gap_manifest import database_instance_identity

    class FakeConnection:
        vendor = 'sqlite'
        in_atomic_block = False

        def __init__(self, name):
            self.settings_dict = {'NAME': str(name)}
            self.connection = None

        def ensure_connection(self):
            if self.connection is None:
                self.connection = sqlite3.connect(str(self.settings_dict['NAME']))

    empty = tmp_path / 'empty.sqlite3'
    empty.touch()
    other = tmp_path / 'other.sqlite3'
    other_conn = sqlite3.connect(str(other))
    other_conn.execute('CREATE TABLE t (x INTEGER)')
    other_conn.commit()
    other_conn.close()

    empty_conn = FakeConnection(empty)
    other_fake = FakeConnection(other)
    empty_identity = database_instance_identity(empty_conn)
    other_identity = database_instance_identity(other_fake)
    assert empty_identity['complete'] is True
    assert other_identity['complete'] is True
    assert empty_identity['file_id'] == f'{empty.stat().st_dev}:{empty.stat().st_ino}'
    assert other_identity['file_id'] == f'{other.stat().st_dev}:{other.stat().st_ino}'
    assert empty_identity['file_id'] != other_identity['file_id']
    empty_conn.connection.close()
    other_fake.connection.close()


def test_r8_sqlite_unsupported_handle_binding_is_incomplete(tmp_path, monkeypatch):
    import sqlite3

    import mzs.demo_gap_manifest as manifest_module
    from mzs.demo_gap_manifest import database_instance_identity

    class FakeConnection:
        vendor = 'sqlite'
        in_atomic_block = False

        def __init__(self, name):
            self.settings_dict = {'NAME': str(name)}
            self.connection = sqlite3.connect(str(name))

        def ensure_connection(self):
            return None

    path = tmp_path / 'db.sqlite3'
    fake = FakeConnection(path)
    monkeypatch.setattr(manifest_module, '_sqlite_file_control_function', lambda: None)
    identity = database_instance_identity(fake)
    assert identity['complete'] is False
    assert identity.get('identity_error')
    fake.connection.close()


def test_r8_legacy_pg_owner_requires_explicit_approval(instance, settings):
    from mzs.demo_gap_manifest import load_db_root_owner, migrate_legacy_pg_root_owner

    org, _, _ = instance
    root = Path(settings.MZS_DELIVERY_ROOT)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    legacy = {
        'vendor': 'postgresql',
        'database': 'shared_db',
        'host': 'db-a.internal',
        'port': 5432,
        'system_id': 'cluster-a',
        'timeline_id': 1,
        'recovery_generation': 'cluster-a:1',
    }
    current = {
        'vendor': 'postgresql',
        'database': 'shared_db',
        'host': 'db-a.internal',
        'port': 5432,
        'system_id': 'cluster-a',
        'database_oid': 1001,
        'complete': True,
        'in_recovery': False,
        'recovery_generation': 'cluster-a:1:1001',
        'timeline_id': 1,
    }
    write_root_owner(root, identity=legacy, generation='gen-legacy', state='committed')
    ensure_db_root_owner(org.pk, legacy, 'gen-legacy')
    before_root = read_root_owner(root)
    before_db = load_db_root_owner(org.pk)

    assert migrate_legacy_pg_root_owner(org.pk, root, current) is False
    assert read_root_owner(root) == before_root
    assert load_db_root_owner(org.pk) == before_db


def test_r8_snapshot_replacement_of_frozen_conversion_input_is_rejected(instance, monkeypatch):
    import mzs.demo_gap_builder as builder_module

    org, _, _ = instance
    baseline = state_snapshot()
    original_convert = builder_module.artifacts.convert

    def convert_then_replace_frozen(delivery, snapshot, work):
        result = original_convert(delivery, snapshot, work)
        (Path(snapshot) / 'tasks.json').write_bytes(
            b'[{"id": 999999, "annotations": []}]'
        )
        return result

    monkeypatch.setattr(builder_module.artifacts, 'convert', convert_then_replace_frozen)
    with pytest.raises(Exception, match='snapshot content changed during publish'):
        fill(org)
    assert state_snapshot() == baseline


def test_r8_0018_rejects_commented_desc_pk_and_accepts_extra_partial_index(tmp_path):
    import importlib.util

    from django.apps import apps as global_apps
    from django.db import connections
    from django.db.backends.sqlite3.base import DatabaseWrapper
    from django.db.migrations.state import ProjectState

    migration_path = Path(__file__).with_name('migrations') / '0018_demo_gap_ledger.py'
    spec = importlib.util.spec_from_file_location('gap_0018_r8_variants', migration_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    operation = module.Migration.operations[0].database_operations[0]

    db_file = tmp_path / 'pk-variants-r8.sqlite3'
    settings_dict = dict(connections.databases['default'])
    settings_dict.update(
        {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': str(db_file),
            'OPTIONS': {},
        }
    )
    wrapper = DatabaseWrapper(settings_dict)
    wrapper.ensure_connection()
    state = ProjectState.from_apps(global_apps)

    def create_org():
        with wrapper.cursor() as cursor:
            cursor.execute(
                'CREATE TABLE organization '
                '(id integer PRIMARY KEY AUTOINCREMENT, title varchar(1000) NOT NULL)'
            )

    def create_ledger(*, id_ddl, extra_unique=''):
        with wrapper.cursor() as cursor:
            cursor.execute('DROP TABLE IF EXISTS mzs_demo_gap_ledger')
            cursor.execute(
                'CREATE TABLE mzs_demo_gap_ledger ('
                f'{id_ddl}, '
                'organization_id integer NOT NULL REFERENCES organization(id), '
                'role_id bigint, model_endpoint_id bigint, '
                "projects text NOT NULL, approved_members text NOT NULL, "
                "assigned_members text NOT NULL, created_at datetime NOT NULL, "
                'updated_at datetime NOT NULL, '
                'CONSTRAINT mzs_demo_gap_ledger_org_uniq UNIQUE (organization_id)'
                f'{extra_unique})'
            )

    def check():
        with wrapper.schema_editor() as editor:
            operation.database_forwards('mzs', editor, state, state)

    try:
        create_org()
        create_ledger(
            id_ddl=(
                'id INTEGER NOT NULL PRIMARY KEY /* prior schema format */ DESC'
            )
        )
        with pytest.raises(ValueError, match='auto-generate|rowid'):
            check()

        create_ledger(
            id_ddl='id integer NOT NULL PRIMARY KEY AUTOINCREMENT',
            extra_unique=(
                ', CONSTRAINT mzs_demo_gap_ledger_org_uniq_full UNIQUE (organization_id)'
            ),
        )
        with wrapper.cursor() as cursor:
            cursor.execute(
                'CREATE UNIQUE INDEX mzs_demo_gap_ledger_org_partial '
                'ON mzs_demo_gap_ledger (organization_id) '
                'WHERE organization_id IS NOT NULL'
            )
        check()
    finally:
        wrapper.close()
