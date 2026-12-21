import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from data_import.models import FileUpload
from django.core.files.uploadedfile import SimpleUploadedFile
from mzs.project_ops.models import ProjectProfile
from organizations.tests.factories import OrganizationFactory
from projects.models import Project
from projects.tests.factories import ProjectFactory
from rest_framework.test import APIClient
from tasks.models import Task


@pytest.mark.django_db
@pytest.mark.parametrize('nested_field', ['annotations', 'predictions'])
@pytest.mark.parametrize('commit', [True, False])
def test_denied_sync_import_discards_only_request_uploads(settings, tmp_path, nested_field, commit):
    settings.MZS_ACCESS_ENFORCED = True
    settings.VERSION_EDITION = 'Community'
    settings.MEDIA_ROOT = tmp_path
    organization = OrganizationFactory()
    project = ProjectFactory(organization=organization)
    actor = organization.created_by
    existing = FileUpload.objects.create(
        project=project, user=actor, file=SimpleUploadedFile('existing.json', b'[]')
    )
    client = APIClient()
    client.force_authenticate(actor)
    content = json.dumps([{'data': {'text': 'sample'}, nested_field: [{'result': []}]}]).encode()

    with patch.multiple(
        'mzs.access.policy',
        visible_projects=lambda user: Project.objects.filter(organization=organization),
        has_capability=lambda user, code, project_id=None: code == 'tasks.create',
    ):
        response = client.post(
            f'/api/projects/{project.pk}/import?commit_to_project={str(commit).lower()}',
            {
                'first': SimpleUploadedFile('ordinary.json', b'[{"data": {"text": "ordinary"}}]'),
                'second': SimpleUploadedFile('nested.json', content),
            },
            format='multipart',
        )

    assert response.status_code == 403
    assert list(FileUpload.objects.filter(project=project).values_list('pk', flat=True)) == [existing.pk]
    assert {path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob('*') if path.is_file()} == {
        existing.file.name
    }
    assert not Task.objects.filter(project=project).exists()


@pytest.mark.django_db
@pytest.mark.parametrize('commit', [True, False])
def test_underlying_task_permission_keeps_ordinary_upload(settings, tmp_path, commit):
    settings.MZS_ACCESS_ENFORCED = True
    settings.VERSION_EDITION = 'Community'
    settings.MEDIA_ROOT = tmp_path
    organization = OrganizationFactory()
    project = ProjectFactory(organization=organization)
    client = APIClient()
    client.force_authenticate(organization.created_by)

    with patch.multiple(
        'mzs.access.policy',
        visible_projects=lambda user: Project.objects.filter(organization=organization),
        has_capability=lambda user, code, project_id=None: code == 'tasks.create',
    ):
        response = client.post(
            f'/api/projects/{project.pk}/import?commit_to_project={str(commit).lower()}',
            {'file': SimpleUploadedFile('ordinary.json', b'[{"data": {"text": "ordinary"}}]')},
            format='multipart',
        )

    assert response.status_code == 201
    upload = FileUpload.objects.get(project=project, pk=response.json()['file_upload_ids'][0])
    assert upload.file.storage.exists(upload.file.name)
    assert Task.objects.filter(project=project, file_upload=upload).count() == int(commit)


@pytest.mark.django_db
def test_sync_import_rechecks_maintenance_before_creating_tasks(settings, tmp_path):
    settings.MZS_ACCESS_ENFORCED = True
    settings.VERSION_EDITION = 'Community'
    settings.MEDIA_ROOT = tmp_path
    organization = OrganizationFactory()
    project = ProjectFactory(organization=organization)
    ProjectProfile.objects.update_or_create(project=project, defaults={'maintenance_state': 'purging'})
    client = APIClient()
    client.force_authenticate(organization.created_by)

    with patch.multiple(
        'mzs.access.policy',
        visible_projects=lambda user: Project.objects.filter(organization=organization),
        has_capability=lambda user, code, project_id=None: code == 'tasks.create',
    ):
        response = client.post(
            f'/api/projects/{project.pk}/import',
            {'file': SimpleUploadedFile('ordinary.json', b'[{"data": {"text": "ordinary"}}]')},
            format='multipart',
        )

    assert response.status_code == 409
    assert response.json()['detail'] == 'Project maintenance is in progress.'
    assert not project.tasks.exists()
    assert not FileUpload.objects.filter(project=project).exists()
    assert not any(path.is_file() for path in tmp_path.rglob('*'))


@pytest.mark.django_db(transaction=True)
def test_url_import_download_precedes_write_transaction(settings, tmp_path):
    from django.db import connection

    settings.MZS_ACCESS_ENFORCED = True
    settings.VERSION_EDITION = 'Community'
    settings.MEDIA_ROOT = tmp_path
    organization = OrganizationFactory()
    project = ProjectFactory(organization=organization)
    client = APIClient()
    client.force_authenticate(organization.created_by)
    url = 'https://example.com/tasks.json'

    def fetch(*args, **kwargs):
        assert not connection.in_atomic_block
        ProjectProfile.objects.update_or_create(project=project, defaults={'maintenance_state': 'purging'})
        return SimpleNamespace(url=url, headers={}, content=b'[{"data": {"text": "remote"}}]')

    with (
        patch('data_import.uploader.ssrf_safe_get', side_effect=fetch),
        patch.multiple(
            'mzs.access.policy',
            visible_projects=lambda user: Project.objects.filter(organization=organization),
            has_capability=lambda user, code, project_id=None: code == 'tasks.create',
        ),
    ):
        response = client.post(
            f'/api/projects/{project.pk}/import', f'url={url}', content_type='application/x-www-form-urlencoded'
        )

    assert response.status_code == 409, response.json()
    assert not project.tasks.exists()
    assert not FileUpload.objects.filter(project=project).exists()
    assert not any(path.is_file() for path in tmp_path.rglob('*'))
