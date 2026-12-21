"""B3 prelabel worker (``MZS_JOB_HANDLERS['prelabel'] = 'mzs.prelabel.handler.run'``).

Lock protocol (architecture §5.4/§6.2): inference runs **outside** any transaction or row lock.
Each item is then published in its own transaction that takes ``Organization → project latch →
Task row → Job fence`` in that order, re-checks maintenance, eligibility and the input revision
under those locks, writes the prediction and calls :func:`mzs.jobs.worker.publish`. A lost fence
rolls the item back and stops the run. Formal annotations are never written here.
"""

import logging
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from mzs.jobs.models import ItemState, Job
from mzs.jobs.worker import finish, publish
from mzs.model_registry.services import ModelUnavailable, runnable_binding
from mzs.project_ops.maintenance import ACTIVE, gate_active
from mzs.project_ops.models import PrelabelPolicy, ProjectProfile
from organizations.models import Organization
from projects.models import Project
from rest_framework.exceptions import APIException
from tasks.models import Annotation, Prediction, Task

from .client import UpstreamError, mapping_version, predict
from .media import InputError, input_revision, item_inputs
from .models import PrelabelOutput
from .selection import skip_reason
from .service import controls_for
from .validation import FAILED, OK, SKIPPED, Outcome, validate

logger = logging.getLogger(__name__)
DEFAULT_BATCH_SIZE = 16  # architecture §6.1: inference batch bound


class _LostFence(Exception):
    """The job, its lease or the project latch moved on. Roll the current item back and stop."""


class _Stop(Exception):
    """End the run with a stable job ``error_code``."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def auto_accept_supported():
    """Formal annotations are never written by this worker.

    Automatic acceptance stays off until the interleaved PostgreSQL tests of architecture §5.4
    (``next``/draft/submit ↔ auto-accept) exist and a documented, reviewed write path is added.
    """
    return False


def batch_size():
    return max(1, min(DEFAULT_BATCH_SIZE, int(getattr(settings, 'MZS_PRELABEL_BATCH_SIZE', DEFAULT_BATCH_SIZE))))


@dataclass(frozen=True)
class Run:
    org_id: int
    number: str
    total: int
    config: dict
    project: Project
    policy: PrelabelPolicy
    bound: object
    schema: object
    controls: tuple

    @property
    def scope(self):
        return self.config.get('scope', 'all')

    @property
    def overwrite(self):
        return bool(self.config.get('overwrite', False))


@dataclass(frozen=True)
class Pending:
    item: object
    task: Task
    inputs: dict
    revision: str


def _validate(project, config):
    """Re-validate policy version, binding, label config and mode against the frozen snapshot."""
    policy = PrelabelPolicy.objects.filter(project_id=project.pk).first()
    if policy is None or not policy.enabled:
        raise _Stop('PRELABEL_DISABLED')
    if policy.version != config.get('policy_version'):
        raise _Stop('POLICY_VERSION_CHANGED')
    try:
        bound = runnable_binding(project, mode=config.get('mode', 'batch'))
        schema, controls = controls_for(bound, project)
    except ModelUnavailable as exc:
        raise _Stop(exc.code) from exc
    except APIException as exc:  # AccessError from controls_for carries a W0 code
        code = exc.detail if isinstance(exc.detail, str) else exc.detail.get('code')
        raise _Stop(code or 'INCOMPATIBLE_CONFIG') from exc
    frozen = config.get('binding') or {}
    current = {
        'model_id': bound.model_id,
        'binding_version': bound.binding_version,
        'model_key': bound.model_key,
        'model_version': bound.model_version,
        'config_digest': bound.config_digest,
        'endpoint_revision': bound.endpoint_revision,
        'label_map': dict(bound.label_map or {}),
    }
    if current != frozen:
        raise _Stop('MODEL_REVISION_CHANGED')
    return policy, bound, schema, controls


def _store(run, task, item, outcome, revision):
    """Write the prediction and move the model's current pointer; annotations are never touched."""
    bound = run.bound
    previous = (
        PrelabelOutput.objects.filter(task_id=task.pk, model_endpoint_id=bound.model_id)
        .select_related('prediction')
        .first()
    )
    prediction = Prediction.objects.create(
        project=run.project,
        task=task,
        result=list(outcome.result),
        score=outcome.score,
        model_version=bound.model_version,
    )
    fields = {
        'binding_version': bound.binding_version,
        'model_version': bound.model_version,
        'config_digest': bound.config_digest,
        'input_revision': revision,
        'mapping_version': mapping_version(bound.label_map),
        'score': outcome.score,
        'job_item': item,
    }
    if previous is None:
        PrelabelOutput.objects.create(
            project=run.project, task_id=task.pk, model_endpoint_id=bound.model_id, prediction=prediction, **fields
        )
    else:
        # A prediction an annotation was created from is history: keep it, only the pointer moves.
        if not Annotation.objects.filter(parent_prediction_id=previous.prediction_id).exists():
            previous.prediction.delete()
        previous.prediction = prediction
        for name, value in fields.items():
            setattr(previous, name, value)
        previous.save()


def _publish(lease, run, task_id, outcome, *, pending=None):
    """Fenced publication of one item; ``pending`` is set only for an inferred result to store."""
    if outcome.state != OK or pending is None:
        if not publish(lease, item_id=task_id, outcome=outcome.item_state, reason=outcome.reason):
            raise _LostFence
        return
    with transaction.atomic():
        if not Organization.objects.select_for_update().filter(pk=run.org_id).exists():
            raise _LostFence
        ProjectProfile.objects.get_or_create(project_id=run.project.pk)
        profile = ProjectProfile.objects.select_for_update().get(project_id=run.project.pk)
        if profile.maintenance_state in ACTIVE:
            raise _Stop('MAINTENANCE_LOCKED')
        task = Task.objects.select_for_update().filter(pk=task_id, project_id=run.project.pk).first()
        reason = (
            'NO_LONGER_ELIGIBLE'
            if task is None
            else skip_reason(
                task,
                scope=run.scope,
                overwrite=run.overwrite,
                model_endpoint_id=run.bound.model_id,
            )
        )
        if reason is None and input_revision(task) != pending.revision:
            reason = 'INPUT_CHANGED'
        if reason is not None:
            if not publish(lease, item_id=task_id, outcome=ItemState.SKIPPED, reason=reason):
                raise _LostFence
            return
        _store(run, task, pending.item, outcome, pending.revision)
        if not publish(lease, item_id=task_id, outcome=ItemState.SUCCEEDED):
            raise _LostFence


def _prepare(lease, run, items):
    """Lock-free pre-checks: drop tasks that are no longer eligible or whose input cannot be read."""
    tasks = {task.pk: task for task in Task.objects.filter(pk__in=[item.task_id for item in items])}
    ready = []
    for item in items:
        task = tasks.get(item.task_id)
        reason = (
            'NO_LONGER_ELIGIBLE'
            if task is None
            else skip_reason(task, scope=run.scope, overwrite=run.overwrite, model_endpoint_id=run.bound.model_id)
        )
        if reason is not None:
            _publish(lease, run, item.task_id, Outcome(SKIPPED, reason))
            continue
        try:
            inputs = item_inputs(task, run.controls, project=run.project)
        except InputError as exc:
            _publish(lease, run, item.task_id, Outcome(FAILED, exc.code))
            continue
        ready.append(Pending(item, task, inputs, input_revision(task)))
    return ready


def _infer(lease, run, batch):
    """One model call for the batch (no locks held), validated into per-task outcomes."""
    request_id = f'{run.number}-{lease.generation}-{batch[0].item.task_id}'
    payload = predict(
        run.bound,
        request_id=request_id,
        mode=run.config.get('mode', 'batch'),
        schema=run.schema,
        controls=run.controls,
        items=[
            {'task_id': pending.item.task_id, 'inputs': pending.inputs, 'input_revision': pending.revision}
            for pending in batch
        ],
        min_score=run.policy.display_threshold,
    )
    outcomes = validate(
        payload,
        request_id=request_id,
        task_ids=[pending.item.task_id for pending in batch],
        label_config=run.project.label_config,
        controls=run.controls,
        model_version=run.bound.model_version,
        min_score=run.policy.display_threshold,
    )
    return [(pending, outcomes[pending.item.task_id]) for pending in batch]


def run(lease):
    """B3 handler. A redelivery or retry resumes at the first item that is still pending."""
    row = (
        Job.objects.filter(pk=lease.job_id)
        .values('org_id', 'project_id', 'config_snapshot', 'number', 'total')
        .first()
    )
    project = Project.objects.filter(pk=row['project_id']).first() if row else None
    if row is None or project is None:
        finish(lease, error_code='INVALID_PRELABEL_SNAPSHOT')
        return
    while True:
        if not lease.checkpoint():
            return
        try:
            if gate_active(project.pk):
                raise _Stop('MAINTENANCE_LOCKED')
            pending = list(lease.pending_items()[: batch_size()])
            if not pending:
                break
            policy, bound, schema, controls = _validate(project, row['config_snapshot'] or {})
            run_state = Run(
                row['org_id'],
                row['number'],
                row['total'],
                row['config_snapshot'] or {},
                project,
                policy,
                bound,
                schema,
                controls,
            )
            batch = _prepare(lease, run_state, pending)
            if not batch:
                continue
            for ready, outcome in _infer(lease, run_state, batch):
                _publish(lease, run_state, ready.item.task_id, outcome, pending=ready)
        except _LostFence:
            return
        except _Stop as stop:
            finish(lease, error_code=stop.code)
            return
        except UpstreamError as exc:
            finish(lease, error_code=exc.code)
            return
        # TemporaryUpstream propagates: B3 finishes the job as UPSTREAM_TEMPORARY with backoff.
    if row['total'] == 1:
        from mzs.jobs.models import JobItem

        item = JobItem.objects.filter(job_id=lease.job_id, state=ItemState.SUCCEEDED).first()
        if item is not None:
            publish(lease, result_ref={'type': 'task', 'id': item.task_id})


__all__ = ['auto_accept_supported', 'batch_size', 'run']
