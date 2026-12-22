from importlib import import_module
from types import SimpleNamespace

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from core.models import AsyncMigrationStatus
from data_manager.models import View
from projects.tests.factories import ProjectFactory
from tasks.models import Annotation
from tasks.tests.factories import AnnotationFactory

migration = import_module('data_manager.migrations.0016_migrate_agreement_selected_annotators_to_unique')


@pytest.fixture
def history():
    statuses = AsyncMigrationStatus.objects.filter(name=migration.migration_name)
    statuses.delete()
    project = ProjectFactory()
    annotation = AnnotationFactory(task__project=project)
    other = AnnotationFactory()
    assert other.project_id != project.pk
    return statuses, project, annotation.completed_by_id


@pytest.mark.django_db
@pytest.mark.parametrize('sentinel', ['all', ['all'], ['all', 9], {'all': True, 'ids': []}, {'all': False, 'ids': [9]}])
def test_0016_preserves_sentinel_and_nested_selection(history, sentinel):
    statuses, project, _ = history
    data = {'agreement_selected': {'annotators': sentinel, 'models': ['v1'], 'ground_truth': True}}
    view = View.objects.create(project=project, data=data)

    migration.forward_migration()

    view.refresh_from_db()
    assert view.data == data
    assert statuses.get().status == AsyncMigrationStatus.STATUS_FINISHED


@pytest.mark.django_db
@pytest.mark.parametrize('legacy', [[], [123, '456']])
def test_0016_migrates_legacy_lists(history, legacy):
    statuses, project, annotator_id = history
    data = {'agreement_selected': {'annotators': legacy, 'models': ['v1'], 'ground_truth': True}, 'ordering': ['id']}
    view = View.objects.create(project=project, data=data)

    migration.forward_migration()

    view.refresh_from_db()
    data['agreement_selected']['annotators'] = [annotator_id]
    assert view.data == data
    assert statuses.get().status == AsyncMigrationStatus.STATUS_FINISHED


@pytest.mark.django_db
def test_leaf_migration_recovers_applied_0016_with_started_status(history):
    statuses, project, annotator_id = history
    started = statuses.create(name=migration.migration_name, status=AsyncMigrationStatus.STATUS_STARTED)
    legacy = View.objects.create(project=project, data={'agreement_selected': {'annotators': [123]}})
    sentinel = View.objects.create(project=project, data={'agreement_selected': {'annotators': 'all'}})
    nested_data = {'agreement_selected': {'annotators': {'all': False, 'ids': [9]}, 'ground_truth': True}}
    nested = View.objects.create(project=project, data=nested_data)

    executor = MigrationExecutor(connection)
    assert ('data_manager', migration.migration_name) in executor.loader.applied_migrations
    [(app_label, name)] = executor.loader.graph.leaf_nodes('data_manager')
    assert name.startswith('0022_')
    # The test database is already at the leaf. Reconstruct the deployed plan
    # with only the recovery migration pending, without editing the recorder.
    executor.loader.applied_migrations.pop((app_label, name))
    [(leaf, backwards)] = executor.migration_plan([(app_label, name)])
    assert not backwards
    leaf.operations[0].code(None, SimpleNamespace(connection=connection))

    assert statuses.get().pk == started.pk
    assert statuses.get().status == AsyncMigrationStatus.STATUS_FINISHED
    legacy.refresh_from_db()
    sentinel.refresh_from_db()
    nested.refresh_from_db()
    assert legacy.data == {'agreement_selected': {'annotators': [annotator_id]}}
    assert sentinel.data == {'agreement_selected': {'annotators': 'all'}}
    assert nested.data == nested_data

    # A duplicate worker must not process subsequent user edits once recovery finishes.
    View.objects.filter(pk=legacy.pk).update(data={'agreement_selected': {'annotators': [456]}})
    migration.forward_migration()
    legacy.refresh_from_db()
    assert legacy.data == {'agreement_selected': {'annotators': [456]}}


@pytest.mark.django_db
def test_0016_does_not_overwrite_an_edit_after_reading_the_view(history):
    statuses, project, _ = history
    view = View.objects.create(project=project, data={'agreement_selected': {'annotators': [123]}})
    edited = {'agreement_selected': {'annotators': {'all': False, 'ids': [9]}}, 'ordering': ['-id']}
    annotation_table = Annotation._meta.db_table
    read_annotations = False

    def edit_after_view_read(execute, sql, params, many, context):
        nonlocal read_annotations
        if not read_annotations and sql.startswith('SELECT') and annotation_table in sql:
            read_annotations = True
            View.objects.filter(pk=view.pk).update(data=edited)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(edit_after_view_read):
        migration.forward_migration()

    assert read_annotations
    view.refresh_from_db()
    assert view.data == edited
    assert statuses.get().status == AsyncMigrationStatus.STATUS_FINISHED
