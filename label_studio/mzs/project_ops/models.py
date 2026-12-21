"""B2 project operations models: maintenance latch, prelabel policy and purge confirmation."""

from django.conf import settings
from django.db import models


class ProjectProfile(models.Model):
    """Per-project MZS state. ``maintenance_state`` is the shared project maintenance latch."""

    project = models.OneToOneField(
        'projects.Project', on_delete=models.CASCADE, primary_key=True, related_name='mzs_profile'
    )
    started_at = models.DateTimeField(null=True)
    last_activity_at = models.DateTimeField(null=True)
    version = models.PositiveBigIntegerField(default=1)
    # '' when idle; 'queued' once a purge is accepted; 'purging' once the worker entered its irreversible phase.
    maintenance_state = models.CharField(max_length=16, blank=True, default='')
    maintenance_job = models.ForeignKey('mzs.Job', null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        db_table = 'mzs_project_profile'


class PrelabelPolicy(models.Model):
    """Project prelabel policy. M1 only persists the disabled state; no model binding exists yet."""

    project = models.OneToOneField(
        'projects.Project', on_delete=models.CASCADE, primary_key=True, related_name='mzs_prelabel_policy'
    )
    enabled = models.BooleanField(default=False)
    trigger = models.CharField(max_length=16, default='manual')
    display_threshold = models.FloatField(default=0.35)
    auto_accept = models.BooleanField(default=False)
    accept_threshold = models.FloatField(default=1.0)
    version = models.PositiveBigIntegerField(default=1)

    class Meta:
        db_table = 'mzs_prelabel_policy'


class PurgeConfirmation(models.Model):
    """Short-lived, single-use confirmation bound to organization, actor, project, kind and resource version."""

    token_hash = models.CharField(max_length=64, unique=True)
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    project = models.ForeignKey('projects.Project', on_delete=models.CASCADE)
    kind = models.CharField(max_length=16)
    project_version = models.PositiveBigIntegerField()
    counts = models.JSONField(default=dict)
    # SHA-256 of the frozen task/child scope at preview time; '' for rows written before it existed.
    scope_digest = models.CharField(max_length=64, blank=True, default='')
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'mzs_purge_confirmation'
        indexes = [models.Index(fields=['project', 'kind', 'expires_at'], name='mzs_purge_c_project_42af50_idx')]
