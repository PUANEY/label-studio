"""B2 home overview. Aggregates share the project list scope and the Task.is_labeled definition."""

from collections import Counter
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone
from mzs.access.api_base import AccessView
from mzs.project_ops.services import annotated_projects, project_data, status_filter
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from tasks.models import Task

TREND_DAYS = 14
RECENT_PROJECTS = 10


class Overview(AccessView):
    capability = 'dashboard.view'

    def get(self, request):
        if 'projects.view' not in self.codes:
            raise PermissionDenied()
        projects = annotated_projects(self.org_id)
        project_ids = projects.values('pk')
        aggregates = Task.objects.filter(project_id__in=project_ids).aggregate(
            total=Count('pk'),
            finished=Count('pk', filter=Q(is_labeled=True)),
        )
        total, finished = aggregates['total'], aggregates['finished']
        tz = ZoneInfo(settings.TIME_ZONE)
        now = timezone.now().astimezone(tz)
        days = [(now.date() - timedelta(days=offset)) for offset in range(TREND_DAYS - 1, -1, -1)]
        window_start = datetime.combine(days[0], time.min, tzinfo=tz)
        buckets = Counter()
        created = Task.objects.filter(project_id__in=project_ids, created_at__gte=window_start).values_list(
            'created_at', flat=True
        )
        for created_at in created.iterator(chunk_size=1000):
            buckets[created_at.astimezone(tz).date()] += 1
        recent = (
            projects.select_related('created_by')
            .order_by('-created_at', '-pk')[:RECENT_PROJECTS]
        )
        return Response(
            {
                'project_count': projects.count(),
                'active_project_count': projects.filter(status_filter('in_progress')).count(),
                'task_count': total,
                'finished_task_count': finished,
                'completion_rate': (finished / total) if total else None,
                # Managed storage inventory is not implemented; unknown must not masquerade as zero.
                'storage': {'bytes': None, 'file_count': None, 'as_of': None, 'coverage': 'unavailable'},
                'recent_projects': [project_data(project) for project in recent],
                'trend': [{'date': day.isoformat(), 'task_count': buckets.get(day, 0)} for day in days],
                'as_of': now.isoformat(),
                'timezone': str(tz),
            }
        )
