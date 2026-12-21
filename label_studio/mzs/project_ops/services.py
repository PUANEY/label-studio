"""Shared B2 project scope, statistics and summary helpers.

The project list, project detail and the overview endpoint all read the same scope and the same
``Task.is_labeled`` definition, so every caller goes through this module.
"""

from django.db.models import Count, Exists, F, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from projects.models import Project
from tasks.models import Annotation, Task

from .models import ProjectProfile

STATUSES = ('pending', 'in_progress', 'completed')


def scoped_projects(org_id):
    """Committed projects of one organization. Drafts never take part in lists or aggregates."""
    return Project.objects.filter(organization_id=org_id, is_draft=False)


def _task_count(**filters):
    tasks = Task.objects.filter(project_id=OuterRef('pk'), **filters)
    return Coalesce(Subquery(tasks.values('project_id').annotate(total=Count('pk')).values('total')), 0)


def annotated_projects(org_id):
    """Scoped projects with the counters and activity flags the summary and status need."""
    return scoped_projects(org_id).annotate(
        mzs_total=_task_count(),
        mzs_finished=_task_count(is_labeled=True),
        mzs_version=Coalesce(
            Subquery(ProjectProfile.objects.filter(project_id=OuterRef('pk')).values('version')), 1
        ),
        mzs_started=Exists(ProjectProfile.objects.filter(project_id=OuterRef('pk'), started_at__isnull=False)),
        mzs_annotated=Exists(Annotation.objects.filter(project_id=OuterRef('pk'), was_cancelled=False)),
    )


def status_filter(status):
    """Translate the wire status into a queryset filter over the annotated queryset."""
    completed = Q(mzs_total__gt=0, mzs_finished=F('mzs_total'))
    started = Q(mzs_started=True) | Q(mzs_annotated=True)
    if status == 'completed':
        return completed
    if status == 'in_progress':
        return ~completed & started
    return ~completed & ~started


def status_of(project):
    if project.mzs_total and project.mzs_finished == project.mzs_total:
        return 'completed'
    if project.mzs_started or project.mzs_annotated:
        return 'in_progress'
    return 'pending'


def creator_data(user):
    if user is None:
        return None
    return {'id': user.pk, 'display_name': user.get_full_name() or user.email}


def project_data(project):
    """ProjectSummary as frozen in W0."""
    return {
        'id': project.pk,
        'title': project.title,
        'description': project.description or '',
        'color': project.color,
        'creator': creator_data(project.created_by),
        'created_at': project.created_at.isoformat(),
        'total': project.mzs_total,
        'finished': project.mzs_finished,
        'status': status_of(project),
        'version': project.mzs_version,
    }


def policy_data(policy):
    return {
        'enabled': policy.enabled,
        'trigger': policy.trigger,
        'display_threshold': policy.display_threshold,
        'auto_accept': policy.auto_accept,
        'accept_threshold': policy.accept_threshold,
        'version': policy.version,
    }
