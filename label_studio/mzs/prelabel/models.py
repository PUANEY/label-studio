"""B4 prelabel output pointer (architecture §5.1 ``prelabel_output``).

One row per (project, task, model endpoint) identifies the *current* prelabel prediction of that
model. Native ``Prediction`` rows keep their format; this table only points at them and records the
versions needed for provenance. Formal annotations are never owned here: when the current
prediction was auto-accepted (architecture §6.2.4), ``annotation`` only points at the native
``Annotation`` that was created from it, which carries its own machine provenance.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone


class PrelabelOutput(models.Model):
    project = models.ForeignKey('projects.Project', on_delete=models.CASCADE, related_name='mzs_prelabel_outputs')
    task = models.ForeignKey('tasks.Task', on_delete=models.CASCADE, related_name='mzs_prelabel_outputs')
    # Plain IDs: outputs may outlive the binding row, and never block endpoint lifecycle.
    model_endpoint_id = models.PositiveBigIntegerField()
    binding_version = models.PositiveBigIntegerField()
    model_version = models.CharField(max_length=150)
    config_digest = models.CharField(max_length=64)
    input_revision = models.CharField(max_length=64)
    mapping_version = models.CharField(max_length=64)
    score = models.FloatField(null=True)
    # Deleting the prediction (DM, purge) clears the pointer, so the task becomes eligible again.
    prediction = models.OneToOneField('tasks.Prediction', on_delete=models.CASCADE, related_name='mzs_prelabel_output')
    # The annotation auto-accepted from the *current* prediction; NULL while the current prediction
    # was only stored (policy off, below the threshold, or a human got there first). Deleting that
    # annotation clears the pointer; the worker never deletes or rewrites a formal annotation.
    annotation = models.OneToOneField(
        'tasks.Annotation', null=True, on_delete=models.SET_NULL, related_name='mzs_prelabel_output'
    )
    job_item = models.ForeignKey('mzs.JobItem', null=True, on_delete=models.SET_NULL, related_name='prelabel_outputs')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'mzs_prelabel_output'
        constraints = [
            models.UniqueConstraint(
                fields=['project', 'task', 'model_endpoint_id'], name='mzs_prelabel_output_current_unique'
            )
        ]


class PrelabelAnnotationAuthor(models.Model):
    """Trusted organization-to-user binding for the author of machine annotations."""

    organization = models.OneToOneField('organizations.Organization', on_delete=models.CASCADE, related_name='+')
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')

    class Meta:
        db_table = 'mzs_prelabel_annotation_author'


class ImportSyncEvent(models.Model):
    """Durable ``import_sync`` outbox row (architecture §6.2).

    Written in the same transaction as the tasks it describes, so a committed import, reimport or
    storage sync always leaves a recoverable intent behind. The on-commit fast path may die with the
    worker process, and a batch job that is already active in the project defers the event instead
    of dropping it; ``mzs_dispatch_import_sync`` drains whatever is still pending.

    ``actor`` is the importing member when the import had one. Only events explicitly recorded
    with ``is_background`` may use a project-scoped :class:`PrelabelServiceIdentity`.
    """

    class State(models.TextChoices):
        PENDING = 'pending'
        QUEUED = 'queued'
        CLOSED = 'closed'

    project = models.ForeignKey(
        'projects.Project', on_delete=models.CASCADE, related_name='mzs_prelabel_import_events'
    )
    # SHA-256 prefix of the sorted task IDs: one row per committed shard, however often it is emitted.
    digest = models.CharField(max_length=32)
    task_ids = models.JSONField(default=list)
    actor = models.ForeignKey(
        'organizations.OrganizationMember', null=True, on_delete=models.SET_NULL, related_name='+'
    )
    is_background = models.BooleanField(default=False)
    state = models.CharField(max_length=16, choices=State.choices, default=State.PENDING)
    reason = models.CharField(max_length=64, blank=True)
    job = models.ForeignKey('mzs.Job', null=True, on_delete=models.SET_NULL, related_name='+')
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'mzs_prelabel_import_event'
        constraints = [
            models.UniqueConstraint(fields=['project', 'digest'], name='mzs_prelabel_import_event_shard_unique')
        ]
        indexes = [models.Index(fields=['state', 'next_attempt_at'], name='mzs_prelabel_event_due_idx')]


class PrelabelServiceIdentity(models.Model):
    """Project-scoped service identity that may submit ``import_sync`` jobs without a human actor.

    Background storage syncs carry no importing user. Rather than borrowing an arbitrary member, an
    operator names the member that stands in for the project. The member needs all prelabel job
    grants at submission, claim and publication.
    """

    project = models.ForeignKey(
        'projects.Project', on_delete=models.CASCADE, related_name='mzs_prelabel_service_identities'
    )
    member = models.ForeignKey(
        'organizations.OrganizationMember', on_delete=models.CASCADE, related_name='mzs_prelabel_service_identities'
    )
    enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'mzs_prelabel_service_identity'
        constraints = [
            models.UniqueConstraint(fields=['project', 'member'], name='mzs_prelabel_service_identity_unique')
        ]
