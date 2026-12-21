"""B4 model registry models: registered model endpoints, project bindings and check records.

Conventions consumed by the prelabel worker (see ``README.md`` in this package):

* :class:`ModelEndpoint` — one operator-registered inference target per organization. Only the
  *name* of an environment secret is stored (``credential_ref``); the secret itself never reaches
  the database, an API response or a log line.
* :class:`ProjectModelBinding` — at most one bound model per project (``project`` is the primary
  key). It freezes the label config digest and the endpoint revision that were validated.
* :class:`ModelCheck` — one connectivity probe against a specific ``endpoint_revision``. Health
  only counts for the revision it was recorded for; a later connection edit shows as ``stale``.
"""

from uuid import uuid4

from django.db import models


class Adapter(models.TextChoices):
    NATIVE = 'native_v1'
    LS_ML = 'ls_ml'


class Health(models.TextChoices):
    UNKNOWN = 'unknown'
    HEALTHY = 'healthy'
    UNHEALTHY = 'unhealthy'
    STALE = 'stale'


class ModelStatus(models.TextChoices):
    """List filter vocabulary: the health states plus the operator-disabled state."""

    UNKNOWN = 'unknown'
    HEALTHY = 'healthy'
    UNHEALTHY = 'unhealthy'
    STALE = 'stale'
    DISABLED = 'disabled'


class CheckStatus(models.TextChoices):
    QUEUED = 'queued'
    RUNNING = 'running'
    SUCCEEDED = 'succeeded'
    FAILED = 'failed'


class ModelEndpoint(models.Model):
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='+')
    name = models.CharField(max_length=150)
    # Admin-only in responses. The origin must be one of the operator-allowed origins.
    endpoint = models.CharField(max_length=255)
    adapter = models.CharField(max_length=16, choices=Adapter.choices)
    model_key = models.CharField(max_length=150)
    # Name of an operator-allowed environment secret. Write-only: never serialized back.
    credential_ref = models.CharField(max_length=64, blank=True, default='')
    enabled = models.BooleanField(default=True)
    # Bumped whenever the connection configuration changes; health and bindings are revision scoped.
    endpoint_revision = models.PositiveBigIntegerField(default=1)
    version = models.PositiveBigIntegerField(default=1)
    observed_version = models.CharField(max_length=150, blank=True, default='')
    runtime = models.JSONField(null=True)
    capabilities = models.JSONField(default=dict)
    model_classes = models.JSONField(default=list)
    health_status = models.CharField(max_length=16, choices=Health.choices, default=Health.UNKNOWN)
    health_revision = models.PositiveBigIntegerField(default=0)
    health_checked_at = models.DateTimeField(null=True)
    latency_ms = models.PositiveIntegerField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'mzs_model_endpoint'
        constraints = [
            models.UniqueConstraint(fields=['organization', 'name'], name='mzs_model_endpoint_name_unique')
        ]
        indexes = [models.Index(fields=['organization', 'health_status', 'id'], name='mzs_model_e_org_health_idx')]


class ProjectModelBinding(models.Model):
    project = models.OneToOneField(
        'projects.Project', on_delete=models.CASCADE, primary_key=True, related_name='mzs_model_binding'
    )
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='+')
    # Protected: a bound model cannot be deleted, it can only be unbound first.
    model_endpoint = models.ForeignKey(ModelEndpoint, on_delete=models.PROTECT, related_name='bindings')
    label_map = models.JSONField(default=dict)
    config_digest = models.CharField(max_length=64)
    validated_endpoint_revision = models.PositiveBigIntegerField()
    model_version = models.CharField(max_length=150, blank=True, default='')
    capabilities_digest = models.CharField(max_length=64, blank=True, default='')
    # Set when the endpoint revision, model version or capabilities drift from what was validated.
    requires_revalidation = models.BooleanField(default=False)
    version = models.PositiveBigIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'mzs_project_model_binding'
        indexes = [
            models.Index(fields=['organization', 'model_endpoint'], name='mzs_binding_org_model_idx'),
        ]


class ModelCheck(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='+')
    model_endpoint = models.ForeignKey(ModelEndpoint, on_delete=models.CASCADE, related_name='checks')
    endpoint_revision = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=CheckStatus.choices, default=CheckStatus.QUEUED)
    # Sanitized diagnostic only: never a URL, a response body or a credential.
    message = models.CharField(max_length=255, blank=True, default='')
    latency_ms = models.PositiveIntegerField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        db_table = 'mzs_model_check'
        indexes = [models.Index(fields=['model_endpoint', 'created_at'], name='mzs_model_c_endpoint_idx')]
