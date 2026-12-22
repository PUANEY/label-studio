import hashlib
import json
import zipfile
from io import BytesIO, StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command, get_commands
from django.core.management.base import CommandError
from django.db import connection, transaction
from mzs.access.models import MemberAccess, Menu
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.delivery.storage import artifact_path
from mzs.demo_models import DemoSeed
from mzs.jobs.models import TERMINAL, DispatchState, Job, State
from mzs.model_registry.models import CheckStatus, ModelEndpoint, ProjectModelBinding
from mzs.prelabel.models import PrelabelOutput
from mzs.project_ops.models import PrelabelPolicy, ProjectProfile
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
    # Authorization must work for the existing account without mutating it in the seed.
    access, _ = MemberAccess.objects.get_or_create(member=org.organizationmember_set.get(user=admin))
    access.roles.add(org.role_set.get(key='admin'))
    project = Project.objects.create(title='用户已有项目', organization=org, created_by=admin)
    Task.objects.create(project=project, data={'text': '既有任务'})
    return org, admin, project


def seed(org, *, delivery_root=None, **kwargs):
    from django.conf import settings

    assert 'mzs_seed_demo' in get_commands(), 'the demo management command must be installed'
    output = StringIO()
    kwargs.setdefault('expect_database', str(connection.settings_dict['NAME']))
    if connection.vendor == 'postgresql':
        kwargs.setdefault('expect_database_host', connection.settings_dict['HOST'])
        kwargs.setdefault('expect_database_port', connection.settings_dict['PORT'])
    call_command(
        'mzs_seed_demo',
        organization=org.pk,
        expect_delivery_root=delivery_root or settings.MZS_DELIVERY_ROOT,
        stdout=output,
        **kwargs,
    )
    return output.getvalue()


def test_demo_chain_and_downloads(instance):
    org, admin, existing = instance
    menu_before = list(Menu.objects.filter(organization=org).values())
    baseline_admin = admin.password
    seed(org)
    count_before = list(Task.objects.values_list('pk', flat=True).order_by('pk'))
    seed(org)
    assert list(Task.objects.values_list('pk', flat=True).order_by('pk')) == count_before
    projects = annotated_projects(org.pk).exclude(pk=existing.pk)
    assert sorted((status_of(p), p.mzs_total) for p in projects) == [
        ('completed', 16),
        ('in_progress', 18),
        ('pending', 12),
    ]
    assert Task.objects.filter(project__in=projects).count() == 46
    assert Annotation.objects.filter(project__in=projects, was_cancelled=False).count() == 26
    assert Annotation.objects.filter(project__in=projects, was_cancelled=True).count() == 2
    assert AnnotationDraft.objects.filter(task__project__in=projects).count() == 2
    assert ProjectMember.objects.filter(project__in=projects).exists()
    assert ModelEndpoint.objects.filter(organization=org).count() == 4
    assert ProjectModelBinding.objects.filter(organization=org).count() == 3
    assert not ModelEndpoint.objects.filter(organization=org, checks__status=CheckStatus.SUCCEEDED).exists()
    assert (
        Prediction.objects.filter(project__in=projects).count()
        == PrelabelOutput.objects.filter(project__in=projects).count()
    )
    for output in PrelabelOutput.objects.select_related('prediction', 'job_item__job'):
        assert output.prediction.task_id == output.task_id == output.job_item.task_id
        assert output.job_item.job.project_id == output.project_id
        assert output.prediction.model_version == output.model_version
    assert set(Job.objects.filter(org=org).values_list('state', flat=True)) == {
        State.SUCCEEDED,
        State.FAILED,
        State.CANCELED,
    }
    assert not Job.objects.filter(org=org).exclude(state__in=TERMINAL).exists()
    for job in Job.objects.filter(org=org):
        assert job.items.count() == job.total
        assert job.processed == job.succeeded + job.failed + job.skipped
        assert job.jobaudit_set.filter(state=job.state).exists()
        assert set(job.outbox.values_list('dispatch_status', flat=True)) == {DispatchState.CLOSED}
    client = APIClient()
    client.force_authenticate(admin)
    overview = client.get('/api/mzs/v1/overview').json()
    assert overview['project_count'] == 4 and overview['task_count'] == 47
    assert overview['finished_task_count'] == Task.objects.filter(project__organization=org, is_labeled=True).count()
    assert overview['pending_task_count'] == 47 - overview['finished_task_count']
    assert (overview['annotation_count'], overview['model_count'], overview['delivery_count']) == (26, 4, 4)
    annotator = get_user_model().objects.get(first_name='陈思宁')
    assert annotator.get_token() is None
    client.force_authenticate(annotator)
    restricted = client.get('/api/mzs/v1/overview').json()
    assert (restricted['model_count'], restricted['delivery_count']) == (None, None)
    client.force_authenticate(admin)
    deliveries = client.get('/api/mzs/v1/deliveries').json()['results']
    assert len(deliveries) == 4
    assert DeliveryFile.objects.filter(delivery__org=org).count() == 8
    for result in deliveries:
        package_response = client.get(result['package']['download_path'])
        manifest_response = client.get(result['manifest']['download_path'])
        assert package_response.status_code == manifest_response.status_code == 200
        package = b''.join(package_response.streaming_content)
        manifest = json.loads(b''.join(manifest_response.streaming_content))
        assert manifest['project_id'] == result['project_id']
        assert manifest['task_count'] == result['task_count']
        assert manifest['package']['sha256'] == hashlib.sha256(package).hexdigest()
        if result['format'] == 'JSON':
            if zipfile.is_zipfile(BytesIO(package)):
                with zipfile.ZipFile(BytesIO(package)) as archive:
                    package = archive.read(next(n for n in archive.namelist() if n.endswith('.json')))
            rows = json.loads(package)
            delivery = Delivery.objects.get(pk=result['id'])
            assert {row['id'] for row in rows} == set(delivery.job.items.values_list('task_id', flat=True))
            assert all(
                row['annotations']
                and all(not a['was_cancelled'] and 'prediction' not in a for a in row['annotations'])
                for row in rows
            )
    other_org = Organization.objects.create(title='另一组织')
    outsider = get_user_model().objects.create_superuser(
        'outsider@example.com', 'test-only', active_organization=other_org
    )
    other_org.add_user(outsider)
    other_access, _ = MemberAccess.objects.get_or_create(member=other_org.organizationmember_set.get(user=outsider))
    other_access.roles.add(other_org.role_set.get(key='admin'))
    for actor, expected_status in ((annotator, 403), (outsider, 404)):
        client.force_authenticate(actor)
        for kind in ('package', 'manifest'):
            assert client.get(deliveries[0][kind]['download_path']).status_code == expected_status
    client.force_authenticate(admin)
    for job in Job.objects.filter(org=org).exclude(state=State.SUCCEEDED):
        response = client.post(
            f'/api/mzs/v1/jobs/{job.pk}/actions',
            {'action': 'retry'},
            format='json',
            HTTP_IDEMPOTENCY_KEY='demo-must-not-retry',
            HTTP_IF_MATCH=f'"{job.version}"',
        )
        assert response.status_code == 409 and job.outbox.count() == 1
    assert list(Menu.objects.filter(organization=org).values()) == menu_before
    admin.refresh_from_db()
    assert admin.password == baseline_admin
    assert org.organizationmember_set.count() == 9
    assert all(not member.user.has_usable_password() for member in org.organizationmember_set.exclude(user=admin))


def test_reset_refuses_unowned_child_then_rebuilds_only_demo(instance):
    org, admin, existing = instance
    seed(org)
    demo_project = Project.objects.filter(organization=org).exclude(pk=existing.pk).first()
    delivery_paths = [artifact_path(key) for key in DeliveryFile.objects.values_list('storage_key', flat=True)]
    added = Task.objects.create(project=demo_project, data={'text': '用户手工增加，不能删除'})
    with pytest.raises(CommandError, match='unowned'):
        seed(org, reset=True)
    assert Task.objects.filter(pk=added.pk).exists()
    assert all(path.is_file() for path in delivery_paths)
    added.delete()
    seed(org, reset=True)
    assert Project.objects.filter(pk=existing.pk).exists() and existing.tasks.count() == 1
    assert not Project.objects.filter(pk=demo_project.pk).exists()
    assert Task.objects.filter(project__organization=org).count() == 47
    assert all(not path.exists() for path in delivery_paths)


def test_reset_refuses_replacement_binding(instance):
    org, _, _ = instance
    seed(org)
    binding = ProjectModelBinding.objects.filter(organization=org).first()
    project = binding.project
    binding.delete()
    replacement = ModelEndpoint.objects.filter(organization=org, model_key='demo-baseline').get()
    ProjectModelBinding.objects.create(
        project=project, organization=org, model_endpoint=replacement, validated_endpoint_revision=1
    )
    with pytest.raises(CommandError, match='unowned replacement'):
        seed(org, reset=True)
    assert ProjectModelBinding.objects.get(project=project).model_endpoint_id == replacement.pk


def test_reset_refuses_unowned_job_and_in_place_rebinding(instance):
    org, _, existing = instance
    seed(org)
    binding = ProjectModelBinding.objects.filter(organization=org).first()
    external_job = Job.objects.create(org=org, project_id=binding.pk, number='external-job', kind='prelabel')
    with pytest.raises(CommandError, match='unowned mzs.Job'):
        seed(org, reset=True)
    assert Job.objects.filter(pk=external_job.pk).exists()
    external_job.delete()
    original = binding.model_endpoint
    external_model = ModelEndpoint.objects.create(organization=org, name='用户新增模型')
    ProjectModelBinding.objects.filter(pk=binding.pk).update(model_endpoint=external_model)
    with pytest.raises(CommandError, match='bound to an unowned model'):
        seed(org, reset=True)
    assert ProjectModelBinding.objects.get(pk=binding.pk).model_endpoint_id == external_model.pk
    ProjectModelBinding.objects.filter(pk=binding.pk).update(model_endpoint=original)
    assert Project.objects.filter(pk=existing.pk).exists()


@pytest.mark.parametrize('record', [Project, ModelEndpoint])
def test_reset_refuses_rows_moved_to_another_organization(instance, record):
    org, _, existing = instance
    seed(org)
    foreign_org = Organization.objects.create(title='另一组织')
    row = record.objects.filter(organization=org).exclude(pk=existing.pk if record is Project else None).last()
    record.objects.filter(pk=row.pk).update(organization=foreign_org)
    saved_keys = list(DeliveryFile.objects.values_list('storage_key', flat=True))
    with pytest.raises(CommandError, match='Reset refused'):
        seed(org, reset=True)
    assert record.objects.get(pk=row.pk).organization_id == foreign_org.pk
    assert all(artifact_path(key).is_file() for key in saved_keys)


@pytest.mark.parametrize('model', [ProjectProfile, PrelabelPolicy])
def test_reset_refuses_identical_replacement_with_same_primary_key(instance, model):
    org, _, _ = instance
    seed(org)
    before = model.objects.filter(project__organization=org).values().first()
    model.objects.filter(pk=before['project_id']).delete()
    model.objects.create(**before)
    with pytest.raises(CommandError, match='unowned replacement'):
        seed(org, reset=True)
    assert model.objects.get(pk=before['project_id']).project.organization_id == org.pk


@pytest.mark.parametrize('drift', ['unknown_file', 'external_reference', 'changed_file'])
def test_reset_refuses_unowned_delivery_artifacts(instance, drift):
    org, _, _ = instance
    seed(org)
    file = DeliveryFile.objects.first()
    path = artifact_path(file.storage_key)
    if drift == 'unknown_file':
        unknown = path.parent / 'operator-note.txt'
        unknown.write_text('keep me')
    elif drift == 'changed_file':
        path.write_text('operator replacement')
    else:
        other_org = Organization.objects.create(title='另一组织')
        other_job = Job.objects.create(org=other_org, number='other', kind='delivery')
        other_delivery = Delivery.objects.create(
            org=other_org, job=other_job, project_id=987654, task_count=0, selection={}, include_media=False
        )
        attrs = {key: value for key, value in vars(file).items() if key not in {'id', 'delivery_id', '_state'}}
        DeliveryFile.objects.create(delivery=other_delivery, **attrs)
    with pytest.raises(CommandError, match='Demo seed integrity check failed'):
        seed(org)
    with pytest.raises(CommandError, match='Reset refused'):
        seed(org, reset=True)
    assert path.is_file()
    if drift == 'unknown_file':
        assert unknown.read_text() == 'keep me'
    elif drift == 'changed_file':
        assert path.read_text() == 'operator replacement'


def test_unchanged_refuses_missing_task(instance):
    org, _, existing = instance
    seed(org)
    Task.objects.filter(project__organization=org).exclude(project=existing).last().delete()
    with pytest.raises(CommandError, match='Demo seed'):
        seed(org)


def test_legacy_ledger_is_not_adopted(instance):
    org, _, _ = instance
    seed(org)
    ledger = DemoSeed.objects.get(organization=org)
    ledger.claims.all().delete()
    ledger.artifact_keys = sorted({key.rsplit('/', 1)[0] for key in ledger.artifact_keys})
    ledger.save(update_fields=['artifact_keys'])
    for reset in (True, False):
        with pytest.raises(CommandError, match='legacy ledger'):
            seed(org, reset=reset)
    assert all(artifact_path(key).is_dir() for key in ledger.artifact_keys)


def test_reset_rollback_preserves_previous_seed_and_allows_retry(instance, settings, monkeypatch):
    from pathlib import Path

    from mzs.demo_builder import DemoBuilder

    org, _, _ = instance
    seed(org)
    ledger = DemoSeed.objects.get(organization=org)
    claim_count = ledger.claims.count()
    before = sorted(path for path in Path(settings.MZS_DELIVERY_ROOT).rglob('*'))
    build = DemoBuilder.build

    def fail_after_build(self):
        build(self)
        raise RuntimeError('failed rebuild')

    with monkeypatch.context() as patch:
        patch.setattr(DemoBuilder, 'build', fail_after_build)
        with pytest.raises(RuntimeError, match='failed rebuild'):
            seed(org, reset=True)
    assert ledger.claims.count() == claim_count
    assert sorted(Path(settings.MZS_DELIVERY_ROOT).rglob('*')) == before
    assert 'unchanged' in seed(org)
    assert 'reset' in seed(org, reset=True)
    assert all(not path.exists() for path in before)


def test_postgresql_requires_matching_endpoint(instance):
    if connection.vendor != 'postgresql':
        pytest.skip('PostgreSQL endpoint check')
    org, _, _ = instance
    for options, message in (
        ({'expect_database_host': None}, 'requires'),
        ({'expect_database_host': 'another-host'}, 'mismatch'),
        ({'expect_database_port': 1}, 'mismatch'),
    ):
        with pytest.raises(CommandError, match=message):
            seed(org, **options)
    assert not DemoSeed.objects.filter(organization=org).exists()


def test_unexpected_database_refused(instance):
    org, _, _ = instance
    with pytest.raises(CommandError, match='Database target mismatch'):
        seed(org, expect_database='unrelated-database')
    assert Task.objects.filter(project__organization=org).count() == 1


def test_post_commit_error_does_not_remove_committed_deliveries(instance, monkeypatch):
    from mzs.demo_builder import DemoBuilder

    org, _, _ = instance
    build = DemoBuilder.build

    def fail():
        raise RuntimeError('injected after commit')

    def build_with_callback(self):
        transaction.on_commit(fail)
        return build(self)

    seed(org)
    old_keys = list(DeliveryFile.objects.values_list('storage_key', flat=True))
    cache_key = f'mzs:overview:storage:{org.pk}:1'
    cache.set(cache_key, 42)
    monkeypatch.setattr(DemoBuilder, 'build', build_with_callback)
    with pytest.raises(RuntimeError, match='injected after commit'):
        seed(org, reset=True)
    assert all(not artifact_path(key).exists() for key in old_keys)
    assert cache.get(cache_key) is None
    files = list(DeliveryFile.objects.filter(delivery__org=org))
    assert len(files) == 8 and all(artifact_path(file.storage_key).is_file() for file in files)
    assert 'unchanged' in seed(org)
    artifact_path(files[0].storage_key).unlink()
    with pytest.raises(CommandError, match='missing, expired or withdrawn'):
        seed(org)


def test_seeding_refuses_caller_managed_transaction(instance):
    org, _, _ = instance
    transaction.set_autocommit(False)
    try:
        with pytest.raises(CommandError, match='requires database autocommit'):
            seed(org)
    finally:
        transaction.rollback()
        transaction.set_autocommit(True)
    assert not DemoSeed.objects.filter(organization=org).exists()


def test_artifact_rename_failure_leaves_no_empty_delivery_directory(instance, settings, monkeypatch):
    from pathlib import Path

    from mzs.delivery import storage

    def fail_rename(*args, **kwargs):
        raise OSError('injected rename failure')

    org, _, _ = instance
    monkeypatch.setattr(storage.os, 'rename', fail_rename)
    with pytest.raises(OSError, match='injected rename failure'):
        seed(org)
    assert not list(Path(settings.MZS_DELIVERY_ROOT).iterdir())


def test_artifact_rename_is_tracked_on_sync_failure(instance, settings, monkeypatch):
    from pathlib import Path

    from mzs.delivery import storage

    org, _, _ = instance
    fsync = storage.os.fsync

    def fail_on_directory(fd):
        import stat

        if stat.S_ISDIR(storage.os.fstat(fd).st_mode):
            raise OSError('injected directory sync failure')
        return fsync(fd)

    monkeypatch.setattr(storage.os, 'fsync', fail_on_directory)
    with pytest.raises(OSError, match='injected directory sync failure'):
        seed(org)
    assert Task.objects.filter(project__organization=org).count() == 1
    assert not list(Path(settings.MZS_DELIVERY_ROOT).iterdir())
