from types import SimpleNamespace
from unittest.mock import patch

import pytest
from data_manager.actions import basic, cache_labels, data_columns, remove_duplicates
from data_manager.prepare_params import PrepareParams
from mzs.access.models import MemberAccess, Role
from mzs.project_ops.maintenance import MaintenanceLocked
from mzs.project_ops.models import ProjectProfile
from organizations.tests.factories import OrganizationFactory
from projects.tests.factories import ProjectFactory
from rest_framework.exceptions import PermissionDenied
from tasks.tests.factories import AnnotationFactory, TaskFactory


@pytest.mark.django_db
@pytest.mark.parametrize(
    'module, action, code',
    [
        (basic, basic.delete_tasks, 'tasks.bulk_delete'),
        (basic, basic.delete_tasks_annotations, 'annotations.delete'),
        (cache_labels, cache_labels.cache_labels, 'annotations.view'),
        (data_columns, data_columns.add_data_field, 'projects.view'),
        (remove_duplicates, remove_duplicates.remove_duplicates, 'annotations.change'),
    ],
    ids=['tasks', 'annotations', 'cache-labels', 'columns', 'duplicates'],
)
def test_queued_action_checks_current_grants(settings, module, action, code):
    settings.MZS_ACCESS_ENFORCED = True
    settings.ADD_OR_MODIFY_COLUMNS_ASYNC_THRESHOLD = 1
    org = OrganizationFactory()
    actor = org.created_by
    project = ProjectFactory(organization=org)
    task = TaskFactory(project=project, data={'text': 'example'})
    TaskFactory(project=project, data=task.data)
    annotation = AnnotationFactory(task=task, project=project, completed_by=actor, result=[])
    grants = [
        'projects.view',
        'projects.change',
        'tasks.view',
        'tasks.change',
        'tasks.bulk_delete',
        'annotations.view',
        'annotations.change',
        'annotations.delete',
    ]
    role = Role.objects.create(organization=org, key='worker-test', name='Worker test', permission_codes=grants)
    access = MemberAccess.objects.create(member=org.members.get(user=actor))
    access.roles.add(role)
    request = SimpleNamespace(user=actor, data={'annotator': str(actor.pk), 'column_name': 'new', 'value': 'value'})
    with (
        patch.object(module, 'start_job_async_or_sync', return_value=SimpleNamespace(id='queued')) as enqueue,
        patch.object(data_columns, 'add_or_modify_columns_enabled', return_value=True),
    ):
        action(
            project,
            project.tasks.filter(pk=task.pk),
            request=request,
            prepare_params=PrepareParams(project=project.pk),
        )
        assert enqueue.call_count == 1
        assert project.tasks.filter(pk=task.pk).exists()
        role.permission_codes = [grant for grant in grants if grant != code]
        role.save(update_fields=['permission_codes'])
        (worker, *args), kwargs = enqueue.call_args
        kwargs = {
            key: value for key, value in kwargs.items() if key not in {'queue_name', 'job_timeout', 'job_tenant'}
        }
        with pytest.raises(PermissionDenied):
            worker(*args, **kwargs)
        task.refresh_from_db()
        assert task.project_id == project.pk
        assert task.data == {'text': 'example'}
        assert task.annotations.filter(pk=annotation.pk).exists()

        role.permission_codes = grants
        role.save(update_fields=['permission_codes'])
        profile, _ = ProjectProfile.objects.update_or_create(
            project=project, defaults={'maintenance_state': 'purging'}
        )
        with pytest.raises(MaintenanceLocked):
            worker(*args, **kwargs)
        profile.maintenance_state = ''
        profile.save(update_fields=['maintenance_state'])
        worker(*args, **kwargs)

    if action is basic.delete_tasks:
        assert not project.tasks.filter(pk=task.pk).exists()
    elif action is basic.delete_tasks_annotations:
        assert not task.annotations.filter(pk=annotation.pk).exists()
    elif action in (cache_labels.cache_labels, data_columns.add_data_field):
        task.refresh_from_db()
        column = 'cache_all' if action is cache_labels.cache_labels else 'new'
        assert column in task.data
