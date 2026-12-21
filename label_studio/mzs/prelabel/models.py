"""B4 prelabel output pointer (architecture §5.1 ``prelabel_output``).

One row per (project, task, model endpoint) identifies the *current* prelabel prediction of that
model. Native ``Prediction`` rows keep their format; this table only points at them and records the
versions needed for provenance. It never owns annotations: automatic acceptance is not implemented.
"""

from django.db import models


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
