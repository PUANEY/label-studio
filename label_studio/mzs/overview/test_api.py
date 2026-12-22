from datetime import timedelta
from unittest.mock import patch

import pytest
from data_import.models import FileUpload
from data_import.serializers import FileUploadSerializer
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.jobs.models import Job, Kind, State
from mzs.overview import api
from organizations.models import Organization
from projects.models import Project
from tasks.models import Task

pytestmark = pytest.mark.django_db


@pytest.fixture
def project():
    org = Organization.objects.create(title='Inventory')
    owner = get_user_model().objects.create_user('owner@inventory.test', active_organization=org)
    keys = [f'mzs:overview:storage:{org.pk}:{scope}' for scope in (0, 1)]
    cache.delete_many(keys)
    yield Project.objects.create(title='Inventory', organization=org, created_by=owner)
    cache.delete_many(keys)


def inventory(project):
    return api._storage_inventory(project.organization_id, [project.pk], timezone.now())


def test_bad_upload_metadata_does_not_hide_later_uploads(project):
    for name in ('one', 'missing', 'three'):
        FileUpload.objects.create(project=project, user=project.created_by, file=name)
    with patch.object(FileUpload._meta.get_field('file').storage, 'size', side_effect=[3, OSError(), 7]):
        result = inventory(project)
    assert (result['coverage'], result['bytes'], result['file_count']) == ('partial', 10, 2)


def test_external_links_do_not_override_unavailable_inventories(project):
    Task.objects.create(project=project, data={'image': 'https://example.test/image'})
    with (
        patch.object(FileUpload.objects, 'filter', side_effect=RuntimeError),
        patch.object(DeliveryFile.objects, 'filter', side_effect=RuntimeError),
    ):
        result = inventory(project)
    assert (result['coverage'], result['bytes'], result['file_count']) == ('unavailable', None, None)


def test_external_links_make_known_inventory_partial(project):
    Task.objects.create(project=project, data={'items': [{'image': 'https://example.test/image'}]})
    result = inventory(project)
    assert (result['coverage'], result['bytes'], result['file_count']) == ('partial', 0, 0)


def test_only_current_unexpired_delivery_files_count(project):
    now = timezone.now()
    job = Job.objects.create(
        org=project.organization,
        project_id=project.pk,
        kind=Kind.DELIVERY,
        state=State.SUCCEEDED,
        attempt=2,
        number='inventory',
    )
    delivery = Delivery.objects.create(
        org=project.organization, project_id=project.pk, job=job, task_count=1, selection={}, include_media=False
    )
    for kind, attempt, ttl in [('package', 1, 60), ('package', 2, 0), ('manifest', 2, 60)]:
        delivery.files.create(
            kind=kind,
            attempt=attempt,
            storage_key=f'{kind}-{attempt}',
            size_bytes=10,
            expires_at=now + timedelta(seconds=ttl),
        )
    result = api._storage_inventory(project.organization_id, [project.pk], now)
    assert (result['coverage'], result['bytes'], result['file_count']) == ('managed_only', 10, 1)


def test_new_project_during_activity_lookup_is_not_in_snapshot(project):
    view = api.Overview()
    view.org_id = project.organization_id
    view.codes = {'projects.view'}
    recent_activity = api._recent_activity

    def add_project(*args):
        other = Project.objects.create(title='Concurrent', organization=project.organization)
        Task.objects.create(project=other, data={})
        return recent_activity(*args)

    with patch.object(api, '_recent_activity', side_effect=add_project):
        result = view.get(None).data
    assert result['project_count'] == 1
    assert [item['id'] for item in result['recent_projects']] == [project.pk]


def test_unknown_upload_time_is_not_recent_activity(project):
    other = Project.objects.create(title='Newer', organization=project.organization)
    upload = FileUpload.objects.create(project=project, user=project.created_by, file='legacy')
    assert upload.created_at is not None
    FileUpload.objects.filter(pk=upload.pk).update(created_at=None)
    upload.refresh_from_db()
    assert FileUploadSerializer(upload).data['created_at'] is None
    assert api._recent_activity([project, other], [project.pk, other.pk]) == [other, project]
