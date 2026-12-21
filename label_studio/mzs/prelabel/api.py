"""Prelabel API (W0 contract): batch preview, batch submit and the single-task entry point."""

from django.db import OperationalError
from django.http import Http404
from mzs.access.api_base import AccessError, AccessView, StrictInput, validated
from mzs.jobs.api import serialize
from mzs.jobs.models import Kind
from mzs.jobs.service import execution_codes
from mzs.project_ops.services import scoped_projects
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler
from tasks.models import Task

from .selection import SCOPES, preview_counts
from .service import accept_batch, accept_single, plan

TRIGGER_NAMES = ('manual', 'on_open')


class SelectionInput(StrictInput):
    scope = serializers.ChoiceField(choices=SCOPES, required=False, default='unlabeled_without_prediction')
    task_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=2**63 - 1), required=False, allow_empty=False
    )
    overwrite = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        if attrs['scope'] == 'selected':
            if 'task_ids' not in attrs:
                raise serializers.ValidationError({'task_ids': 'task_ids is required with scope=selected.'})
            if len(set(attrs['task_ids'])) != len(attrs['task_ids']):
                raise serializers.ValidationError({'task_ids': 'task_ids must not repeat.'})
        elif 'task_ids' in attrs:
            raise serializers.ValidationError({'task_ids': 'task_ids is only accepted with scope=selected.'})
        return attrs


class SubmitInput(SelectionInput):
    policy_version = serializers.IntegerField(min_value=1, max_value=2**63 - 1)


class TaskPrelabelInput(StrictInput):
    reason = serializers.ChoiceField(choices=TRIGGER_NAMES)


class PrelabelView(AccessView):
    """``tasks.view`` plus ``prelabel.run`` on a visible project of the caller's organization."""

    capability = 'tasks.view'

    def authorize(self):
        super().authorize()
        if not execution_codes(Kind.PRELABEL) <= self.codes:
            raise PermissionDenied()

    def handle_exception(self, exc):
        if isinstance(exc, OperationalError):
            exc = AccessError('PERSISTENCE_UNAVAILABLE', 'Prelabel storage is unavailable.', 503)
        if drf_exception_handler(exc, self.get_exception_handler_context()) is None:
            raise exc
        return super().handle_exception(exc)

    def project(self, pk):
        return self.lookup(scoped_projects(self.org_id), pk)

    def selection(self):
        data = validated(SelectionInput, self.request.data)
        return data['scope'], data.get('task_ids'), data['overwrite']


class PrelabelPreview(PrelabelView):
    def post(self, request, pk):
        project = self.project(pk)
        scope, task_ids, overwrite = self.selection()
        policy, bound, _, _, queryset = plan(project, scope=scope, task_ids=task_ids, overwrite=overwrite)
        data = preview_counts(
            project,
            scope=scope,
            task_ids=sorted(set(task_ids or ())),
            overwrite=overwrite,
            model_endpoint_id=bound.model_id,
        )
        return Response({**data, 'policy_version': policy.version, 'model_version': bound.model_version})


class PrelabelSubmit(PrelabelView):
    def post(self, request, pk):
        return self.mutate(lambda: self.accept(pk), replay=True)

    def accept(self, pk):
        project = self.project(pk)
        data = validated(SubmitInput, self.request.data)
        job = accept_batch(
            self.member,
            project,
            key=self.request.headers['Idempotency-Key'],
            scope=data['scope'],
            task_ids=data.get('task_ids'),
            overwrite=data['overwrite'],
            policy_version=data['policy_version'],
        )
        return Response(serialize(job, self.codes), status=202)


class TaskPrelabel(PrelabelView):
    def post(self, request, pk, task_id):
        return self.mutate(lambda: self.accept(pk, task_id), replay=True)

    def accept(self, pk, task_id):
        project = self.project(pk)
        data = validated(TaskPrelabelInput, self.request.data)
        task = Task.objects.filter(pk=task_id, project_id=project.pk).first()
        if task is None:
            raise Http404
        job = accept_single(
            self.member, project, task, key=self.request.headers['Idempotency-Key'], reason=data['reason']
        )
        return Response(serialize(job, self.codes), status=202)
