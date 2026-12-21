"""B2 project operations API: list, atomic create, detail, workbench start and controlled purge."""

import re

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import OperationalError, transaction
from django.http import Http404
from django.utils import timezone
from mzs.access.api_base import AccessError, AccessPage, AccessView, StrictInput, validated
from mzs.jobs.api import serialize
from mzs.jobs.service import submit
from mzs.model_registry.compatibility import BLOCKING_ISSUES, describe_config, evaluate
from mzs.model_registry.models import ModelEndpoint, ProjectModelBinding
from mzs.model_registry.services import TRIGGER_MODES, available, capabilities_digest
from organizations.models import Organization
from projects.models import Project
from projects.serializers import ProjectSerializer
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler
from tasks.models import Task

from . import maintenance
from .admission import purge_admission
from .models import PrelabelPolicy, ProjectProfile
from .services import STATUSES, annotated_projects, policy_data, project_data, scoped_projects, status_filter

PROJECT_PAGE_SIZE = 30


class ProjectPagination(AccessPage):
    page_size = PROJECT_PAGE_SIZE


class PolicyInput(StrictInput):
    enabled = serializers.BooleanField()
    trigger = serializers.ChoiceField(choices=('import_sync', 'manual', 'on_open'), required=False, default='manual')
    display_threshold = serializers.FloatField(required=False, default=0.35, min_value=0, max_value=1)
    auto_accept = serializers.BooleanField(required=False, default=False)
    accept_threshold = serializers.FloatField(required=False, min_value=0, max_value=1)
    model_id = serializers.IntegerField(required=False, min_value=1)
    label_map = serializers.DictField(child=serializers.CharField(), required=False)
    expected_endpoint_revision = serializers.IntegerField(required=False, min_value=1)

    def validate(self, attrs):
        if attrs['enabled']:
            # M1 parity: nothing is ever enabled without a model, and no fake binding is written.
            if 'model_id' not in attrs:
                raise AccessError('PRELABEL_UNAVAILABLE', 'Prelabeling is unavailable until a model is bound.')
            if 'expected_endpoint_revision' not in attrs:
                raise serializers.ValidationError({'expected_endpoint_revision': 'This field is required.'})
        else:
            for field in ('model_id', 'label_map', 'expected_endpoint_revision'):
                if field in attrs:
                    raise serializers.ValidationError(
                        {field: 'A model may only be bound when prelabeling is enabled.'}
                    )
        accept = attrs.get('accept_threshold', 1.0)
        if accept < attrs['display_threshold']:
            raise serializers.ValidationError(
                {'accept_threshold': 'Must be greater than or equal to the display threshold.'}
            )
        attrs['accept_threshold'] = accept
        return attrs


class CreateProjectInput(StrictInput):
    title = serializers.CharField(min_length=1)
    description = serializers.CharField(required=False, allow_blank=True)
    color = serializers.CharField(required=False, allow_null=True)
    label_config = serializers.CharField(min_length=1)
    prelabel = PolicyInput(required=False)


class StartInput(StrictInput):
    view_id = serializers.IntegerField(required=False, min_value=1)
    task_id = serializers.IntegerField(required=False, min_value=1)


class PurgeKindInput(StrictInput):
    kind = serializers.ChoiceField(choices=maintenance.KINDS)


class PurgeSubmitInput(StrictInput):
    confirm_token = serializers.CharField(min_length=1)
    project_name = serializers.CharField(min_length=1)


class ProjectView(AccessView):
    def handle_exception(self, exc):
        if isinstance(exc, OperationalError):
            exc = AccessError('PERSISTENCE_UNAVAILABLE', 'Project storage is unavailable.', 503)
        # The host exception handler turns every error into a 500 body. An unexpected failure must still
        # roll the request transaction back and reach the platform error pipeline.
        if drf_exception_handler(exc, self.get_exception_handler_context()) is None:
            raise exc
        return super().handle_exception(exc)

    def project(self, pk):
        """Visible committed project of the caller's organization, or 404."""
        return self.lookup(scoped_projects(self.org_id), pk)

    def require(self, *codes):
        for code in codes:
            if code not in self.codes:
                raise PermissionDenied()

    def binding_payload(self, project_id):
        """Stored binding of a project as W0 ``BindingValue``; hidden from callers without models.view."""
        if 'models.view' not in self.codes:
            return None
        from mzs.model_registry.api import binding_data

        binding = ProjectModelBinding.objects.filter(project_id=project_id).first()
        return None if binding is None else binding_data(binding)

    def paginate(self, queryset, serialize_row):
        query = self.request.query_params
        for name, maximum in (('page', None), ('page_size', 100)):
            if name in query and (
                not re.fullmatch(r'[0-9]{1,10}', query[name])
                or int(query[name]) < 1
                or (maximum and int(query[name]) > maximum)
            ):
                raise serializers.ValidationError({name: 'Invalid pagination value.'})
        pager = ProjectPagination()
        page = pager.paginate_queryset(queryset, self.request, view=self)
        return pager.get_paginated_response([serialize_row(item) for item in page])


class ProjectList(ProjectView):
    capabilities = {'GET': 'projects.view', 'POST': 'projects.create'}

    @property
    def capability(self):
        return self.capabilities.get(self.request.method, 'projects.view')

    def get(self, request):
        query = request.query_params
        projects = annotated_projects(self.org_id).select_related('created_by')
        search = query.get('q')
        if search is not None:
            if len(search) > 255:
                raise serializers.ValidationError({'q': 'Search text is too long.'})
            projects = projects.filter(title__icontains=search)
        status = query.get('status')
        if status is not None:
            if status not in STATUSES:
                raise serializers.ValidationError({'status': 'Invalid project status.'})
            projects = projects.filter(status_filter(status))
        return self.paginate(projects.order_by('-created_at', '-pk'), project_data)

    def post(self, request):
        return self.mutate(self.create, replay=True)

    def create(self):
        data = validated(CreateProjectInput, self.request.data)
        policy_in = data.get('prelabel') or {}
        enabled = bool(policy_in.get('enabled'))
        if enabled:
            # Model and policy permissions are required before anything is written.
            self.require('models.view', 'models.bind', 'prelabel.manage')
            if policy_in.get('auto_accept'):
                self.require('prelabel.auto_accept')
        try:
            Project.validate_label_config(data['label_config'])
        except DjangoValidationError as exc:
            raise serializers.ValidationError({'label_config': exc.messages})
        native = ProjectSerializer(
            data={
                name: data[name]
                for name in ('title', 'description', 'color', 'label_config')
                if name in data
            },
            context={'request': self.request, 'created_by': self.request.user},
        )
        native.is_valid(raise_exception=True)
        # Project, profile, binding, policy and audit share one transaction: mutate() owns the
        # rollback, so a rejected binding leaves no project, no profile and no policy behind.
        project = native.save(organization_id=self.org_id)
        profile = ProjectProfile.objects.create(project=project)
        if enabled:
            self.bind_model(project, policy_in)
        policy = PrelabelPolicy.objects.create(
            project=project,
            enabled=enabled,
            trigger=policy_in.get('trigger', 'manual'),
            display_threshold=policy_in.get('display_threshold', 0.35),
            auto_accept=policy_in.get('auto_accept', False),
            accept_threshold=policy_in.get('accept_threshold', 1.0),
        )
        project.mzs_total = project.mzs_finished = 0
        project.mzs_version = profile.version
        project.mzs_started = project.mzs_annotated = False
        payload = {
            'project': project_data(project),
            'model_binding': self.binding_payload(project.pk),
            'prelabel_policy': policy_data(policy),
        }
        self.audit('project.create', project.pk, None, payload)
        return Response(payload, status=201)

    def bind_model(self, project, policy_in):
        """Validate and freeze the binding of a freshly created project, or reject the whole create.

        Same gate as ``PUT /projects/{id}/model-binding``: same-tenant model, availability, the
        submitted endpoint revision, the submitted XML and the trigger mode the policy will run in.
        """
        endpoint = ModelEndpoint.objects.filter(pk=policy_in['model_id'], organization_id=self.org_id).first()
        if endpoint is None:
            raise Http404
        if not available(endpoint):
            raise AccessError('MODEL_UNAVAILABLE', 'The model is disabled or not connected.')
        if policy_in['expected_endpoint_revision'] != endpoint.endpoint_revision:
            raise AccessError('MODEL_REVISION_CHANGED', 'Repeat the compatibility check and resubmit.')
        try:
            described = describe_config(project.label_config)
        except serializers.ValidationError as exc:
            raise AccessError('INCOMPATIBLE_CONFIG', 'The project label config cannot be parsed.', 422) from exc
        result = evaluate(
            capabilities=endpoint.capabilities,
            model_classes=endpoint.model_classes,
            described=described,
            label_map=policy_in.get('label_map') or {},
            required_modes=(TRIGGER_MODES[policy_in.get('trigger', 'manual')],),
        )
        blocking = [issue for issue in result['issues'] if issue['code'] in BLOCKING_ISSUES]
        if blocking or not result['compatible']:
            message = blocking[0]['message'] if blocking else 'The model is not compatible with this project.'
            raise AccessError('INCOMPATIBLE_CONFIG', message, 422)
        return ProjectModelBinding.objects.create(
            project=project,
            organization_id=self.org_id,
            model_endpoint=endpoint,
            label_map=policy_in.get('label_map') or {},
            config_digest=described['config_revision'],
            validated_endpoint_revision=endpoint.endpoint_revision,
            model_version=endpoint.observed_version,
            capabilities_digest=capabilities_digest(endpoint.capabilities),
            requires_revalidation=False,
        )


class ProjectDetail(ProjectView):
    capability = 'projects.view'

    def get(self, request, pk):
        project = self.lookup(annotated_projects(self.org_id).select_related('created_by'), pk)
        policy = PrelabelPolicy.objects.filter(project_id=project.pk).first()
        if policy is None:
            policy = PrelabelPolicy(project=project)
        return Response(
            {
                'project': project_data(project),
                'model_binding': self.binding_payload(project.pk),
                'prelabel_policy': policy_data(policy),
            }
        )


class WorkbenchStart(ProjectView):
    capability = 'tasks.view'

    def post(self, request, pk):
        project = self.project(pk)
        maintenance.require_open(project.pk)
        data = validated(StartInput, request.data)
        if 'task_id' in data and not Task.objects.filter(pk=data['task_id'], project_id=project.pk).exists():
            raise Http404
        if 'task_id' in data:
            from mzs.prelabel.hooks import task_opened

            # B4 on_open: entering the workbench on a task queues its prediction on the interactive
            # pool; the editor never waits for inference and callers without prelabel.run get a pure start.
            task_opened(request, project, Task.objects.get(pk=data['task_id'], project_id=project.pk))
        if 'view_id' in data:
            from data_manager.models import View

            if not View.objects.filter(pk=data['view_id'], project_id=project.pk).exists():
                raise Http404
        with transaction.atomic():
            # Lock order: organization, then the project latch.
            if not Organization.objects.select_for_update().filter(pk=self.org_id).exists():
                raise PermissionDenied()
            ProjectProfile.objects.get_or_create(project=project)
            profile = ProjectProfile.objects.select_for_update().get(project=project)
            if profile.started_at is None:
                profile.started_at = profile.last_activity_at = timezone.now()
                profile.version += 1
                profile.save(update_fields=['started_at', 'last_activity_at', 'version'])
        return Response({'project_id': project.pk, 'started_at': profile.started_at.isoformat()})


class PurgePreview(ProjectView):
    capability = 'projects.purge'

    def post(self, request, pk):
        # Same locks as the acceptance (organization, then the project latch) so the frozen scope and
        # version are a consistent pair; mutate() owns the transaction.
        return self.mutate(lambda: self.preview(pk))

    def preview(self, pk):
        project = self.project(pk)
        kind = validated(PurgeKindInput, self.request.data)['kind']
        profile = maintenance.locked_latch(self.org_id, project)
        scope = maintenance.purge_scope(project.pk, kind)
        token, confirmation = maintenance.issue_confirmation(
            organization_id=self.org_id,
            actor=self.request.user,
            project=project,
            kind=kind,
            project_version=profile.version,
            counts=scope['counts'],
            scope_digest=scope['digest'],
        )
        return Response(
            {'counts': scope['counts'], 'confirm_token': token, 'expires_at': confirmation.expires_at.isoformat()}
        )


class PurgeSubmit(ProjectView):
    capability = 'projects.purge'

    def post(self, request, pk):
        return self.mutate(lambda: self.accept(pk), replay=True)

    def accept(self, pk):
        project = self.project(pk)
        data = validated(PurgeSubmitInput, self.request.data)
        if not maintenance.purge_enabled():
            raise PermissionDenied()
        # Lock order: organization (mutate), project latch, project. Token, version and scope are validated under them.
        project = self.project(pk)
        ProjectProfile.objects.get_or_create(project=project)
        profile = ProjectProfile.objects.select_for_update().get(project=project)
        project = Project.objects.select_for_update().filter(pk=project.pk, organization_id=self.org_id).first()
        if project is None:
            raise Http404
        self.version(profile.version)
        if data['project_name'] != project.title:
            raise AccessError('PURGE_CONFIRMATION_INVALID', 'The project name does not match.')
        confirmation = maintenance.consume_confirmation(
            token=data['confirm_token'],
            organization_id=self.org_id,
            actor_id=self.request.user.pk,
            project_id=project.pk,
        )
        # The same shared admission the retry action uses: the latch must be idle and no other job
        # may be active in this project.
        purge_admission(project.pk, profile=profile)
        # The confirmation is only valid for the project version and the exact scope it previewed. A
        # client may send a fresh If-Match with an old token, and imports or writes that do not bump the
        # version still change the scope: both cases need a new preview and never queue a purge here.
        if confirmation.project_version != profile.version:
            raise AccessError('PURGE_CONFIRMATION_INVALID', 'The project changed since the preview. Preview it again.')
        scope = maintenance.purge_scope(project.pk, confirmation.kind)
        if not confirmation.scope_digest or confirmation.scope_digest != scope['digest']:
            raise AccessError('PURGE_CONFIRMATION_INVALID', 'The purge scope changed since the preview. Preview it again.')
        kind = confirmation.kind
        items = scope['items']
        job = submit(
            member=self.member,
            project=project,
            kind='maintenance',
            title=f'Purge {kind} in {project.title}'[:255],
            key=f'purge-{confirmation.pk}',
            items=items,
            config={
                'kind': kind,
                'task_ids': sorted(items),
                'counts': confirmation.counts,
                'children': scope['children'],
                'scope_digest': scope['digest'],
                'project_version': profile.version,
                'confirmation_id': confirmation.pk,
            },
            source='manual',
        )
        confirmation.consumed_at = timezone.now()
        confirmation.save(update_fields=['consumed_at'])
        profile.maintenance_state = 'queued'
        profile.maintenance_job = job
        profile.version += 1
        profile.save(update_fields=['maintenance_state', 'maintenance_job', 'version'])
        payload = serialize(job, self.codes)
        self.audit('project.purge.accept', project.pk, confirmation.counts, {'job_id': str(job.pk), 'kind': kind})
        return Response(payload, status=202)
