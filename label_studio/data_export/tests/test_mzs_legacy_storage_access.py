import json
from pathlib import Path
from tempfile import TemporaryDirectory

from data_export.models import Export
from data_import.models import FileUpload
from django.test import override_settings
from io_storages.base_models import import_sync_background
from io_storages.s3.models import S3ImportStorage
from mzs.access.models import MemberAccess, Role
from organizations.models import OrganizationMember
from organizations.tests.factories import OrganizationFactory
from projects.tests.factories import ProjectFactory
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APITestCase


@override_settings(MZS_ACCESS_ENFORCED=True)
class TestLegacyStorageAccess(APITestCase):
    def grant(self, org, *codes):
        member, _ = OrganizationMember.objects.get_or_create(organization=org, user=org.created_by)
        access, _ = MemberAccess.objects.get_or_create(member=member)
        access.roles.add(Role.objects.create(organization=org, key='storage_test', name='Storage test', permission_codes=codes))
        self.client.force_authenticate(org.created_by)

    def test_storage_role_revocation_takes_effect_on_next_request(self):
        org = OrganizationFactory()
        self.grant(org, 'storages.manage')
        assert self.client.get('/api/storages/types').status_code == 200
        MemberAccess.objects.filter(member__user=org.created_by).update(enabled=False)
        assert self.client.get('/api/storages/types').status_code == 403

    def test_export_formats_require_project_in_current_organization(self):
        org = OrganizationFactory()
        own_project = ProjectFactory(organization=org)
        foreign_project = ProjectFactory(organization=OrganizationFactory())
        self.grant(org, 'projects.view', 'deliveries.view')
        assert self.client.get(f'/api/projects/{own_project.pk}/export/formats').status_code == 200
        assert self.client.get(f'/api/projects/{foreign_project.pk}/export/formats').status_code == 404

    def test_legacy_export_list_and_auth_use_the_persisted_file_identity(self):
        org = OrganizationFactory()
        project = ProjectFactory(organization=org)
        self.grant(org, 'projects.view', 'deliveries.download')
        name = 'project-Old Title-at-2021-01-01-00-00-12345678.json'
        url = '/export/project-Old%20Title-at-2021-01-01-00-00-12345678.json'
        with TemporaryDirectory() as export_dir, override_settings(EXPORT_DIR=export_dir):
            result = Path(export_dir) / name
            result.write_text('[]', encoding='utf-8')
            result.with_name(f'{result.stem}-info.json').write_text(
                json.dumps({'project': {'id': project.pk}, 'download': {'result_filename': f'/old/export/{name}'}}),
                encoding='utf-8',
            )
            response = self.client.get(f'/api/projects/{project.pk}/export/files')
            assert response.status_code == 200
            assert response.json() == {'export_files': [{'name': result.stem, 'url': url}]}
            assert self.client.get('/api/auth/export/', HTTP_X_ORIGINAL_URI=url).status_code == 200
            assert self.client.get('/api/auth/export/').status_code == 403

            MemberAccess.objects.filter(member__user=org.created_by).update(enabled=False)
            assert self.client.get('/api/auth/export/', HTTP_X_ORIGINAL_URI=url).status_code == 403

    def test_legacy_export_requires_a_matching_local_result_and_sidecar(self):
        org = OrganizationFactory()
        project = ProjectFactory(organization=org)
        self.grant(org, 'projects.view', 'deliveries.download')
        name = f'project-{project.pk}-at-2021-01-01-00-00-12345678.json'
        foreign_project = ProjectFactory(organization=OrganizationFactory())
        with TemporaryDirectory() as export_dir, override_settings(EXPORT_DIR=export_dir):
            result = Path(export_dir) / name
            sidecar = result.with_name(f'{result.stem}-info.json')
            result.write_text('[]', encoding='utf-8')
            for metadata in (
                None,
                '{',
                json.dumps({'project': {'id': project.pk}, 'download': {'result_filename': 'other.json'}}),
                json.dumps({'project': {'id': foreign_project.pk}, 'download': {'result_filename': name}}),
            ):
                with self.subTest(metadata=metadata):
                    if metadata is not None:
                        sidecar.write_text(metadata, encoding='utf-8')
                    response = self.client.get(f'/api/projects/{project.pk}/export/files')
                    assert response.status_code == 200
                    assert response.json() == {'export_files': []}
                    assert self.client.get('/api/auth/export/', HTTP_X_ORIGINAL_URI=f'/export/{name}').status_code == 403

    def test_legacy_export_does_not_authorize_symlinked_files(self):
        org = OrganizationFactory()
        project = ProjectFactory(organization=org)
        self.grant(org, 'projects.view', 'deliveries.download')
        with TemporaryDirectory() as export_dir, override_settings(EXPORT_DIR=export_dir):
            directory = Path(export_dir)
            result = directory / 'project-legacy.json'
            actual_result = directory / 'result.data'
            actual_result.write_text('[]', encoding='utf-8')
            result.symlink_to(actual_result)
            sidecar = directory / 'project-legacy-info.json'
            actual_sidecar = directory / 'metadata.data'
            actual_sidecar.write_text(
                json.dumps({'project': {'id': project.pk}, 'download': {'result_filename': result.name}}),
                encoding='utf-8',
            )
            sidecar.write_bytes(actual_sidecar.read_bytes())
            for symlinked in ('result', 'sidecar'):
                with self.subTest(symlinked=symlinked):
                    if symlinked == 'sidecar':
                        result.unlink()
                        result.write_bytes(actual_result.read_bytes())
                        sidecar.unlink()
                        sidecar.symlink_to(actual_sidecar)
                    response = self.client.get(f'/api/projects/{project.pk}/export/files')
                    assert response.status_code == 200
                    assert response.json() == {'export_files': []}
                    assert self.client.get(
                        '/api/auth/export/', HTTP_X_ORIGINAL_URI=f'/export/{result.name}'
                    ).status_code == 403

    def test_snapshot_conversion_requires_exact_project(self):
        org = OrganizationFactory()
        project = ProjectFactory(organization=org)
        other_project = ProjectFactory(organization=org)
        snapshot = Export.objects.create(project=other_project)
        self.grant(org, 'projects.view', 'deliveries.create')
        response = self.client.post(f'/api/projects/{project.pk}/exports/{snapshot.pk}/convert', {}, format='json')
        assert response.status_code == 404

    def test_upload_metadata_requires_tasks_view(self):
        org = OrganizationFactory()
        project = ProjectFactory(organization=org)
        upload = FileUpload.objects.create(project=project, user=org.created_by, file=f'upload/{project.pk}/sample.csv')
        self.grant(org, 'projects.view')
        assert self.client.get(f'/api/import/file-upload/{upload.pk}').status_code == 403

    def test_storage_validation_requires_source_and_target_to_match(self):
        org = OrganizationFactory()
        project = ProjectFactory(organization=org)
        other_project = ProjectFactory(organization=org)
        storage = S3ImportStorage.objects.create(project=other_project)
        self.grant(org, 'projects.view', 'storages.manage')
        response = self.client.post('/api/storages/s3/validate', {'id': storage.pk, 'project': project.pk}, format='json')
        assert response.status_code == 404

    def test_storage_worker_rechecks_revoked_actor(self):
        org = OrganizationFactory()
        project = ProjectFactory(organization=org)
        storage = S3ImportStorage.objects.create(project=project)
        self.grant(org, 'projects.view', 'storages.manage', 'tasks.create')
        MemberAccess.objects.filter(member__user=org.created_by).update(enabled=False)
        with self.assertRaises(PermissionDenied):
            import_sync_background(
                S3ImportStorage, storage.pk, actor_id=org.created_by_id, actor_organization_id=org.pk
            )

    def test_unmapped_member_cannot_manage_storage(self):
        org = OrganizationFactory()
        self.client.force_authenticate(org.created_by)
        response = self.client.get('/api/storages/types')
        assert response.status_code == 403

    def test_unmapped_member_cannot_list_export_formats(self):
        org = OrganizationFactory()
        project = ProjectFactory(organization=org)
        self.client.force_authenticate(org.created_by)
        response = self.client.get(f'/api/projects/{project.pk}/export/formats')
        assert response.status_code in (403, 404)
