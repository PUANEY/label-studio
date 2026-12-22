"""Ownership and refusal checks for demo reset. Never adopt a pre-existing row."""

from collections import defaultdict
from shutil import rmtree

from core.current_request import CurrentContext
from django.apps import apps
from django.core.management.base import CommandError
from mzs.access.models import AccessAudit
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.delivery.storage import artifact_path
from mzs.jobs.models import Job, JobItem, State
from mzs.model_registry.models import ProjectModelBinding
from mzs.prelabel.models import PrelabelOutput
from tasks.models import Task


class Ownership:
    def __init__(self):
        self.rows = defaultdict(list)
        self.artifact_keys = []

    def remember(self, obj):
        self.rows[obj._meta.label].append(str(obj.pk))
        return obj

    def creation_stamps(self):
        stamps = {}
        for label, ids in self.rows.items():
            model = apps.get_model(label)
            field_names = {field.name for field in model._meta.concrete_fields}
            date_field = next((name for name in ('created_at', 'date_joined') if name in field_names), None)
            if date_field:
                stamps[label] = {
                    str(pk): value.isoformat()
                    for pk, value in model._base_manager.filter(pk__in=ids).values_list('pk', date_field)
                    if value is not None
                }
        return stamps

    def remember_related(self, parent, model_labels):
        # These rows are native creation side effects of a fresh seed root, not discovered on reset.
        for relation in parent._meta.related_objects:
            child = relation.related_model
            if child._meta.label in model_labels:
                for row in child._base_manager.filter(**{relation.field.attname: parent.pk}):
                    self.remember(row)


def _reject_external(rows, queryset):
    owned = rows.get(queryset.model._meta.label, [])
    if queryset.exclude(pk__in=owned).exists():
        raise CommandError(f'Reset refused: unowned {queryset.model._meta.label} refers to demo data.')


def verify_reset_scope(organization_id, rows, stamps):
    # The command holds the org lock and has acquired a SQLite write reservation before here.
    # Inspect reverse FKs including hidden and M2M through rows, even for SET_NULL and PROTECT.
    for label, ids in rows.items():
        model = apps.get_model(label)
        if label in stamps:
            date_field = 'date_joined' if label == 'users.User' else 'created_at'
            live = model._base_manager.select_for_update().filter(pk__in=ids).values_list('pk', date_field)
            if any(value is None or value.isoformat() != stamps[label].get(str(pk)) for pk, value in live):
                raise CommandError(f'Reset refused: unowned replacement {label} uses a former demo ID.')
        else:
            list(model._base_manager.select_for_update().filter(pk__in=ids).values_list('pk', flat=True))
        for field in model._meta.get_fields(include_hidden=True):
            if field.auto_created and not field.concrete and (field.one_to_many or field.one_to_one):
                child = field.related_model
                _reject_external(rows, child._base_manager.filter(**{f'{field.field.attname}__in': ids}))
    project_ids = rows.get('projects.Project', [])
    model_ids = rows.get('mzs.ModelEndpoint', [])
    if ProjectModelBinding.objects.filter(pk__in=project_ids).exclude(model_endpoint_id__in=model_ids).exists():
        raise CommandError('Reset refused: a demo project was bound to an unowned model.')
    # The binding and policy APIs may update existing one-to-one rows in place. Their audit
    # entries identify new operator associations that would not appear as new foreign rows.
    edited = AccessAudit.objects.filter(
        organization_id=organization_id,
        object_id__in=project_ids,
        action__in=('model.binding.set', 'model.binding.clear', 'prelabel.policy.update'),
    )
    if edited.exists():
        raise CommandError('Reset refused: unowned operator changes refer to a demo binding or policy.')
    task_ids = rows.get('tasks.Task', [])
    if Task._base_manager.filter(pk__in=task_ids).exclude(project_id__in=project_ids).exists():
        raise CommandError('Reset refused: an owned demo task was moved outside the demo projects.')
    delivery_ids = rows.get('mzs.Delivery', [])
    _reject_external(rows, Job.objects.filter(project_id__in=project_ids))
    _reject_external(rows, Delivery.objects.filter(project_id__in=project_ids))
    _reject_external(rows, JobItem.objects.filter(task_id__in=task_ids))
    _reject_external(rows, Job.objects.filter(service_identity_id__in=rows.get('mzs.PrelabelServiceIdentity', [])))
    _reject_external(rows, PrelabelOutput.objects.filter(model_endpoint_id__in=model_ids))
    # Result links are typed JSON rather than database foreign keys.
    for model in (Job, JobItem):
        for ref_type, ids in [('project', project_ids), ('task', task_ids), ('delivery', delivery_ids)]:
            if ids:
                values = [int(pk) for pk in ids] + ids if ref_type != 'delivery' else ids
                _reject_external(rows, model.objects.filter(result_ref__type=ref_type, result_ref__id__in=values))


def delete_owned(rows):
    # Job rows keep project IDs as historical references. Remove them explicitly before projects;
    # project deletion releases binding PROTECT links so model records can then be removed.
    previous = CurrentContext.get('bulk_annotation_delete_in_progress')
    CurrentContext.set('bulk_annotation_delete_in_progress', True)
    try:
        Task.delete_tasks_without_signals(Task._base_manager.filter(pk__in=rows.get('tasks.Task', [])))
        for label in ('mzs.Job', 'projects.Project', 'mzs.ModelEndpoint', 'users.User'):
            apps.get_model(label)._base_manager.filter(pk__in=rows.get(label, [])).delete()
    finally:
        CurrentContext.set('bulk_annotation_delete_in_progress', previous)


def check_deliveries(rows, now):
    live = DeliveryFile.objects.filter(
        pk__in=rows.get('mzs.DeliveryFile', []),
        delivery__deleted_at__isnull=True,
        delivery__job__state=State.SUCCEEDED,
        expires_at__gt=now,
    ).select_related('delivery__job')
    kinds = defaultdict(set)
    for item in live:
        if item.attempt == item.delivery.job.attempt and artifact_path(item.storage_key).is_file():
            kinds[str(item.delivery_id)].add(item.kind)
    if any(kinds[pk] != {'manifest', 'package'} for pk in rows.get('mzs.Delivery', [])):
        raise CommandError('Demo delivery files are missing, expired or withdrawn; repair or explicitly use --reset.')


def remove_artifacts(keys):
    for key in reversed(keys):
        path = artifact_path(key)
        if path.is_dir():
            rmtree(path)
        if path.parent.is_dir() and not any(path.parent.iterdir()):
            path.parent.rmdir()
