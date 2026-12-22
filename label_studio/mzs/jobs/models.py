from uuid import uuid4

from django.conf import settings
from django.db import models
from django.utils import timezone


class Kind(models.TextChoices):
    PRELABEL = 'prelabel'
    DELIVERY = 'delivery'
    MAINTENANCE = 'maintenance'


class State(models.TextChoices):
    QUEUED = 'queued'
    RUNNING = 'running'
    PAUSING = 'pausing'
    PAUSED = 'paused'
    CANCELING = 'canceling'
    CANCELED = 'canceled'
    SUCCEEDED = 'succeeded'
    PARTIAL_FAILED = 'partial_failed'
    FAILED = 'failed'


DEMO_SOURCE = 'demo_offline'
TERMINAL = (State.CANCELED, State.SUCCEEDED, State.PARTIAL_FAILED, State.FAILED)
LEASED = (State.RUNNING, State.PAUSING, State.CANCELING)


class Job(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    number = models.CharField(max_length=40, unique=True)
    org = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE)
    # Preserve historical IDs, but require the live project for authorization.
    project_id = models.PositiveBigIntegerField(null=True)
    actor_member = models.ForeignKey('organizations.OrganizationMember', null=True, on_delete=models.SET_NULL)
    actor_origin = models.CharField(max_length=16, default='human')
    # Preserve the exact service identity even after deletion so the job fails closed.
    service_identity_id = models.PositiveBigIntegerField(null=True)
    capability = models.CharField(max_length=64)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    title = models.CharField(max_length=255)
    source = models.CharField(max_length=32)
    state = models.CharField(max_length=16, choices=State.choices, default=State.QUEUED)
    version = models.PositiveBigIntegerField(default=1)
    attempt = models.PositiveIntegerField(default=1)
    generation = models.PositiveBigIntegerField(default=1)
    deployment_epoch = models.PositiveBigIntegerField(default=1)
    lease_until = models.DateTimeField(null=True)
    heartbeat_at = models.DateTimeField(null=True)
    total = models.PositiveIntegerField(default=0)
    processed = models.PositiveIntegerField(default=0)
    succeeded = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    skipped = models.PositiveIntegerField(default=0)
    phase = models.CharField(max_length=32, blank=True)
    irreversible = models.BooleanField(default=False)
    request_hash = models.CharField(max_length=64)
    idempotency_key = models.CharField(max_length=255)
    config_snapshot = models.JSONField(default=dict)
    result_ref = models.JSONField(null=True)
    snapshot_status = models.CharField(max_length=16, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'mzs_job'
        indexes = [
            models.Index(fields=['org', 'kind', 'state', 'updated_at', 'id']),
            models.Index(fields=['project_id', 'state']),
            models.Index(fields=['state', 'lease_until']),
        ]


class ItemState(models.TextChoices):
    PENDING = 'pending'
    SUCCEEDED = 'succeeded'
    FAILED = 'failed'
    SKIPPED = 'skipped'
    CANCELED = 'canceled'


class JobItem(models.Model):
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='items')
    task_id = models.PositiveBigIntegerField()
    task_revision = models.CharField(max_length=255)
    state = models.CharField(max_length=16, choices=ItemState.choices, default=ItemState.PENDING)
    terminal_reason = models.CharField(max_length=64, blank=True)
    result_ref = models.JSONField(null=True)

    class Meta:
        db_table = 'mzs_job_item'
        constraints = [models.UniqueConstraint(fields=['job', 'task_id'], name='mzs_job_item_task_unique')]


class DispatchState(models.TextChoices):
    PENDING = 'pending'
    SENDING = 'sending'
    DISPATCHED = 'dispatched'
    CLOSED = 'closed'


class JobOutbox(models.Model):
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='outbox')
    generation = models.PositiveBigIntegerField()
    partition_key = models.CharField(max_length=64, default='main')
    dispatch_status = models.CharField(max_length=16, choices=DispatchState.choices, default=DispatchState.PENDING)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    attempts = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'mzs_job_outbox'
        constraints = [
            models.UniqueConstraint(
                fields=['job', 'generation', 'partition_key'], name='mzs_job_outbox_partition_unique'
            )
        ]
        indexes = [models.Index(fields=['dispatch_status', 'next_attempt_at'])]


class JobDismissal(models.Model):
    job = models.ForeignKey(Job, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'mzs_job_dismissal'
        constraints = [models.UniqueConstraint(fields=['user', 'job'], name='mzs_job_dismissal_user_unique')]


class IdempotencyRecord(models.Model):
    org = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE)
    actor_member = models.ForeignKey('organizations.OrganizationMember', on_delete=models.CASCADE)
    operation = models.CharField(max_length=100)
    key = models.CharField(max_length=255)
    request_hash = models.CharField(max_length=64)
    job = models.ForeignKey(Job, null=True, on_delete=models.CASCADE)
    response = models.JSONField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'mzs_idempotency_record'
        constraints = [
            models.UniqueConstraint(
                fields=['org', 'actor_member', 'operation', 'key'], name='mzs_job_idempotency_unique'
            )
        ]


class JobAudit(models.Model):
    job = models.ForeignKey(Job, on_delete=models.CASCADE)
    actor_member = models.ForeignKey('organizations.OrganizationMember', null=True, on_delete=models.SET_NULL)
    operation = models.CharField(max_length=32)
    state = models.CharField(max_length=16, choices=State.choices)
    version = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'mzs_job_audit'
