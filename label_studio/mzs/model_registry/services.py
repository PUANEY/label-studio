"""B4 model registry services: check recording, staleness and the prelabel worker gate.

The prelabel worker consumes models through :func:`runnable_binding`. It returns a frozen
:class:`BoundModel` describing exactly what may be called, or raises :class:`ModelUnavailable`
with a stable W0 error code. Nothing here performs outbound I/O while a database transaction is
open: callers probe first (see :mod:`mzs.model_registry.outbound`) and commit the outcome with
:func:`apply_probe`.
"""

import hashlib
import json
from dataclasses import dataclass

from django.db.models import F, Q
from django.utils import timezone
from mzs.project_ops.models import PrelabelPolicy

from .compatibility import config_digest
from .models import CheckStatus, Health, ModelCheck, ModelEndpoint, ProjectModelBinding
from .outbound import credential_header, probe_endpoint, request  # noqa: F401 - re-exported for the worker

TRIGGER_MODES = {'import_sync': 'batch', 'manual': 'batch', 'on_open': 'interactive'}


class ModelUnavailable(Exception):
    """The bound model may not run. ``code`` is a stable W0 error code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class BoundModel:
    """Everything a prelabel worker needs, and nothing it must not see."""

    project_id: int
    organization_id: int
    binding_version: int
    model_id: int
    endpoint: str
    adapter: str
    model_key: str
    # Environment secret name only. Resolve it at call time with ``outbound.credential_header``.
    credential_ref: str
    model_version: str
    capabilities: dict
    label_map: dict
    config_digest: str
    endpoint_revision: int


def capabilities_digest(capabilities):
    return hashlib.sha256(
        json.dumps(capabilities or {}, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).hexdigest()


def health_of(endpoint):
    """Health of the last check, scoped to the connection revision it was recorded for."""
    if endpoint.health_status == Health.UNKNOWN:
        return Health.UNKNOWN
    if endpoint.health_revision != endpoint.endpoint_revision:
        return Health.STALE
    return endpoint.health_status


def available(endpoint):
    return endpoint.enabled and health_of(endpoint) == Health.HEALTHY


def mark_stale_bindings(endpoint):
    """Flag bindings whose validated revision, model version or capabilities no longer match."""
    bindings = ProjectModelBinding.objects.filter(model_endpoint=endpoint, requires_revalidation=False)
    # Every failed/unknown health observation requires an explicit revalidation even when the
    # version string is unchanged. Otherwise flag revision/version/capability drift only.
    if endpoint.health_status != Health.HEALTHY or endpoint.health_revision != endpoint.endpoint_revision:
        bindings = bindings
    else:
        bindings = bindings.filter(
            ~Q(validated_endpoint_revision=endpoint.endpoint_revision)
            | ~Q(model_version=endpoint.observed_version)
            | ~Q(capabilities_digest=capabilities_digest(endpoint.capabilities))
        )
    bindings.update(requires_revalidation=True, version=F('version') + 1, updated_at=timezone.now())


def apply_probe(endpoint, probe):
    """Persist a probe outcome and its check row. Call inside a transaction holding the endpoint."""
    now = timezone.now()
    check = ModelCheck.objects.create(
        organization_id=endpoint.organization_id,
        model_endpoint=endpoint,
        endpoint_revision=endpoint.endpoint_revision,
        status=CheckStatus.SUCCEEDED if probe.ok else CheckStatus.FAILED,
        message=probe.message[:255],
        latency_ms=probe.latency_ms,
        finished_at=now,
    )
    fields = ['health_status', 'health_revision', 'health_checked_at', 'latency_ms', 'updated_at']
    endpoint.health_status = Health.HEALTHY if probe.ok else Health.UNHEALTHY
    endpoint.health_revision = endpoint.endpoint_revision
    endpoint.health_checked_at = now
    endpoint.latency_ms = probe.latency_ms
    if probe.ok:
        endpoint.observed_version = probe.model_version or ''
        endpoint.runtime = probe.runtime
        endpoint.capabilities = probe.capabilities or {}
        endpoint.model_classes = list(probe.model_classes)
        fields += ['observed_version', 'runtime', 'capabilities', 'model_classes']
    endpoint.save(update_fields=fields)
    mark_stale_bindings(endpoint)
    return check


def probe_of(endpoint):
    """Run a connectivity check for a stored endpoint. Never raises for transport failures."""
    return probe_endpoint(
        endpoint=endpoint.endpoint,
        adapter=endpoint.adapter,
        model_key=endpoint.model_key,
        credential_ref=endpoint.credential_ref,
    )


def run_check(endpoint_id):
    """Probe an endpoint and record the outcome. Used by the periodic check command."""
    from django.db import transaction

    endpoint = ModelEndpoint.objects.filter(pk=endpoint_id).first()
    if endpoint is None:
        return None
    probe = probe_of(endpoint)
    with transaction.atomic():
        locked = ModelEndpoint.objects.select_for_update().filter(pk=endpoint_id).first()
        if locked is None or locked.endpoint_revision != endpoint.endpoint_revision:
            return None
        return apply_probe(locked, probe)


def bound_model(binding):
    endpoint = binding.model_endpoint
    return BoundModel(
        project_id=binding.project_id,
        organization_id=binding.organization_id,
        binding_version=binding.version,
        model_id=endpoint.pk,
        endpoint=endpoint.endpoint,
        adapter=endpoint.adapter,
        model_key=endpoint.model_key,
        credential_ref=endpoint.credential_ref,
        model_version=endpoint.observed_version,
        capabilities=endpoint.capabilities or {},
        label_map=binding.label_map or {},
        config_digest=binding.config_digest,
        endpoint_revision=binding.validated_endpoint_revision,
    )


def resolve_binding(project):
    """The stored binding of a project, without any runnability judgement."""
    binding = (
        ProjectModelBinding.objects.filter(project_id=project.pk).select_related('model_endpoint').first()
    )
    return None if binding is None else bound_model(binding)


def runnable_binding(project, *, mode='batch'):
    """Return the model a prelabel run may call for ``project``, or raise :class:`ModelUnavailable`."""
    policy = PrelabelPolicy.objects.filter(project_id=project.pk).first()
    if policy is None or not policy.enabled:
        raise ModelUnavailable('PRELABEL_DISABLED', 'Prelabeling is disabled for this project.')
    binding = (
        ProjectModelBinding.objects.filter(project_id=project.pk).select_related('model_endpoint').first()
    )
    if binding is None:
        raise ModelUnavailable('PRELABEL_UNAVAILABLE', 'No model is bound to this project.')
    endpoint = binding.model_endpoint
    if not available(endpoint):
        raise ModelUnavailable('MODEL_UNAVAILABLE', 'The bound model is disabled or not connected.')
    if binding.requires_revalidation:
        raise ModelUnavailable('MODEL_REVISION_CHANGED', 'The bound model must be revalidated.')
    if binding.config_digest != config_digest(project.label_config):
        raise ModelUnavailable('INCOMPATIBLE_CONFIG', 'The project label config changed after validation.')
    if mode not in (endpoint.capabilities or {}).get('modes', []):
        raise ModelUnavailable('INCOMPATIBLE_CONFIG', f'The bound model does not support the {mode} mode.')
    return bound_model(binding)
