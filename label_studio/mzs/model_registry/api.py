"""B4 model registry API: models, checks, compatibility, project binding and prelabel policy.

Outbound probes always run **before** the write transaction opens, so no request holds the
organization or endpoint lock across network I/O. Authorization is enforced by ``AccessView``
before any probe happens.
"""

from uuid import UUID

from django.db import OperationalError
from django.db.models import Count, F, Q
from django.http import Http404, JsonResponse
from mzs.access.api_base import AccessError, AccessView, StrictInput, validated
from mzs.access.models import AccessReplay
from mzs.project_ops import maintenance
from mzs.project_ops.models import PrelabelPolicy, ProjectProfile
from mzs.project_ops.services import policy_data, scoped_projects
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from .compatibility import BLOCKING_ISSUES, config_digest, describe_config, evaluate
from .models import Adapter, Health, ModelCheck, ModelEndpoint, ModelStatus, ProjectModelBinding
from .outbound import check_credential_ref, check_endpoint, probe_endpoint
from .services import TRIGGER_MODES, apply_probe, available, capabilities_digest, health_of, probe_of

CONNECTION_FIELDS = ('endpoint', 'adapter', 'model_key', 'credential_ref')
EMPTY_CAPABILITIES = {'modalities': [], 'control_types': [], 'modes': []}


class RegistryView(AccessView):
    def handle_exception(self, exc):
        if isinstance(exc, OperationalError):
            exc = AccessError('PERSISTENCE_UNAVAILABLE', 'Model registry storage is unavailable.', 503)
        if drf_exception_handler(exc, self.get_exception_handler_context()) is None:
            raise exc
        return super().handle_exception(exc)

    def require(self, *codes):
        for code in codes:
            if code not in self.codes:
                raise PermissionDenied()

    def replay(self):
        """Return a stored idempotent response before any outbound probe runs."""
        key = self.request.headers.get('Idempotency-Key', '').strip()
        if not key or len(key) > 255:
            raise serializers.ValidationError({'Idempotency-Key': 'A key of at most 255 characters is required.'})
        action = f'{self.request.method} {self.request.path.rstrip("/")}'
        record = AccessReplay.objects.filter(
            organization_id=self.org_id,
            actor=self.request.user,
            action=action,
            key=key,
        ).first()
        if record is None:
            return None
        if record.body != self.request.data:
            raise AccessError('IDEMPOTENCY_CONFLICT', 'This key was already used for a different request.')
        return Response(record.response['data'], status=record.response['status'])

    def endpoint(self, pk, *, lock=False):
        endpoints = ModelEndpoint.objects.filter(organization_id=self.org_id)
        return self.lookup(endpoints.select_for_update() if lock else endpoints, pk)

    def project(self, pk):
        return self.lookup(scoped_projects(self.org_id), pk)

    def endpoint_capabilities(self, endpoint):
        capabilities = endpoint.capabilities if isinstance(endpoint.capabilities, dict) else {}
        return {
            'modalities': list(capabilities.get('modalities') or []),
            'control_types': list(capabilities.get('control_types') or []),
            'modes': list(capabilities.get('modes') or []),
        }


def model_data(endpoint, *, manage, bound_project_count=None, bound_projects=None):
    capabilities = endpoint.capabilities if isinstance(endpoint.capabilities, dict) else {}
    data = {
        'id': endpoint.pk,
        'name': endpoint.name,
        'adapter': endpoint.adapter,
        'model_key': endpoint.model_key,
        'model_version': endpoint.observed_version or None,
        'runtime': endpoint.runtime if isinstance(endpoint.runtime, dict) else None,
        'capabilities': {
            'modalities': list(capabilities.get('modalities') or []),
            'control_types': list(capabilities.get('control_types') or []),
            'modes': list(capabilities.get('modes') or []),
        },
        'health': health_of(endpoint),
        'checked_at': endpoint.health_checked_at.isoformat() if endpoint.health_checked_at else None,
        'latency_ms': endpoint.latency_ms,
        'bound_project_count': (
            endpoint.bound_project_count if bound_project_count is None else bound_project_count
        ),
        'enabled': endpoint.enabled,
        'version': endpoint.version,
    }
    if manage:
        data['endpoint'] = endpoint.endpoint
    if bound_projects is not None:
        data['bound_projects'] = bound_projects
    return data


def bound_count(endpoint):
    return ProjectModelBinding.objects.filter(model_endpoint=endpoint).count()


def bound_projects(endpoint, org_id):
    rows = (
        ProjectModelBinding.objects.filter(organization_id=org_id, model_endpoint=endpoint, project__is_draft=False)
        .select_related('project')
        .order_by('project__title', 'project_id')
        .values('project_id', 'project__title')
    )
    return [{'id': row['project_id'], 'title': row['project__title']} for row in rows]


def binding_data(binding):
    """W0 ``Binding`` plus the two additive fields F3 and the prelabel worker need."""
    return {
        'model_id': binding.model_endpoint_id,
        'config_digest': binding.config_digest,
        'endpoint_revision': binding.validated_endpoint_revision,
        'model_version': binding.model_version,
        'label_map': binding.label_map or {},
        'requires_revalidation': binding.requires_revalidation,
    }


def binding_response(binding):
    """W0 ``BindingValue``: a binding object or a JSON ``null`` when the project is unbound."""
    if binding is None:
        # A DRF Response without data renders an empty body, so emit the JSON null explicitly.
        return JsonResponse(None, safe=False)
    return Response(binding_data(binding))


def check_data(check):
    data = {
        'check_id': str(check.pk),
        'status': check.status,
        'endpoint_revision': check.endpoint_revision,
    }
    if check.message:
        data['message'] = check.message
    return data


class ModelWrite(StrictInput):
    name = serializers.CharField(min_length=1, max_length=150, required=False)
    endpoint = serializers.CharField(min_length=1, max_length=255, required=False)
    adapter = serializers.ChoiceField(choices=Adapter.values, required=False)
    model_key = serializers.CharField(min_length=1, max_length=150, required=False)
    credential_ref = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
    enabled = serializers.BooleanField(required=False)

    def validate_endpoint(self, value):
        return check_endpoint(value)

    def validate_credential_ref(self, value):
        return check_credential_ref(value)


class ModelCreate(ModelWrite):
    name = serializers.CharField(min_length=1, max_length=150)
    endpoint = serializers.CharField(min_length=1, max_length=255)
    adapter = serializers.ChoiceField(choices=Adapter.values)
    model_key = serializers.CharField(min_length=1, max_length=150)
    enabled = serializers.BooleanField()


class ModelPatch(ModelWrite):
    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError({'model': 'At least one field is required.'})
        return attrs


class ModelList(RegistryView):
    capabilities = {'GET': 'models.view', 'POST': 'models.manage'}

    @property
    def capability(self):
        return self.capabilities.get(self.request.method, 'models.view')

    def get(self, request):
        manage = 'models.manage' in self.codes
        can_view_projects = 'projects.view' in self.codes
        endpoints = ModelEndpoint.objects.filter(organization_id=self.org_id).annotate(
            bound_project_count=Count('bindings')
        )
        query = request.query_params
        search = query.get('q')
        if search is not None:
            if len(search) > 255:
                raise serializers.ValidationError({'q': 'Search text is too long.'})
            # The endpoint address is admin-only, so it must not be searchable by other roles.
            condition = Q(name__icontains=search)
            if manage:
                condition |= Q(endpoint__icontains=search)
            endpoints = endpoints.filter(condition)
        adapter = query.get('adapter')
        if adapter is not None:
            if adapter not in Adapter.values:
                raise serializers.ValidationError({'adapter': 'Invalid adapter.'})
            endpoints = endpoints.filter(adapter=adapter)
        status = query.get('status')
        if status is not None:
            if status not in ModelStatus.values:
                raise serializers.ValidationError({'status': 'Invalid model status.'})
            endpoints = endpoints.filter(self.status_filter(status))
        return self.page(
            endpoints.order_by('name', 'pk'),
            lambda endpoint: model_data(
                endpoint,
                manage=manage,
                bound_project_count=endpoint.bound_project_count,
                bound_projects=bound_projects(endpoint, self.org_id) if can_view_projects else None,
            ),
        )

    @staticmethod
    def status_filter(status):
        """A disabled endpoint reports ``disabled``; health states describe enabled endpoints."""
        fresh = Q(health_revision=F('endpoint_revision'))
        if status == ModelStatus.DISABLED:
            return Q(enabled=False)
        if status == ModelStatus.UNKNOWN:
            return Q(enabled=True, health_status=Health.UNKNOWN)
        if status == ModelStatus.STALE:
            return Q(enabled=True) & ~Q(health_status=Health.UNKNOWN) & ~fresh
        return Q(enabled=True, health_status=status) & fresh

    def post(self, request):
        data = validated(ModelCreate, request.data)
        replayed = self.replay()
        if replayed is not None:
            return replayed
        if ModelEndpoint.objects.filter(organization_id=self.org_id, name=data['name']).exists():
            raise serializers.ValidationError({'name': 'This model name is already used.'})
        probe = probe_endpoint(
            endpoint=data['endpoint'],
            adapter=data['adapter'],
            model_key=data['model_key'],
            credential_ref=data.get('credential_ref') or '',
        )
        return self.mutate(lambda: self.create(data, probe), replay=True)

    def create(self, data, probe):
        if ModelEndpoint.objects.filter(organization_id=self.org_id, name=data['name']).exists():
            raise serializers.ValidationError({'name': 'This model name is already used.'})
        endpoint = ModelEndpoint.objects.create(
            organization_id=self.org_id,
            name=data['name'],
            endpoint=data['endpoint'],
            adapter=data['adapter'],
            model_key=data['model_key'],
            credential_ref=data.get('credential_ref') or '',
            enabled=data['enabled'],
        )
        apply_probe(endpoint, probe)
        payload = model_data(endpoint, manage=True, bound_project_count=0)
        self.audit('model.create', endpoint.pk, None, payload)
        return Response(payload, status=201)


class ModelDetail(RegistryView):
    capabilities = {'GET': 'models.view', 'PATCH': 'models.manage', 'DELETE': 'models.manage'}

    @property
    def capability(self):
        return self.capabilities.get(self.request.method, 'models.view')

    def get(self, request, pk):
        endpoint = self.endpoint(pk)
        count = ProjectModelBinding.objects.filter(model_endpoint=endpoint).count()
        return Response(model_data(endpoint, manage='models.manage' in self.codes, bound_project_count=count))

    def patch(self, request, pk):
        data = validated(ModelPatch, request.data)
        current = self.endpoint(pk)
        self.version(current.version)
        if 'name' in data and (
            ModelEndpoint.objects.filter(organization_id=self.org_id, name=data['name'])
            .exclude(pk=current.pk)
            .exists()
        ):
            raise serializers.ValidationError({'name': 'This model name is already used.'})
        merged = {field: data.get(field, getattr(current, field)) for field in CONNECTION_FIELDS}
        merged['credential_ref'] = merged['credential_ref'] or ''
        probe = probe_endpoint(
            endpoint=merged['endpoint'],
            adapter=merged['adapter'],
            model_key=merged['model_key'],
            credential_ref=merged['credential_ref'],
        )
        return self.mutate(lambda: self.update(pk, data, probe))

    def update(self, pk, data, probe):
        endpoint = self.endpoint(pk, lock=True)
        self.version(endpoint.version)
        if 'name' in data and (
            ModelEndpoint.objects.filter(organization_id=self.org_id, name=data['name'])
            .exclude(pk=endpoint.pk)
            .exists()
        ):
            raise serializers.ValidationError({'name': 'This model name is already used.'})
        before = model_data(endpoint, manage=True, bound_project_count=bound_count(endpoint))
        connection_changed = False
        for field in CONNECTION_FIELDS:
            if field in data:
                value = data[field] or '' if field == 'credential_ref' else data[field]
                connection_changed = connection_changed or value != getattr(endpoint, field)
                setattr(endpoint, field, value)
        for field in ('name', 'enabled'):
            if field in data:
                setattr(endpoint, field, data[field])
        if connection_changed:
            endpoint.endpoint_revision += 1
        endpoint.version += 1
        endpoint.save()
        apply_probe(endpoint, probe)
        payload = model_data(endpoint, manage=True, bound_project_count=bound_count(endpoint))
        self.audit('model.update', endpoint.pk, before, payload)
        return Response(payload)

    def delete(self, request, pk):
        return self.mutate(lambda: self.remove(pk), replay=True)

    def remove(self, pk):
        endpoint = self.endpoint(pk, lock=True)
        self.version(endpoint.version)
        if ProjectModelBinding.objects.filter(model_endpoint=endpoint).exists():
            raise AccessError('MODEL_BOUND', 'Unbind this model from its projects before deleting it.')
        before = model_data(endpoint, manage=True, bound_project_count=0)
        pk = endpoint.pk
        endpoint.delete()
        self.audit('model.delete', pk, before, None)
        return Response(status=204)


class ModelChecks(RegistryView):
    capability = 'models.manage'

    def post(self, request, pk):
        endpoint = self.endpoint(pk)
        replayed = self.replay()
        if replayed is not None:
            return replayed
        revision = endpoint.endpoint_revision
        probe = probe_of(endpoint)
        return self.mutate(lambda: self.record(pk, revision, probe), replay=True)

    def record(self, pk, revision, probe):
        endpoint = self.endpoint(pk, lock=True)
        if endpoint.endpoint_revision != revision:
            raise AccessError('MODEL_REVISION_CHANGED', 'The endpoint changed; repeat the check.')
        check = apply_probe(endpoint, probe)
        self.audit('model.check', endpoint.pk, None, {'check_id': str(check.pk), 'status': check.status})
        return Response({'check_id': str(check.pk)}, status=202)


class ModelCheckDetail(RegistryView):
    capability = 'models.manage'

    def get(self, request, pk, check_id):
        endpoint = self.endpoint(pk)
        try:
            identifier = UUID(check_id)
        except ValueError as exc:
            raise Http404 from exc
        check = ModelCheck.objects.filter(model_endpoint=endpoint, pk=identifier).first()
        if check is None:
            raise Http404
        return Response(check_data(check))


class CompatibilityInput(StrictInput):
    project_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    label_config = serializers.CharField(min_length=1, required=False)
    label_map = serializers.DictField(child=serializers.CharField(), required=False)

    def validate(self, attrs):
        if ('project_id' in attrs) == ('label_config' in attrs):
            raise serializers.ValidationError({'project_id': 'Provide exactly one of project_id or label_config.'})
        return attrs


class ModelCompatibility(RegistryView):
    capability = 'models.view'

    def post(self, request, pk):
        endpoint = self.endpoint(pk)
        data = validated(CompatibilityInput, request.data)
        if 'project_id' in data:
            self.require('projects.view')
            label_config = self.project(data['project_id']).label_config
        else:
            label_config = data['label_config']
        described = describe_config(label_config)
        result = evaluate(
            capabilities=endpoint.capabilities,
            model_classes=endpoint.model_classes,
            described=described,
            label_map=data.get('label_map'),
        )
        issues = list(result['issues'])
        if not available(endpoint):
            issues.insert(0, {'code': 'MODEL_UNAVAILABLE', 'message': 'The model is disabled or not connected.'})
        compatible = result['compatible'] and available(endpoint)
        return Response(
            {
                'compatible': compatible,
                'capabilities': self.endpoint_capabilities(endpoint),
                'issues': issues,
                'config_revision': described['config_revision'],
                'endpoint_revision': endpoint.endpoint_revision,
                'model_version': endpoint.observed_version or None,
                'proposed_label_map': result['proposed_label_map'],
            }
        )


class BindingWrite(StrictInput):
    model_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, allow_null=True)
    label_map = serializers.DictField(child=serializers.CharField(), required=False)
    expected_endpoint_revision = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)

    def validate(self, attrs):
        if attrs['model_id'] is None:
            for field in ('label_map', 'expected_endpoint_revision'):
                if field in attrs:
                    raise serializers.ValidationError({field: 'Not allowed when unbinding.'})
        else:
            for field in ('label_map', 'expected_endpoint_revision'):
                if field not in attrs:
                    raise serializers.ValidationError({field: 'This field is required.'})
        return attrs


class ProjectModelBindingView(RegistryView):
    capabilities = {'GET': 'projects.view', 'PUT': 'projects.change'}

    @property
    def capability(self):
        return self.capabilities.get(self.request.method, 'projects.view')

    def get(self, request, pk):
        self.require('models.view')
        project = self.project(pk)
        binding = (
            ProjectModelBinding.objects.filter(project_id=project.pk).select_related('model_endpoint').first()
        )
        return binding_response(binding)

    def put(self, request, pk):
        self.require('models.view', 'models.bind')
        data = validated(BindingWrite, request.data)
        return self.mutate(lambda: self.write(pk, data))

    def write(self, pk, data):
        project = self.project(pk)
        maintenance.require_open(project.pk)
        ProjectProfile.objects.get_or_create(project=project)
        profile = ProjectProfile.objects.select_for_update().get(project=project)
        # The binding and the policy share the project resource version reported by /projects/{id}.
        self.version(profile.version)
        if data['model_id'] is None:
            return self.unbind(project, profile)
        endpoint = ModelEndpoint.objects.filter(pk=data['model_id'], organization_id=self.org_id).first()
        if endpoint is None:
            raise Http404
        if not available(endpoint):
            raise AccessError('MODEL_UNAVAILABLE', 'The model is disabled or not connected.')
        if data['expected_endpoint_revision'] != endpoint.endpoint_revision:
            raise AccessError('MODEL_REVISION_CHANGED', 'Repeat the compatibility check and resubmit.')
        try:
            described = describe_config(project.label_config)
        except serializers.ValidationError as exc:
            raise AccessError('INCOMPATIBLE_CONFIG', 'The project label config cannot be parsed.', 422) from exc
        policy = PrelabelPolicy.objects.select_for_update().filter(project_id=project.pk).first()
        required_modes = ()
        if policy is not None and policy.enabled:
            required_modes = (TRIGGER_MODES[policy.trigger],)
        result = evaluate(
            capabilities=endpoint.capabilities,
            model_classes=endpoint.model_classes,
            described=described,
            label_map=data['label_map'],
            required_modes=required_modes,
        )
        blocking = [issue for issue in result['issues'] if issue['code'] in BLOCKING_ISSUES]
        if blocking or not result['compatible']:
            message = blocking[0]['message'] if blocking else 'The model is not compatible with this project.'
            raise AccessError('INCOMPATIBLE_CONFIG', message, 422)
        existing = ProjectModelBinding.objects.filter(project_id=project.pk).first()
        before = None if existing is None else binding_data(existing)
        binding, _ = ProjectModelBinding.objects.update_or_create(
            project=project,
            defaults={
                'organization_id': self.org_id,
                'model_endpoint': endpoint,
                'label_map': data['label_map'],
                'config_digest': described['config_revision'],
                'validated_endpoint_revision': endpoint.endpoint_revision,
                'model_version': endpoint.observed_version,
                'capabilities_digest': capabilities_digest(endpoint.capabilities),
                'requires_revalidation': False,
                'version': (existing.version + 1) if existing else 1,
            },
        )
        profile.version += 1
        profile.save(update_fields=['version'])
        payload = binding_data(binding)
        self.audit('model.binding.set', project.pk, before, payload)
        return binding_response(binding)

    def unbind(self, project, profile):
        binding = ProjectModelBinding.objects.filter(project_id=project.pk).first()
        before = None if binding is None else binding_data(binding)
        if binding is not None:
            binding.delete()
        # Fail closed: a project without a model must not keep an enabled prelabel policy.
        policy = PrelabelPolicy.objects.select_for_update().filter(project_id=project.pk).first()
        if policy is not None and policy.enabled:
            policy.enabled = False
            policy.version += 1
            policy.save(update_fields=['enabled', 'version'])
        profile.version += 1
        profile.save(update_fields=['version'])
        self.audit('model.binding.clear', project.pk, before, None)
        return binding_response(None)


class PolicyWrite(StrictInput):
    enabled = serializers.BooleanField()
    trigger = serializers.ChoiceField(choices=('import_sync', 'manual', 'on_open'))
    display_threshold = serializers.FloatField(min_value=0, max_value=1)
    auto_accept = serializers.BooleanField()
    accept_threshold = serializers.FloatField(min_value=0, max_value=1)

    def validate(self, attrs):
        if attrs['accept_threshold'] < attrs['display_threshold']:
            raise serializers.ValidationError(
                {'accept_threshold': 'Must be greater than or equal to the display threshold.'}
            )
        return attrs


class ProjectPrelabelPolicyView(RegistryView):
    capabilities = {'GET': 'projects.view', 'PUT': 'projects.change'}

    @property
    def capability(self):
        return self.capabilities.get(self.request.method, 'projects.view')

    def policy(self, project, *, lock=False):
        PrelabelPolicy.objects.get_or_create(project=project)
        policies = PrelabelPolicy.objects.filter(project_id=project.pk)
        return (policies.select_for_update() if lock else policies).get()

    def get(self, request, pk):
        return Response(policy_data(self.policy(self.project(pk))))

    def put(self, request, pk):
        self.require('prelabel.manage')
        data = validated(PolicyWrite, request.data)
        if data['auto_accept']:
            self.require('prelabel.auto_accept')
        return self.mutate(lambda: self.write(pk, data))

    def write(self, pk, data):
        project = self.project(pk)
        maintenance.require_open(project.pk)
        policy = self.policy(project, lock=True)
        self.version(policy.version)
        if data['enabled']:
            self.validate_runnable(project, data['trigger'])
        before = policy_data(policy)
        for field in ('enabled', 'trigger', 'display_threshold', 'auto_accept', 'accept_threshold'):
            setattr(policy, field, data[field])
        policy.version += 1
        policy.save()
        payload = policy_data(policy)
        self.audit('prelabel.policy.update', project.pk, before, payload)
        return Response(payload)

    def validate_runnable(self, project, trigger):
        binding = (
            ProjectModelBinding.objects.filter(project_id=project.pk).select_related('model_endpoint').first()
        )
        if binding is None:
            raise AccessError('PRELABEL_UNAVAILABLE', 'Bind a compatible model before enabling prelabeling.')
        endpoint = binding.model_endpoint
        if not available(endpoint):
            raise AccessError('MODEL_UNAVAILABLE', 'The bound model is disabled or not connected.')
        if binding.requires_revalidation:
            raise AccessError('MODEL_REVISION_CHANGED', 'Revalidate the model binding before enabling.')
        if binding.config_digest != config_digest(project.label_config):
            raise AccessError('INCOMPATIBLE_CONFIG', 'The project label config changed after validation.', 422)
        mode = TRIGGER_MODES[trigger]
        if mode not in (endpoint.capabilities or {}).get('modes', []):
            raise AccessError('INCOMPATIBLE_CONFIG', f'The bound model does not support the {mode} mode.', 422)
