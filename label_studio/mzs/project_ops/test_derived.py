import os
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from mzs.project_ops.models import ProjectProfile
from projects.models import Project
from projects.tests.factories import ProjectFactory
from rq import Retry
from tasks.tests.factories import TaskFactory


@pytest.mark.django_db
def test_derived_prediction_counters_defer_and_recheck_actor(settings):
    from data_manager.actions.basic import update_tasks_counters_by_ids
    from mzs.project_ops import derived
    from rest_framework.exceptions import PermissionDenied

    settings.MZS_ACCESS_ENFORCED = True
    project = ProjectFactory()
    actor = project.organization.created_by
    task = TaskFactory(project=project)
    profile, _ = ProjectProfile.objects.update_or_create(project=project, defaults={'maintenance_state': 'purging'})
    identity = (actor.pk, project.organization_id, project.pk, ('tasks.view', 'predictions.manage'))
    with (
        patch.object(
            derived, 'get_current_job', return_value=SimpleNamespace(func_name=f'{derived.__name__}.run_derived_project_write')
        ),
        patch('data_manager.actions.basic.update_tasks_counters') as recalculate,
        patch('mzs.access.policy.visible_projects', return_value=Project.objects.filter(pk=project.pk)),
        patch('mzs.access.policy.has_capability', return_value=True),
    ):
        retry = derived.run_derived_project_write(identity, update_tasks_counters_by_ids, [task.pk])
        assert isinstance(retry, Retry)
        assert retry.intervals == [30]
        recalculate.assert_not_called()

        profile.maintenance_state = 'idle'
        profile.save(update_fields=['maintenance_state'])
        with patch('mzs.access.policy.has_capability', return_value=False), pytest.raises(PermissionDenied):
            derived.run_derived_project_write(identity, update_tasks_counters_by_ids, [task.pk])
        recalculate.assert_not_called()

        derived.run_derived_project_write(identity, update_tasks_counters_by_ids, [task.pk])
        assert list(recalculate.call_args.args[0]) == [task]


@pytest.mark.django_db(transaction=True)
def test_derived_job_keeps_same_payload_in_rq_during_maintenance(settings):
    from data_manager.actions.basic import update_tasks_counters_by_ids
    from mzs.project_ops.derived import run_derived_project_write
    from redis import Redis
    from rq import Queue, SimpleWorker
    from rq.job import JobStatus

    redis_url = os.environ.get('MZS_TEST_REDIS_URL')
    if not redis_url:
        pytest.skip('requires MZS_TEST_REDIS_URL pointing to disposable Redis')
    settings.MZS_ACCESS_ENFORCED = True
    project = ProjectFactory()
    task = TaskFactory(project=project)
    profile, _ = ProjectProfile.objects.update_or_create(project=project, defaults={'maintenance_state': 'purging'})
    identity = (project.organization.created_by_id, project.organization_id, project.pk, ('predictions.manage',))
    broker = Redis.from_url(redis_url)
    queue = Queue(f'test-derived-{uuid4()}', connection=broker)
    job = queue.enqueue(run_derived_project_write, identity, update_tasks_counters_by_ids, [task.pk])
    worker = SimpleWorker([queue], connection=broker)
    worker.work(burst=True)
    assert job.get_status() == JobStatus.SCHEDULED
    assert job.id in queue.scheduled_job_registry.get_job_ids()

    profile.maintenance_state = 'idle'
    profile.save(update_fields=['maintenance_state'])
    queue.scheduled_job_registry.remove(job)
    queue.enqueue_job(job)
    with (
        patch('mzs.access.policy.visible_projects', return_value=Project.objects.filter(pk=project.pk)),
        patch('mzs.access.policy.has_capability', return_value=True),
        patch('data_manager.actions.basic.update_tasks_counters') as recalculate,
    ):
        worker.work(burst=True)
        assert list(recalculate.call_args.args[0]) == [task]
    assert job.get_status() == JobStatus.FINISHED
