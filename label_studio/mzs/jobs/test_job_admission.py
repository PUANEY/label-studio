"""Regression coverage for the P1-2 and P2-5/6/7 job findings.

* P1-2: a maintenance retry must not run on a stale or released project latch.
* P2-5/P2-6: a publication that outlives its lease is rolled back whole, under the job row lock.
* P2-7: submit and retry share one admission, and the automatic retry budget is per manual run.
"""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from mzs.access.models import MemberAccess, Role
from mzs.access.services import seed_organization
from mzs.jobs.models import ItemState, Job, JobAudit
from mzs.jobs.service import submit
from mzs.jobs.worker import claim, finish, publish
from mzs.project_ops.models import ProjectProfile
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.test import APIClient
from tasks.models import Prediction, Task

pytestmark = pytest.mark.django_db
BASE = '/api/mzs/v1'


@pytest.fixture
def actor(settings):
    settings.MZS_ACCESS_ENFORCED = True
    settings.MZS_PROJECT_PURGES_ENABLED = True
    org = Organization.objects.create(title='Admission')
    user = get_user_model().objects.create_user(email='admission@example.test', active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    seed_organization(org.pk)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='admin'))
    client = APIClient()
    client.force_authenticate(user)
    project = Project.objects.create(title='Admission project', organization=org, created_by=user)
    return org, user, member, client, project


def accept_purge(client, project, kind='predictions', key='purge'):
    root = f'{BASE}/projects/{project.pk}'
    preview = client.post(f'{root}/purge-preview', {'kind': kind}, format='json')
    assert preview.status_code == 200, preview.content
    profile = ProjectProfile.objects.get(project=project)
    response = client.post(
        f'{root}/purges',
        {'confirm_token': preview.json()['confirm_token'], 'project_name': project.title},
        format='json',
        HTTP_IDEMPOTENCY_KEY=key,
        HTTP_IF_MATCH=f'"{profile.version}"',
    )
    assert response.status_code == 202, response.content
    return Job.objects.get(pk=response.json()['id'])


def retry(client, job, key=None):
    job.refresh_from_db()
    return client.post(
        f'{BASE}/jobs/{job.id}/actions',
        {'action': 'retry'},
        format='json',
        HTTP_IF_MATCH=f'"{job.version}"',
        HTTP_IDEMPOTENCY_KEY=key or f'retry-{job.pk}-{job.version}',
    )


def test_maintenance_retry_is_refused_after_the_latch_was_released(actor):
    """P1-2: the latch was cleared for a terminal job, so the retry must not queue a doomed run."""
    org, user, member, client, project = actor
    task = Task.objects.create(project=project, data={})
    Prediction.objects.create(project=project, task=task, result=[])
    job = accept_purge(client, project)
    # The run failed and operations released the latch, exactly like the recovery command does.
    Job.objects.filter(pk=job.pk).update(state='failed', error_code='JOB_EXECUTION_FAILED')
    call_command('mzs_clear_maintenance_gate', organization=org.pk, project=project.pk)
    assert ProjectProfile.objects.get(project=project).maintenance_state == ''
    assert 'retry' not in client.get(f'/api/mzs/v1/jobs/{job.pk}').json()['allowed_actions']

    response = retry(client, job)
    assert response.status_code == 409, response.content
    assert response.json()['error']['code'] == 'MAINTENANCE_LATCH_LOST'
    job.refresh_from_db()
    assert job.state == 'failed'
    assert job.generation == 1
    assert Prediction.objects.filter(task_id=task.pk).exists()


def test_maintenance_retry_is_refused_when_the_latch_belongs_to_another_job(actor):
    """P1-2: a stale latch that points at a different job must not authorize this retry."""
    org, user, member, client, project = actor
    task = Task.objects.create(project=project, data={})
    Prediction.objects.create(project=project, task=task, result=[])
    job = accept_purge(client, project)
    other = submit(
        member=member,
        project=project,
        kind='maintenance',
        title='Another purge',
        key='another',
        items={task.pk: 'v1'},
    )
    profile = ProjectProfile.objects.get(project=project)
    profile.maintenance_job = other
    profile.save(update_fields=['maintenance_job'])
    Job.objects.filter(pk=job.pk).update(state='failed')

    response = retry(client, job)
    assert response.status_code == 409, response.content
    assert response.json()['error']['code'] == 'MAINTENANCE_LATCH_LOST'
    job.refresh_from_db()
    assert job.state == 'failed'


def test_maintenance_retry_is_admitted_while_the_job_holds_the_latch(actor):
    """P1-2: the shared admission keeps the ordinary recovery path working."""
    org, user, member, client, project = actor
    task = Task.objects.create(project=project, data={})
    Prediction.objects.create(project=project, task=task, result=[])
    job = accept_purge(client, project)
    Job.objects.filter(pk=job.pk).update(state='failed')

    response = retry(client, job)
    assert response.status_code == 202, response.content
    job.refresh_from_db()
    assert job.state == 'queued'
    assert job.generation == 2


def test_publish_rolls_back_the_domain_writes_when_the_lease_expired(actor):
    """P2-5/P2-6: a publication that outlived its lease commits nothing."""
    org, user, member, client, project = actor
    job = submit(
        member=member, project=project, kind='prelabel', title='Lease', key='lease', items={11: 'v1', 12: 'v2'}
    )
    lease = claim(job.pk, job.generation, job.deployment_epoch)

    def commit():
        # The lease deadline passes while the domain writes run.
        Job.objects.filter(pk=job.pk).update(lease_until=timezone.now() - timedelta(seconds=1))
        Job.objects.filter(pk=job.pk, items__task_id=11).update(state=ItemState.SKIPPED)

    assert publish(lease, item_id=11, outcome=ItemState.SUCCEEDED, commit=commit) is False
    job.refresh_from_db()
    assert job.processed == 0
    assert job.items.get(task_id=11).state == ItemState.PENDING
    assert job.items.get(task_id=12).state == ItemState.PENDING


def test_publish_commits_when_the_lease_is_still_valid(actor):
    """P2-5: the deadline check must not reject a publication inside its lease."""
    org, user, member, client, project = actor
    job = submit(
        member=member, project=project, kind='prelabel', title='Lease', key='lease', items={11: 'v1', 12: 'v2'}
    )
    lease = claim(job.pk, job.generation, job.deployment_epoch)
    assert publish(lease, item_id=11, outcome=ItemState.SUCCEEDED) is True
    job.refresh_from_db()
    assert job.processed == 1
    assert job.items.get(task_id=11).state == ItemState.SUCCEEDED


def test_automatic_retry_budget_is_per_manual_run(actor):
    """P2-7: the automatic retry budget is spent per manual run and refilled by a manual retry."""
    org, user, member, client, project = actor
    job = submit(member=member, project=project, kind='prelabel', title='Budget', key='budget', items={11: 'v1'})
    budget = 2
    for expected in range(budget):
        lease = claim(job.pk, job.generation, job.deployment_epoch)
        assert finish(lease, error_code='UPSTREAM_TEMPORARY', temporary=True) is True
        job.refresh_from_db()
        assert job.state == 'queued'
        assert JobAudit.objects.filter(job=job, operation='temporary_retry').count() == expected + 1

    # The budget of this manual run is spent, so the next temporary failure ends the job.
    lease = claim(job.pk, job.generation, job.deployment_epoch)
    assert finish(lease, error_code='UPSTREAM_TEMPORARY', temporary=True) is True
    job.refresh_from_db()
    assert job.state == 'failed'
    assert job.error_code == 'UPSTREAM_TEMPORARY'

    # A manual run starts a new budget.
    response = retry(client, job)
    assert response.status_code == 202, response.content
    job.refresh_from_db()
    assert job.state == 'queued'
    lease = claim(job.pk, job.generation, job.deployment_epoch)
    assert finish(lease, error_code='UPSTREAM_TEMPORARY', temporary=True) is True
    job.refresh_from_db()
    assert job.state == 'queued'
    assert JobAudit.objects.filter(job=job, operation='temporary_retry').count() == budget + 1


def test_retry_shares_the_admission_of_a_new_submission(actor):
    """P2-7: a retry is admitted like a new run, so a busy pool refuses it."""
    org, user, member, client, project = actor
    job = submit(member=member, project=project, kind='prelabel', title='First', key='first', items={11: 'v1'})
    Job.objects.filter(pk=job.pk).update(state='failed')
    other = submit(member=member, project=project, kind='prelabel', title='Second', key='second', items={12: 'v1'})

    response = retry(client, job)
    assert response.status_code == 429, response.content
    assert response.json()['error']['code'] == 'RATE_LIMITED'
    job.refresh_from_db()
    assert job.state == 'failed'
    assert other.state == 'queued'
