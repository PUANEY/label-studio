import csv
import hashlib
import json
import shutil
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
from mzs.demo_gap_manifest import GapFillManifest, database_instance_identity, reconcile_manifests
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
    }
    identity_b = {
        'vendor': 'postgresql',
        'database': 'shared_db',
        'host': 'db-b.internal',
        'port': 5432,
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
    with pytest.raises(DatabaseError, match='receipt loss after commit'):
        fill(org)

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

    result = reconcile_command(org)
    assert data['run_id'] in result['reconciled']['kept']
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
