"""Ownership and refusal checks for demo reset. Never adopt a pre-existing row."""

from collections import defaultdict
from uuid import UUID

from core.current_request import CurrentContext
from django.apps import apps
from django.core.management.base import CommandError
from django.db import connection
from mzs.access.models import AccessAudit
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.delivery.storage import artifact_path
from mzs.demo_models import DemoSeedRow
from mzs.jobs.models import Job, JobItem, State
from mzs.model_registry.models import ProjectModelBinding
from mzs.prelabel.models import PrelabelOutput
from tasks.models import Task

# Include relationships stored as plain IDs or JSON. All declared forward FKs are added below.
EXTRA_RELATIONSHIPS = {
    'mzs.Job': ('project_id', 'service_identity_id', 'result_ref', 'config_snapshot'),
    'mzs.JobItem': ('task_id', 'result_ref'),
    'mzs.PrelabelOutput': ('model_endpoint_id',),
    'mzs.Delivery': ('project_id', 'snapshot_key', 'selection'),
    'mzs.DeliveryFile': ('storage_key',),
}


def _object_id(pk):
    return str(pk).replace('-', '')


def _relationships(obj):
    fields = {f.attname for f in obj._meta.concrete_fields if f.is_relation} | set(
        EXTRA_RELATIONSHIPS.get(obj._meta.label, ())
    )
    return {
        name: str(value) if isinstance(value, UUID) else value
        for name in fields
        if (value := getattr(obj, name)) is not None
    }


def _verify_triggers(tables):
    # SQLite table remakes can drop triggers. Refuse to use any such ledger until repaired.
    with connection.cursor() as cursor:
        if connection.vendor == 'sqlite':
            cursor.execute("SELECT name, tbl_name FROM sqlite_master WHERE type = 'trigger'")
            live = set(cursor.fetchall())
            expected = {
                (f'mzs_demo_{event}_{table}', table) for table in tables for event in ('insert', 'delete', 'update')
            }
        else:
            cursor.execute("""
                SELECT tgname, relname FROM pg_trigger JOIN pg_class ON tgrelid = pg_class.oid
                WHERE tgname = 'mzs_demo_forget' AND tgenabled IN ('O', 'A')
                  AND pg_table_is_visible(pg_class.oid)
            """)
            live = set(cursor.fetchall())
            expected = {('mzs_demo_forget', table) for table in tables}
    if not expected <= live:
        raise CommandError('Demo seed refused: database ownership triggers are missing.')


class Ownership:
    def __init__(self):
        self.rows = defaultdict(list)
        self.artifact_keys = {}

    def remember(self, obj):
        self.rows[obj._meta.label].append(str(obj.pk))
        return obj

    def claim_rows(self, ledger):
        models = {apps.get_model(label): ids for label, ids in self.rows.items()}
        _verify_triggers(model._meta.db_table for model in models)
        DemoSeedRow.objects.bulk_create(
            [
                DemoSeedRow(
                    seed=ledger,
                    table_name=model._meta.db_table,
                    object_id=_object_id(obj.pk),
                    relationships=_relationships(obj),
                )
                for model, ids in models.items()
                for obj in model._base_manager.filter(pk__in=ids)
            ]
        )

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


def verify_claims(ledger, *, reset):
    operation = 'Reset refused' if reset else 'Demo seed integrity check failed'
    if not isinstance(ledger.artifact_keys, dict) or not ledger.rows:
        raise CommandError(f'{operation}: legacy ledger has no proven ownership. Use a fresh demo organization.')
    models = {apps.get_model(label): ids for label, ids in sorted(ledger.rows.items())}
    _verify_triggers(model._meta.db_table for model in models)
    # Lock every registered row in a stable order before checking its claim and relationships.
    locked = {
        model: {str(obj.pk): obj for obj in model._base_manager.select_for_update().filter(pk__in=ids).order_by('pk')}
        for model, ids in models.items()
    }
    claims = {
        (table, pk): relationships
        for table, pk, relationships in ledger.claims.values_list('table_name', 'object_id', 'relationships')
    }
    for model, ids in models.items():
        label = model._meta.label
        if locked[model].keys() != set(ids):
            raise CommandError(f'{operation}: missing owned {label} row.')
        for row in locked[model].values():
            previous = claims.get((model._meta.db_table, _object_id(row.pk)))
            if previous is None:
                raise CommandError(f'{operation}: unowned replacement {label} uses a former demo ID.')
            if any(
                getattr(row, field, ledger.organization_id) != ledger.organization_id
                for field in ('organization_id', 'org_id', 'active_organization_id')
            ):
                raise CommandError(f'{operation}: {label} organization changed.')
            if previous != _relationships(row):
                if isinstance(row, ProjectModelBinding) and str(row.model_endpoint_id) not in ledger.rows.get(
                    'mzs.ModelEndpoint', []
                ):
                    raise CommandError(f'{operation}: a demo project was bound to an unowned model.')
                raise CommandError(f'{operation}: {label} relationships changed.')


def verify_reset_scope(ledger):
    verify_claims(ledger, reset=True)
    rows = ledger.rows
    # Inspect reverse FKs including hidden and M2M through rows, even for SET_NULL and PROTECT.
    for label, ids in rows.items():
        model = apps.get_model(label)
        for field in model._meta.get_fields(include_hidden=True):
            if field.auto_created and not field.concrete and (field.one_to_many or field.one_to_one):
                child = field.related_model
                _reject_external(rows, child._base_manager.filter(**{f'{field.field.attname}__in': ids}))
    project_ids = rows.get('projects.Project', [])
    model_ids = rows.get('mzs.ModelEndpoint', [])
    # The binding and policy APIs may update existing one-to-one rows in place. Their audit
    # entries identify new operator associations that would not appear as new foreign rows.
    edited = AccessAudit.objects.filter(
        organization_id=ledger.organization_id,
        object_id__in=project_ids,
        action__in=('model.binding.set', 'model.binding.clear', 'prelabel.policy.update'),
    )
    if edited.exists():
        raise CommandError('Reset refused: unowned operator changes refer to a demo binding or policy.')
    task_ids = rows.get('tasks.Task', [])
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
