from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db
BASE = '/api/mzs/v1/jobs'


@pytest.fixture
def actor():
    from mzs.access.models import MemberAccess, Role
    from mzs.access.services import seed_organization

    org = Organization.objects.create(title='Jobs')
    user = get_user_model().objects.create_user(email='jobs@example.test', active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    seed_organization(org.pk)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='admin'))
    project = Project.objects.create(title='Jobs project', organization=org, created_by=user)
    client = APIClient()
    client.force_authenticate(user)
    return member, project, client, access


@pytest.fixture
def job(actor):
    from mzs.jobs.service import submit

    member, project, _, _ = actor
    return submit(
        member=member, project=project, kind='prelabel', title='Fixture', key='submit', items={11: 'v1', 12: 'v2'}
    )


@override_settings(MZS_ACCESS_ENFORCED=True)
def test_actions_replay_before_version_and_dismiss_only_hides(actor, job):
    from mzs.jobs.models import Job, JobItem

    _, _, client, _ = actor
    assert client.get(BASE).json()['count'] == 1
    detail = f'{BASE}/{job.id}'

    def action(name, version, key):
        return client.post(
            f'{detail}/actions',
            {'action': name},
            format='json',
            HTTP_IF_MATCH=f'"{version}"',
            HTTP_IDEMPOTENCY_KEY=key,
        )

    canceled = action('cancel', job.version, 'cancel')
    assert canceled.status_code == 200
    assert canceled.json()['progress']['processed'] == 0
    resumed = action('retry', canceled.json()['version'], 'retry')
    assert resumed.status_code == 202
    assert action('retry', canceled.json()['version'], 'retry').json() == resumed.json()
    assert action('retry', resumed.json()['version'], 'retry').json()['error']['code'] == 'IDEMPOTENCY_CONFLICT'
    assert action('cancel', resumed.json()['version'], 'cancel-again').status_code == 200
    dismiss = lambda: client.post(f'{BASE}/dismiss-terminal', {}, format='json', HTTP_IDEMPOTENCY_KEY='dismiss')
    assert dismiss().json() == dismiss().json() == {'dismissed_count': 1}
    assert client.get(BASE).json()['count'] == 0
    assert client.get(detail).status_code == 200
    assert Job.objects.filter(pk=job.pk).exists()
    assert JobItem.objects.filter(job=job).count() == 2


@override_settings(MZS_ACCESS_ENFORCED=True)
def test_failed_job_reports_grouped_item_failure_reasons(actor, job):
    from mzs.jobs.models import ItemState, Job, JobItem

    _, _, client, _ = actor
    JobItem.objects.filter(job=job).update(state=ItemState.FAILED, terminal_reason='UPSTREAM_UNREACHABLE')
    Job.objects.filter(pk=job.pk).update(state='failed', processed=2, failed=2)

    response = client.get(f'{BASE}/{job.pk}')

    assert response.status_code == 200
    assert response.json()['failure_reasons'] == [{'code': 'UPSTREAM_UNREACHABLE', 'count': 2}]


@pytest.mark.django_db(transaction=True)
def test_redis_failure_unclaimed_and_expired_lease_recover(job):
    from mzs.jobs.dispatcher import dispatch, reconcile
    from mzs.jobs.models import JobOutbox
    from mzs.jobs.worker import claim, publish
    from redis.exceptions import ConnectionError

    with patch('mzs.jobs.dispatcher.enqueue', side_effect=ConnectionError):
        assert dispatch() == 1
    job.refresh_from_db()
    assert job.state == 'queued'
    JobOutbox.objects.filter(job=job).update(next_attempt_at=timezone.now())
    with patch('mzs.jobs.dispatcher.enqueue') as enqueue:
        assert dispatch() == 1
        enqueue.assert_called_once()
    JobOutbox.objects.filter(job=job).update(next_attempt_at=timezone.now())
    reconcile()
    with patch('mzs.jobs.dispatcher.enqueue') as enqueue:
        assert dispatch() == 1
        enqueue.assert_called_once()
    first = claim(job.id, job.generation, job.deployment_epoch)
    assert first and claim(job.id, job.generation, job.deployment_epoch) is None
    type(job).objects.filter(pk=job.pk).update(lease_until=timezone.now() - timedelta(seconds=1))
    reconcile()
    job.refresh_from_db()
    assert job.generation > first.generation
    assert not publish(first, item_id=11, outcome='succeeded')
    assert claim(job.id, job.generation, job.deployment_epoch)


def test_registered_handler_and_publication_revocation(actor, job):
    from mzs.jobs.worker import claim, execute, publish, register_handler

    _, _, client, access = actor

    def handler(context):
        assert context.publish(item_id=11, outcome='succeeded')
        assert context.publish(item_id=12, outcome='failed', reason='UPSTREAM_TEMPORARY')

    with register_handler('prelabel', handler):
        execute(str(job.id), job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert job.state == 'partial_failed'
    assert client.get(f'{BASE}?state=partial_failed&page_size=1').json()['count'] == 1
    retry = client.post(
        f'{BASE}/{job.id}/actions',
        {'action': 'retry'},
        format='json',
        HTTP_IF_MATCH=f'"{job.version}"',
        HTTP_IDEMPOTENCY_KEY='retry',
    )
    assert retry.status_code == 202
    job.refresh_from_db()
    lease = claim(job.id, job.generation, job.deployment_epoch)
    access.roles.clear()
    callback = pytest.fail
    assert not publish(lease, item_id=12, outcome='succeeded', commit=lambda: callback('revoked publication'))
    job.refresh_from_db()
    assert job.error_code == 'ACCESS_REVOKED'


def test_delivery_creator_execution_is_independent_of_control(actor):
    from mzs.access.models import Role
    from mzs.jobs.service import submit
    from mzs.jobs.worker import claim

    member, project, client, access = actor
    role = Role.objects.create(
        organization_id=member.organization_id,
        key='delivery-creator',
        permission_codes=['jobs.view', 'projects.view', 'deliveries.view', 'deliveries.create'],
    )
    access.roles.set([role])
    job = submit(member=member, project=project, kind='delivery', title='Delivery', key='creator')
    assert job.capability == 'deliveries.create'
    assert claim(job.id, job.generation, job.deployment_epoch)
    assert client.get(f'{BASE}/{job.id}').json()['allowed_actions'] == []
    response = client.post(f'{BASE}/{job.id}/actions', {'action': 'cancel'}, format='json', HTTP_IF_MATCH='"2"')
    assert response.status_code == 403


def test_delivery_publication_commits_result_and_terminal_state_together(actor):
    from mzs.jobs.service import submit
    from mzs.jobs.worker import claim, publish

    member, project, _, _ = actor
    job = submit(member=member, project=project, kind='delivery', title='Delivery', key='delivery')
    lease = claim(job.id, job.generation, job.deployment_epoch)
    ref = {'type': 'delivery', 'id': str(job.id)}
    assert publish(lease, phase='publish', snapshot_status='available', result_ref=ref, complete=True)
    job.refresh_from_db()
    assert job.state == 'succeeded'
    assert job.result_ref == ref
    assert not publish(lease, phase='convert')


def test_pause_and_cancel_settle_at_checkpoint(actor, job):
    from mzs.jobs.worker import claim, publish

    _, _, client, _ = actor
    lease = claim(job.id, job.generation, job.deployment_epoch)

    def action(name, version):
        response = client.post(
            f'{BASE}/{job.id}/actions', {'action': name}, format='json', HTTP_IF_MATCH=f'"{version}"'
        )
        assert response.status_code == 200
        return response.json()['state']

    job.refresh_from_db()
    assert action('pause', job.version) == 'pausing'
    assert not lease.checkpoint()
    job.refresh_from_db()
    assert job.state == 'paused'
    assert action('resume', job.version) == 'queued'
    job.refresh_from_db()
    assert not publish(lease, item_id=11, outcome='succeeded')
    resumed = claim(job.id, job.generation, job.deployment_epoch)
    job.refresh_from_db()
    assert action('cancel', job.version) == 'canceling'
    assert not resumed.checkpoint()
    job.refresh_from_db()
    assert job.state == 'canceled'
    assert list(job.items.values_list('terminal_reason', flat=True)) == ['CANCELED_BY_REQUEST'] * 2


def test_new_epoch_fences_worker_and_recovers_job(job):
    from mzs.jobs.dispatcher import reconcile
    from mzs.jobs.worker import claim, publish

    lease = claim(job.id, job.generation, job.deployment_epoch)
    with override_settings(MZS_JOB_DEPLOYMENT_EPOCH=job.deployment_epoch + 1):
        reconcile()
        job.refresh_from_db()
        assert job.state == 'queued'
        assert job.deployment_epoch == lease.deployment_epoch + 1
    assert not publish(lease, item_id=11, outcome='succeeded')
    assert claim(job.id, job.generation, job.deployment_epoch) is None


def test_scope_precedes_count_detail_and_bulk_dismiss(actor, job):
    from mzs.jobs.models import JobDismissal
    from mzs.jobs.service import submit

    member, project, client, _ = actor
    maintenance = submit(member=member, project=project, kind='maintenance', title='Maintenance', key='maintenance')
    foreign = Organization.objects.create(title='Other')
    hidden = type(job).objects.create(org=foreign, number='foreign', kind='delivery', state='succeeded')
    type(job).objects.filter(pk__in=[job.pk, maintenance.pk]).update(state='succeeded')
    assert client.get(f'{BASE}?page_size=1').json()['count'] == 1
    assert client.get(f'{BASE}?kind=maintenance').json()['count'] == 1
    assert client.get(f'{BASE}/{hidden.id}').status_code == 404
    assert client.post(f'{BASE}/{hidden.id}/actions', {'action': 'dismiss'}, format='json').status_code == 404
    response = client.post(f'{BASE}/dismiss-terminal', {}, format='json', HTTP_IDEMPOTENCY_KEY='bulk')
    assert response.json() == {'dismissed_count': 1}
    assert set(JobDismissal.objects.values_list('job_id', flat=True)) == {job.pk}


def test_submit_replays_identity_after_authorizing(actor, job):
    from mzs.jobs.models import IdempotencyRecord, JobOutbox
    from mzs.jobs.service import submit
    from rest_framework.exceptions import PermissionDenied

    member, project, _, access = actor
    args = dict(
        member=member, project=project, kind='prelabel', title='Fixture', key='submit', items={12: 'v2', 11: 'v1'}
    )
    assert submit(**args).id == job.id
    assert JobOutbox.objects.filter(job=job).count() == IdempotencyRecord.objects.filter(job=job).count() == 1
    access.roles.clear()
    with pytest.raises(PermissionDenied):
        submit(**args)
