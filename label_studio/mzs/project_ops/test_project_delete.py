"""AC-03-09: the native project deletion confirms the typed name under MZS enforcement.

Deletion stays on the authorized native entry (``DELETE /api/projects/{id}/``, ``projects.delete``)
and is distinct from the purge flow: no preview token, no If-Match, only the typed project name.
"""

import pytest
from django.contrib.auth import get_user_model
from mzs.access.models import AccessAudit, MemberAccess, Role
from mzs.access.services import seed_organization
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.test import APIClient
from unittest.mock import patch
from webhooks.models import WebhookAction

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings):
    settings.MZS_ACCESS_ENFORCED = True
    settings.MZS_PROJECT_PURGES_ENABLED = True
    org = Organization.objects.create(title='Delete')
    user = get_user_model().objects.create_user(email='delete@example.test', active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    seed_organization(org.pk)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='admin'))
    client = APIClient()
    client.force_authenticate(user)
    project = Project.objects.create(title='Deletable project', organization=org, created_by=user)
    return member, project, client, access


NO_NAME = object()


def delete(client, project, name=NO_NAME, *, json=True):
    """DELETE the project; ``name`` is the typed confirmation (any JSON value), ``NO_NAME`` sends no key."""
    if not json:
        return client.delete(f'/api/projects/{project.pk}/')
    data = {} if name is NO_NAME else {'project_name': name}
    return client.delete(f'/api/projects/{project.pk}/', data, format='json')


def test_typed_name_must_match_the_live_title_and_the_deletion_is_audited(actor):
    _, project, client, _ = actor
    path = f'/api/projects/{project.pk}/'
    with patch('webhooks.utils.emit_webhooks_for_instance') as webhook:
        for name in ('', 'Other project', None, 123):
            refused = delete(client, project, name)
            assert refused.status_code == 409, refused.content
            # Legacy envelope: the code is distinct from the purge confirmation.
            assert (refused.json()['code'], refused.json()['detail']) == (
                'PROJECT_NAME_MISMATCH',
                'The project name does not match.',
            )
            assert Project.objects.filter(pk=project.pk).exists()
        assert not AccessAudit.objects.filter(action='project.delete').exists()

        # A dialog opened before a rename must not delete the renamed project.
        project.title = 'Renamed project'
        project.save(update_fields=['title'])
        stale = delete(client, project, 'Deletable project')
        assert stale.status_code == 409
        assert Project.objects.filter(pk=project.pk).exists()
        # A refused deletion is not a deletion: no PROJECT_DELETED webhook.
        webhook.assert_not_called()

        deleted = delete(client, project, 'Renamed project')
        assert deleted.status_code == 204, deleted.content
        assert not Project.objects.filter(pk=project.pk).exists()
        webhook.assert_called_once()
        assert webhook.call_args.args[2] == WebhookAction.PROJECT_DELETED
    audit = AccessAudit.objects.get(action='project.delete')
    assert (audit.object_id, audit.before, audit.after) == (project.pk, {'title': 'Renamed project'}, None)
    assert client.get(path).status_code == 404


def test_sdk_delete_without_a_name_keeps_the_native_contract(actor):
    _, project, client, _ = actor
    assert delete(client, project, json=False).status_code == 204
    assert not Project.objects.filter(pk=project.pk).exists()


def test_native_delete_is_unchanged_without_enforcement(actor, settings):
    _, project, client, _ = actor
    settings.MZS_ACCESS_ENFORCED = False
    assert delete(client, project, 'Wrong name').status_code == 204
    assert not Project.objects.filter(pk=project.pk).exists()
    assert not AccessAudit.objects.filter(action='project.delete').exists()


def test_delete_still_needs_projects_delete(actor):
    _, project, client, access = actor
    access.roles.set([Role.objects.get(organization_id=access.member.organization_id, key='annotator')])
    denied = delete(client, project, 'Deletable project')
    assert denied.status_code == 403
    assert Project.objects.filter(pk=project.pk).exists()


def test_delete_is_refused_while_the_maintenance_latch_is_held(actor):
    _, project, client, _ = actor
    root = f'/api/mzs/v1/projects/{project.pk}'
    preview = client.post(f'{root}/purge-preview', {'kind': 'predictions'}, format='json')
    accepted = client.post(
        f'{root}/purges',
        {'confirm_token': preview.json()['confirm_token'], 'project_name': project.title},
        format='json',
        HTTP_IDEMPOTENCY_KEY='purge',
        HTTP_IF_MATCH='"1"',
    )
    assert accepted.status_code == 202, accepted.content
    refused = delete(client, project, project.title)
    # The latch is raised before the view by LegacyAccessMixin; the host exception handler keeps
    # its message as detail (no code) for that pre-existing envelope.
    assert (refused.status_code, refused.json()['detail']) == (409, 'Project maintenance is in progress.')
    assert Project.objects.filter(pk=project.pk).exists()
    assert not AccessAudit.objects.filter(action='project.delete').exists()

    # Once the purge completed and the latch is released, the same confirmation deletes.
    from mzs.jobs.models import Job
    from mzs.jobs.worker import execute

    job = Job.objects.get(pk=accepted.json()['id'])
    execute(job.pk, job.generation, job.deployment_epoch)
    assert delete(client, project, project.title).status_code == 204
    assert not Project.objects.filter(pk=project.pk).exists()


def test_delete_is_refused_while_a_job_is_active_and_keeps_finished_history(actor):
    from mzs.jobs.models import Job
    from mzs.jobs.service import submit

    member, project, client, _ = actor
    job = submit(member=member, project=project, kind='prelabel', title='Busy', key='busy', items={1: 'v1'})
    for state in ('queued', 'running', 'pausing', 'paused', 'canceling'):
        Job.objects.filter(pk=job.pk).update(state=state)
        refused = delete(client, project, project.title)
        assert (refused.status_code, refused.json()['code']) == (409, 'MAINTENANCE_LOCKED'), state
        assert refused.json()['detail'] == 'Another job is still active in this project.'
        assert Project.objects.filter(pk=project.pk).exists()
    with patch('webhooks.utils.emit_webhooks_for_instance') as webhook:
        assert delete(client, project, project.title).status_code == 409
        webhook.assert_not_called()

    # A finished job is history: it is kept (with its project ID) and can no longer be opened.
    Job.objects.filter(pk=job.pk).update(state='succeeded')
    assert delete(client, project, project.title).status_code == 204
    assert Job.objects.filter(pk=job.pk, project_id=project.pk).exists()
    assert client.get(f'/api/mzs/v1/jobs/{job.pk}').status_code == 404
    assert client.get('/api/mzs/v1/jobs').json()['count'] == 0
