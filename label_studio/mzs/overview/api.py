"""B2 home overview. Aggregates share the project list scope and the Task.is_labeled definition."""

from collections import Counter
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from data_import.models import FileUpload
from django.conf import settings
from django.core.cache import cache
from django.db.models import F
from django.utils import timezone
from mzs.access.api_base import AccessView
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.model_registry.models import ModelEndpoint
from mzs.project_ops.models import ProjectProfile
from mzs.project_ops.services import annotated_projects, project_data, status_of
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from tasks.models import Annotation, Task

TREND_DAYS = 14
RECENT_PROJECTS = 10
STORAGE_CACHE_SECONDS = 60


def _storage_inventory(org_id, project_ids, as_of, *, include_deliveries=True):
    """Count available managed files as of the snapshot, not physical bucket usage."""
    cache_key = f'mzs:overview:storage:{org_id}:{int(include_deliveries)}'
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    objects = {}
    coverage = 'managed_only'
    upload_inventory_ok = delivery_inventory_ok = False
    try:
        uploads = FileUpload.objects.filter(project_id__in=project_ids).only('file')
        for upload in uploads.iterator(chunk_size=500):
            key = upload.file.name
            if key and key not in objects:
                try:
                    objects[key] = upload.file.size
                except Exception:  # Storage backends raise provider-specific metadata errors.
                    coverage = 'partial'
        upload_inventory_ok = True
    except Exception:  # storage metadata may be inaccessible; retain known delivery inventory
        coverage = 'partial'

    if include_deliveries:
        try:
            for item in (
                DeliveryFile.objects.filter(
                    delivery__org_id=org_id,
                    delivery__project_id__in=project_ids,
                    delivery__deleted_at__isnull=True,
                    delivery__job__state='succeeded',
                    attempt=F('delivery__job__attempt'),
                    expires_at__gt=as_of,
                )
                .only('storage_key', 'size_bytes')
                .iterator(chunk_size=500)
            ):
                objects.setdefault(item.storage_key, item.size_bytes)
            delivery_inventory_ok = True
        except Exception:
            coverage = 'partial'
    if not upload_inventory_ok and not delivery_inventory_ok:
        coverage = 'unavailable'

    # External links can only downgrade an otherwise complete managed inventory.
    if coverage == 'managed_only':
        task_data = Task.objects.filter(project_id__in=project_ids).values_list('data', flat=True)
        if any(_has_external_url(data) for data in task_data.iterator(chunk_size=500)):
            coverage = 'partial'
    result = {
        'bytes': sum(objects.values()) if coverage != 'unavailable' else None,
        'file_count': len(objects) if coverage != 'unavailable' else None,
        'as_of': as_of.isoformat(),
        'coverage': coverage,
    }
    cache.set(cache_key, result, STORAGE_CACHE_SECONDS)
    return result


def _has_external_url(value):
    if isinstance(value, str):
        return value.startswith(('http://', 'https://'))
    if isinstance(value, dict):
        return any(_has_external_url(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_external_url(item) for item in value)
    return False


def _recent_activity(projects, project_ids):
    """Latest project create, task/import, annotation or explicit workbench-start event."""
    from django.db.models import Max

    latest = {project.pk: project.created_at for project in projects}
    for rows in (
        Task.objects.filter(project_id__in=project_ids).values('project_id').annotate(when=Max('created_at')),
        FileUpload.objects.filter(project_id__in=project_ids).values('project_id').annotate(when=Max('created_at')),
        Annotation.objects.filter(project_id__in=project_ids, was_cancelled=False)
        .values('project_id')
        .annotate(when=Max('updated_at')),
        ProjectProfile.objects.filter(project_id__in=project_ids)
        .values('project_id')
        .annotate(when=Max('last_activity_at')),
    ):
        for row in rows:
            if row['when'] and row['when'] > latest[row['project_id']]:
                latest[row['project_id']] = row['when']
    return sorted(projects, key=lambda project: (latest[project.pk], project.pk), reverse=True)[:RECENT_PROJECTS]


class Overview(AccessView):
    capability = 'dashboard.view'

    def get(self, request):
        if 'projects.view' not in self.codes:
            raise PermissionDenied()
        projects = list(annotated_projects(self.org_id).select_related('created_by'))
        project_ids = [project.pk for project in projects]
        total = sum(project.mzs_total for project in projects)
        finished = sum(project.mzs_finished for project in projects)
        tz = ZoneInfo(settings.TIME_ZONE)
        now = timezone.now().astimezone(tz)
        days = [(now.date() - timedelta(days=offset)) for offset in range(TREND_DAYS - 1, -1, -1)]
        window_start = datetime.combine(days[0], time.min, tzinfo=tz)
        buckets = Counter()
        task_created = Task.objects.filter(project_id__in=project_ids, created_at__gte=window_start)
        created = task_created.values_list('created_at', flat=True)
        for created_at in created.iterator(chunk_size=1000):
            buckets[created_at.astimezone(tz).date()] += 1
        recent = _recent_activity(projects, project_ids)
        can_view_deliveries = 'deliveries.view' in self.codes
        storage = _storage_inventory(
            self.org_id,
            project_ids,
            now,
            include_deliveries=can_view_deliveries and 'deliveries.download' in self.codes,
        )
        return Response(
            {
                'project_count': len(projects),
                'active_project_count': sum(status_of(project) == 'in_progress' for project in projects),
                'task_count': total,
                'finished_task_count': finished,
                'pending_task_count': total - finished,
                'annotation_count': (
                    Annotation.objects.filter(project_id__in=project_ids, was_cancelled=False).count()
                    if 'annotations.view' in self.codes
                    else None
                ),
                'model_count': (
                    ModelEndpoint.objects.filter(organization_id=self.org_id).count()
                    if 'models.view' in self.codes
                    else None
                ),
                'delivery_count': (
                    Delivery.objects.filter(
                        org_id=self.org_id, project_id__in=project_ids, deleted_at__isnull=True
                    ).count()
                    if can_view_deliveries
                    else None
                ),
                'completion_rate': (finished / total) if total else None,
                'storage': storage,
                'recent_projects': [project_data(project) for project in recent],
                'trend': [{'date': day.isoformat(), 'task_count': buckets.get(day, 0)} for day in days],
                'as_of': now.isoformat(),
                'timezone': str(tz),
            }
        )
