"""B4 reliable import_sync: durable events, recovery while a batch is active, service identity.

Covers the parts this change owns: the transactional event written by the import/reimport/storage
hook, the recovery command that drains what the on-commit fast path missed, and the fail-closed
resolution of the submitting identity.
"""

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone
from mzs.access.models import MemberAccess, Role
from mzs.access.services import seed_organization
from mzs.jobs.models import Job
from mzs.model_registry.compatibility import config_digest
from mzs.model_registry.models import ModelEndpoint, ProjectModelBinding
from mzs.model_registry.services import capabilities_digest
from mzs.prelabel import hooks
from mzs.prelabel.models import ImportSyncEvent, PrelabelServiceIdentity
from mzs.prelabel.service import record_import_event
from mzs.project_ops.models import PrelabelPolicy
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from tasks.models import Task

pytestmark = pytest.mark.django_db
ORIGIN = 'http://inference.test:8090'
IMAGE_CONFIG = (
    '<View><Image name="image" value="$image"/>'
    '<RectangleLabels name="bboxes" toName="image">'
    '<Label value="red"/><Label value="green"/><Label value="blue"/></RectangleLabels></View>'
)
LABEL_MAP = {'red': 'red', 'green': 'green', 'blue': 'blue'}
CAPABILITIES = {'modalities': ['image'], 'control_types': ['RectangleLabels'], 'modes': ['batch', 'interactive']}


def make_org(title, email):
    org = Organization.objects.create(title=title)
    user = get_user_model().objects.create_user(email=email, active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    seed_organization(org.pk)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='admin'))
    return org, user, member


@pytest.fixture(autouse=True)
def run_woken_consumer(monkeypatch):
    def wake(project_id):
        hooks.drain_import_events(project_id=project_id)

    monkeypatch.setattr(hooks, 'wake_import_consumer', wake)


@pytest.fixture
def actor(settings):
    settings.MZS_ACCESS_ENFORCED = True
    return make_org('B4 reliable import_sync', 'reliable@example.test')


@pytest.fixture
def project(actor):
    org, user, _ = actor
    project = Project.objects.create(title='Detection', organization=org, created_by=user, label_config=IMAGE_CONFIG)
    endpoint = ModelEndpoint.objects.create(
        organization=org,
        name='Detector',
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
    PrelabelPolicy.objects.create(project=project, enabled=True, trigger='import_sync')
    return project


def task(project, name='a.png'):
    return Task.objects.create(project=project, data={'image': f'/data/local-files/?d={name}'})


def due(event):
    ImportSyncEvent.objects.filter(pk=event.pk).update(next_attempt_at=timezone.now())
    return ImportSyncEvent.objects.get(pk=event.pk)


def test_event_commits_with_the_tasks_and_rolls_back_with_them(actor, project):
    _, user, member = actor
    created = task(project)
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            hooks.tasks_created(project, [created.pk], user=user)
            assert ImportSyncEvent.objects.filter(project_id=project.pk).count() == 1, 'written in the import'
            raise RuntimeError('the import itself failed')
    assert not ImportSyncEvent.objects.exists(), 'an aborted import leaves no intent behind'
    assert not Job.objects.exists()


def test_committed_shard_queues_once_and_repeats_reuse_the_job(actor, project, django_capture_on_commit_callbacks):
    _, user, member = actor
    created = task(project)
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [created.pk], user=user)
    job = Job.objects.get(kind='prelabel', project_id=project.pk)
    event = ImportSyncEvent.objects.get(project_id=project.pk)
    assert job.source == 'import_sync' and job.actor_member_id == member.pk
    assert (event.state, event.reason, event.job_id) == ('queued', '', job.pk)
    assert list(job.items.values_list('task_id', flat=True)) == [created.pk]

    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [created.pk], user=user)
    assert Job.objects.filter(project_id=project.pk).count() == 1, 'the same shard never queues twice'
    assert ImportSyncEvent.objects.filter(project_id=project.pk).count() == 1


def test_recovery_command_queues_what_the_fast_path_missed(actor, project):
    _, user, member = actor
    created = task(project)
    event = record_import_event(project, [created.pk], user=user)
    assert (event.state, event.attempts) == ('pending', 0), 'nothing was submitted yet'
    assert not Job.objects.exists()

    call_command('mzs_dispatch_import_sync', once=True)
    event.refresh_from_db()
    job = Job.objects.get(kind='prelabel', project_id=project.pk)
    assert event.state == 'queued' and event.job_id == job.pk
    assert job.actor_member_id == member.pk and job.source == 'import_sync'

    call_command('mzs_dispatch_import_sync', once=True)
    assert Job.objects.filter(project_id=project.pk).count() == 1, 'a queued event is not drained again'


def test_pending_event_is_recovered_once_the_active_batch_finished(actor, project, django_capture_on_commit_callbacks):
    _, user, member = actor
    first, second = task(project, 'a.png'), task(project, 'b.png')
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [first.pk], user=user)
    running = Job.objects.get(kind='prelabel', project_id=project.pk)

    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [second.pk], user=user)
    pending = ImportSyncEvent.objects.get(project_id=project.pk, task_ids=[second.pk])
    assert (pending.state, pending.reason) == ('pending', 'BATCH_ACTIVE')
    assert Job.objects.filter(project_id=project.pk).count() == 1, 'the active batch is never doubled'

    # Recovery keeps the intent while the batch is still active, however often it runs.
    call_command('mzs_dispatch_import_sync', once=True)
    pending = due(pending)
    call_command('mzs_dispatch_import_sync', once=True)
    pending.refresh_from_db()
    assert (pending.state, pending.reason, pending.attempts) == ('pending', 'BATCH_ACTIVE', 2)
    assert Job.objects.filter(project_id=project.pk).count() == 1

    Job.objects.filter(pk=running.pk).update(state='succeeded')
    due(pending)
    call_command('mzs_dispatch_import_sync', once=True)
    pending.refresh_from_db()
    recovered = Job.objects.exclude(pk=running.pk).get(kind='prelabel', project_id=project.pk)
    assert pending.state == 'queued' and pending.job_id == recovered.pk
    assert list(recovered.items.values_list('task_id', flat=True)) == [second.pk]
    assert recovered.actor_member_id == member.pk


@pytest.mark.parametrize('failure', ['persistence', 'maintenance'])
def test_transient_admission_failure_keeps_event_for_poller(actor, project, monkeypatch, failure):
    from mzs.prelabel import service
    from mzs.project_ops.models import ProjectProfile

    _, user, _ = actor
    event = record_import_event(project, [task(project).pk], user=user)
    if failure == 'persistence':
        from mzs.access.api_base import AccessError

        def unavailable(*args, **kwargs):
            raise AccessError('PERSISTENCE_UNAVAILABLE', 'Job could not be persisted.', 503)

        with monkeypatch.context() as patch:
            patch.setattr(service, 'submit', unavailable)
            call_command('mzs_dispatch_import_sync', once=True)
        expected = 'PERSISTENCE_UNAVAILABLE'
    else:
        profile, _ = ProjectProfile.objects.get_or_create(project=project)
        ProjectProfile.objects.filter(pk=profile.pk).update(maintenance_state='purging')
        call_command('mzs_dispatch_import_sync', once=True)
        ProjectProfile.objects.filter(pk=profile.pk).update(maintenance_state='')
        expected = 'MAINTENANCE_LOCKED'
    event.refresh_from_db()
    assert (event.state, event.reason, event.attempts) == ('pending', expected, 1)
    assert event.next_attempt_at > timezone.now()
    assert not Job.objects.exists()
    due(event)
    call_command('mzs_dispatch_import_sync', once=True)
    event.refresh_from_db()
    assert event.state == 'queued' and event.job_id == Job.objects.get().pk


def test_actorless_sync_needs_a_project_scoped_service_identity(actor, project, django_capture_on_commit_callbacks):
    _, _, member = actor
    created = task(project)
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [created.pk])  # background storage sync: no importing user
    event = ImportSyncEvent.objects.get(project_id=project.pk)
    assert event.actor_id is None
    assert (event.state, event.reason) == ('closed', 'SERVICE_IDENTITY_UNAVAILABLE'), 'fail closed'
    assert not Job.objects.exists()

    # An identity of another organization is not scoped to this project.
    other_org, _, outsider = make_org('Other', 'outsider@example.test')
    PrelabelServiceIdentity.objects.create(project=project, member=outsider)
    outsider_task = task(project)
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [outsider_task.pk])
    assert ImportSyncEvent.objects.get(project_id=project.pk, task_ids=[outsider_task.pk]).reason == (
        'SERVICE_IDENTITY_UNAVAILABLE'
    )
    assert not Job.objects.exists()

    # A disabled identity never submits either.
    identity = PrelabelServiceIdentity.objects.create(project=project, member=member, enabled=False)
    disabled_task = task(project)
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [disabled_task.pk])
    assert ImportSyncEvent.objects.get(project_id=project.pk, task_ids=[disabled_task.pk]).reason == (
        'SERVICE_IDENTITY_UNAVAILABLE'
    )
    assert not Job.objects.exists()

    identity.enabled = True
    identity.save(update_fields=['enabled'])
    enabled_task = task(project)
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [created.pk])  # A repeat cannot re-arm the closed source event.
        hooks.tasks_created(project, [enabled_task.pk])
    event.refresh_from_db()
    assert event.state == 'closed'
    event = ImportSyncEvent.objects.get(project_id=project.pk, task_ids=[enabled_task.pk])
    job = Job.objects.get(kind='prelabel', project_id=project.pk)
    assert event.state == 'queued' and job.actor_member_id == member.pk
    assert job.source == 'import_sync' and job.config_snapshot['reason'] == 'import_sync'


def test_recorded_actor_keeps_its_own_authority(actor, project, django_capture_on_commit_callbacks):
    _, user, member = actor
    created = task(project)
    PrelabelServiceIdentity.objects.create(project=project, member=member)
    MemberAccess.objects.get(member=member).roles.clear()
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [created.pk], user=user)
    event = ImportSyncEvent.objects.get(project_id=project.pk)
    assert event.actor_id == member.pk
    assert (event.state, event.reason) == ('closed', 'ACTOR_UNAUTHORIZED'), 'the service identity is not borrowed'
    assert not Job.objects.exists()

    # The identity itself must still hold the ordinary job grants.
    MemberAccess.objects.get(member=member).roles.add(Role.objects.get(organization=project.organization, key='admin'))
    MemberAccess.objects.get(member=member).roles.clear()
    storage_task = task(project)
    with django_capture_on_commit_callbacks(execute=True):
        hooks.tasks_created(project, [storage_task.pk])  # actorless: identity resolves, but has no grants
    assert ImportSyncEvent.objects.get(project_id=project.pk, task_ids=[storage_task.pk]).reason == (
        'SERVICE_IDENTITY_UNAVAILABLE'
    )
    assert not Job.objects.exists()


def test_unmapped_human_event_cannot_borrow_service_actor(actor, project):
    from mzs.prelabel.service import process_import_event

    _, _, member = actor
    unmapped = get_user_model().objects.create_user(email='unmapped@example.test')
    PrelabelServiceIdentity.objects.create(project=project, member=member)
    event = record_import_event(project, [task(project).pk], user=unmapped)

    assert process_import_event(event.pk) is None
    event.refresh_from_db()
    assert (event.state, event.reason) == ('closed', 'ACTOR_UNAUTHORIZED')
    assert not Job.objects.exists()


@pytest.mark.parametrize('revoke_at', ['claim', 'publish'])
@pytest.mark.parametrize('revoke', ['disable', 'replace', 'tasks.view'])
def test_service_identity_is_fenced_at_worker_boundaries(actor, project, revoke_at, revoke):
    from mzs.jobs.worker import claim
    from mzs.prelabel.service import process_import_event

    org, _, member = actor
    identity = PrelabelServiceIdentity.objects.create(project=project, member=member)
    created = task(project)
    event = record_import_event(project, [created.pk])
    job = process_import_event(event.pk)

    def claim_job():
        return claim(job.pk, job.generation, job.deployment_epoch)

    if revoke_at == 'publish':
        lease = claim_job()
        assert lease is not None
    if revoke == 'disable':
        PrelabelServiceIdentity.objects.filter(pk=identity.pk).update(enabled=False)
    elif revoke == 'replace':
        identity.delete()
        PrelabelServiceIdentity.objects.create(project=project, member=member)
    else:
        role = Role.objects.get(organization=org, key='admin')
        Role.objects.filter(pk=role.pk).update(permission_codes=[c for c in role.permission_codes if c != revoke])

    if revoke_at == 'claim':
        assert claim_job() is None
    else:
        assert not lease.publish(item_id=created.pk, outcome='succeeded', commit=lambda: pytest.fail('published'))
    job.refresh_from_db()
    assert (job.state, job.error_code, job.processed) == ('failed', 'ACCESS_REVOKED', 0)


def test_events_are_only_written_for_an_import_sync_policy(actor, project):
    _, user, _ = actor
    created = task(project)
    PrelabelPolicy.objects.filter(project=project).update(trigger='manual')
    assert record_import_event(project, [created.pk], user=user) is None
    PrelabelPolicy.objects.filter(project=project).update(trigger='import_sync', enabled=False)
    assert record_import_event(project, [created.pk], user=user) is None
    assert not ImportSyncEvent.objects.exists()
