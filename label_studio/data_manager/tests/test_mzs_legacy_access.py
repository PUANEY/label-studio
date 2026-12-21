from unittest.mock import patch

from django.test import override_settings
from organizations.tests.factories import OrganizationFactory
from projects.models import Project
from projects.tests.factories import ProjectFactory
from rest_framework.test import APITestCase
from tasks.models import Task
from tasks.tests.factories import AnnotationFactory, TaskFactory


@override_settings(MZS_ACCESS_ENFORCED=True)
class TestProtectedLegacyActions(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = OrganizationFactory()
        cls.project = ProjectFactory(organization=cls.org)
        cls.task = TaskFactory(project=cls.project)
        cls.foreign_task = TaskFactory(project=ProjectFactory(organization=OrganizationFactory()))

    def setUp(self):
        self.client.force_authenticate(self.org.created_by)
        self.capabilities = {'tasks.view', 'tasks.bulk_delete', 'projects.purge', 'projects.view'}
        policy = patch.multiple(
            'mzs.access.policy',
            has_capability=lambda user, code, project_id=None: code in self.capabilities,
            visible_projects=lambda user: Project.objects.filter(organization=self.org),
        )
        policy.start()
        self.addCleanup(policy.stop)
        self.url = f'/api/dm/actions/?project={self.project.pk}&id=delete_tasks'

    def test_project_task_purge_requires_confirmation(self):
        response = self.client.delete(f'/api/projects/{self.project.pk}/tasks/')
        assert response.status_code == 409
        assert response.json()['code'] == 'PURGE_CONFIRMATION_REQUIRED'
        assert Task.objects.filter(pk=self.task.pk).exists()

    def test_bulk_delete_requires_nonempty_explicit_ids(self):
        response = self.client.post(self.url, {'selectedItems': {'all': False, 'included': []}}, format='json')
        assert response.status_code == 400
        assert Task.objects.filter(pk=self.task.pk).exists()

    def test_bulk_delete_validates_every_selected_id(self):
        ids = [self.task.pk, self.foreign_task.pk]
        response = self.client.post(self.url, {'selectedItems': {'all': False, 'included': ids}}, format='json')
        assert response.status_code == 404
        assert Task.objects.filter(pk__in=ids).count() == 2

    def test_read_only_next_does_not_lock_or_call_prediction_backend(self):
        self.capabilities.add('predictions.view')
        with (
            patch('projects.api.get_next_task') as select_and_lock,
            patch('tasks.models.Task.get_predictions_for_prelabeling') as live_predictions,
        ):
            response = self.client.get(f'/api/projects/{self.project.pk}/next/')
        assert response.status_code == 200
        assert response.json()['id'] == self.task.pk
        select_and_lock.assert_not_called()
        live_predictions.assert_not_called()

    def test_cross_organization_task_is_not_visible(self):
        response = self.client.get(f'/api/tasks/{self.foreign_task.pk}/')
        assert response.status_code == 404

    def test_annotation_capability_alone_cannot_change_another_authors_annotation(self):
        self.capabilities.add('annotations.change')
        annotation = AnnotationFactory(task=self.task, project=self.project, completed_by=self.foreign_task.project.created_by)
        original = annotation.result
        response = self.client.patch(f'/api/annotations/{annotation.pk}/', {'result': []}, format='json')
        assert response.status_code == 403
        annotation.refresh_from_db()
        assert annotation.result == original

    def test_unsupported_action_is_denied(self):
        response = self.client.post(f'/api/dm/actions/?project={self.project.pk}&id=unregistered', {}, format='json')
        assert response.status_code == 403

    def test_action_is_hidden_and_denied_without_action_capability(self):
        self.capabilities.remove('tasks.bulk_delete')
        response = self.client.get(f'/api/dm/actions/?project={self.project.pk}')
        assert response.status_code == 200
        assert 'delete_tasks' not in {action['id'] for action in response.json()}
        response = self.client.post(
            self.url, {'selectedItems': {'all': False, 'included': [self.task.pk]}}, format='json'
        )
        assert response.status_code == 403
        assert Task.objects.filter(pk=self.task.pk).exists()
