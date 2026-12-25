"""B3 prelabel worker (``MZS_JOB_HANDLERS['prelabel'] = 'mzs.prelabel.handler.run'``).

Lock protocol (architecture §5.4/§6.2): inference runs **outside** any transaction or row lock.
Each item is then published in its own transaction that takes ``Organization → project latch →
Task row → Job fence`` in that order, re-checks maintenance, eligibility and the input revision
under those locks, writes the prediction and calls :func:`mzs.jobs.worker.publish`. A lost fence
rolls the item back and stops the run.

Automatic acceptance (architecture §6.2.4) is **off by default**. A prediction becomes a formal
annotation only inside that same transaction, after the task row lock is held, and only while all
of these hold:

* the project policy at its frozen version has ``auto_accept`` on, and this is not an ``on_open``
  job: its actor is the annotator the editor has just opened the task for;
* the job actor *currently* holds the explicit ``prelabel.auto_accept`` capability;
* the validated outcome carries a score at or above ``accept_threshold`` and fills every control
  the bound model is mapped to, with every task reference pinned to the same immutable version
  that was used for inference; matching bytes from a mutable path only qualify for prediction;
* a verified organization-specific machine author is available, and no human has touched the task:
  no annotation at all (a skip is a human decision too), no unexpired ``TaskLock`` and no draft.

Anything else leaves the prediction in place and writes no annotation. An accepted annotation is
authored by the organization's dedicated service identity, never by the actor or a worker, and
records ``parent_prediction`` plus a provenance snapshot so its machine origin survives a later
prediction purge. Native child inserts (locks, drafts, annotations) take ``FOR KEY SHARE`` on the
task row, so a human write that starts while the worker holds ``Task`` waits for that short
transaction, and a human write in flight makes the worker wait and then see it: the task row
serializes the two. ``test_prelabel_auto_accept_pg.py`` exercises those interleavings on PostgreSQL.
"""

import logging
from dataclasses import dataclass, replace
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
from mzs.access.policy import permission_codes
from mzs.jobs.models import ItemState, Job
from mzs.jobs.service import live_member
from mzs.jobs.worker import finish, publish
from mzs.model_registry.models import ModelEndpoint, ProjectModelBinding
from mzs.model_registry.services import ModelUnavailable, runnable_binding
from mzs.project_ops.maintenance import ACTIVE, gate_active
from mzs.project_ops.models import PrelabelPolicy, ProjectProfile
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import APIException
from tasks.functions import bulk_create_annotations_with_side_effects
from tasks.models import Annotation, AnnotationDraft, Prediction, Task, TaskLock

from .client import UpstreamError, mapping_version, predict
from .media import InputError, ItemInputs, input_revision, item_inputs, task_input_revision
from .models import PrelabelAnnotationAuthor, PrelabelOutput
from .selection import skip_reason
from .service import controls_for
from .validation import FAILED, OK, SKIPPED, Outcome, complete_annotation, validate

logger = logging.getLogger(__name__)
DEFAULT_BATCH_SIZE = 16  # architecture §6.1: inference batch bound
ACCEPT_CAPABILITY = 'prelabel.auto_accept'
AUTO_ACCEPT_SOURCE = 'auto_accept'


class _LostFence(Exception):
    """The job, its lease or the project latch moved on. Roll the current item back and stop."""


class _Stop(Exception):
    """End the run with a stable job ``error_code``."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def auto_accept_supported():
    """The reviewed write path exists and its PostgreSQL interleaving regression guards it.

    Support is not enablement: the project policy defaults to off, and acceptance additionally
    requires an authorized actor and immutable media. The current media backends supply no
    pinned versions. See :func:`acceptance` and :func:`_publish` for the publication gates.
    """
    return True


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
    source: str = 'manual'
    actor_member_id: int | None = None

    @property
    def scope(self):
        return self.config.get('scope', 'all')

    @property
    def overwrite(self):
        return bool(self.config.get('overwrite', False))


@dataclass(frozen=True)
class Pending:
    item: object
    inputs: ItemInputs
    revision: str
    task_revision: str


@dataclass(frozen=True)
class Decision:
    """Whether one stored prediction becomes a formal annotation, and why not when it does not."""

    accept: bool
    reason: str = ''


@transaction.atomic
def service_identity(org_id):
    """Return the organization's provisioned, non-login author, or None if its binding is invalid."""
    Organization.objects.select_for_update().get(pk=org_id)
    users = get_user_model().objects
    prefix = f'ai-prelabel+{org_id}'
    domain = 'mzs.invalid'
    email = f'{prefix}@{domain}'
    author = PrelabelAnnotationAuthor.objects.filter(organization_id=org_id).first()
    if author is None:
        # Historical predictably named accounts have no trustworthy binding. Never adopt one,
        # even if it resembles a machine account. Use a fresh address if the name is occupied.
        fields = {'first_name': 'MZS', 'last_name': 'AI', 'is_active': False}
        try:
            with transaction.atomic():
                user = users.create_user(email=email, **fields)
        except IntegrityError:
            if not users.filter(email=email).exists():
                raise
            user = users.create_user(email=f'{prefix}-{uuid4().hex}@{domain}', **fields)
        # Native User post_save provisions a token even for inactive users. Revoke it
        # before the new user and its trusted binding are visible to other transactions.
        Token.objects.filter(user=user).delete()
        PrelabelAnnotationAuthor.objects.create(organization_id=org_id, user=user)
    else:
        user = users.select_for_update().filter(pk=author.user_id).first()
        if user is None:
            return None

    local, _, user_domain = user.email.rpartition('@')
    if (
        user_domain != domain
        or (local != prefix and not local.startswith(f'{prefix}-'))
        or user.is_active
        or user.is_staff
        or user.is_superuser
        or user.active_organization_id is not None
        or user.has_usable_password()
        or Organization.objects.filter(created_by=user).exists()
        or OrganizationMember.objects.filter(user=user).exists()
        or Token.objects.filter(user=user).exists()
        or user.groups.exists()
        or user.user_permissions.exists()
    ):
        return None
    return user


def human_presence(task_id):
    """The human claim on a task, or ``None``: any annotation, an unexpired lock, or a draft."""
    if Annotation.objects.filter(task_id=task_id).exists():
        return 'HUMAN_ANNOTATED'
    if TaskLock.objects.filter(task_id=task_id, expire_at__gt=timezone.now()).exists():
        return 'HUMAN_EDITING'
    if AnnotationDraft.objects.filter(task_id=task_id).exists():
        return 'HUMAN_DRAFT'
    return None


def actor_holds(org_id, member_id, code):
    """The job actor's *live* grant; the worker never lends its own identity to a job."""
    return code in permission_codes(live_member(org_id, member_id))


def acceptance(run, outcome, task_id):
    """Decide automatic acceptance for one stored outcome. Call only with the task row locked.

    The human checks come last so they read the state that exists after every lock, draft and
    submit that committed before the worker took the task row.
    """
    policy = run.policy
    if not auto_accept_supported() or not policy.auto_accept:
        return Decision(False, 'POLICY_OFF')
    if run.source == 'on_open':
        return Decision(False, 'HUMAN_OPENED')
    if outcome.accept_score is None:
        return Decision(False, 'NO_SCORE')
    if outcome.accept_score < policy.accept_threshold:
        return Decision(False, 'BELOW_ACCEPT_THRESHOLD')
    if not outcome.unfiltered or not complete_annotation(outcome.result, run.controls, run.project.label_config):
        return Decision(False, 'INCOMPLETE_OUTPUT')
    if run.actor_member_id is None or not actor_holds(run.org_id, run.actor_member_id, ACCEPT_CAPABILITY):
        return Decision(False, 'CAPABILITY_REQUIRED')
    claim = human_presence(task_id)
    return Decision(claim is None, claim or '')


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


def _validate_publication(run):
    """Re-read and hold configuration rows until artifact publication commits."""
    # Permit a human write holding a task row to finish its project FK check.
    project = Project.objects.select_for_update(no_key=True).filter(pk=run.project.pk, organization_id=run.org_id).first()
    if project is None:
        raise _Stop('INVALID_PRELABEL_SNAPSHOT')
    policy_row = PrelabelPolicy.objects.select_for_update().filter(project_id=project.pk).first()
    if policy_row is None or not policy_row.enabled:
        raise _Stop('PRELABEL_DISABLED')
    if policy_row.version != run.policy.version or any(
        getattr(policy_row, field) != getattr(run.policy, field)
        for field in ('trigger', 'display_threshold', 'auto_accept', 'accept_threshold')
    ):
        raise _Stop('POLICY_VERSION_CHANGED')
    # Health probes take the endpoint lock before marking its bindings stale.
    endpoint = ModelEndpoint.objects.select_for_update().filter(pk=run.bound.model_id).first()
    if endpoint is None:
        raise _Stop('MODEL_UNAVAILABLE')
    binding = ProjectModelBinding.objects.select_for_update().filter(project_id=project.pk).first()
    if binding is None:
        raise _Stop('PRELABEL_UNAVAILABLE')
    if binding.model_endpoint_id != endpoint.pk:
        raise _Stop('MODEL_REVISION_CHANGED')
    policy, bound, schema, controls = _validate(project, run.config)
    if bound != run.bound:
        raise _Stop('MODEL_REVISION_CHANGED')
    return replace(run, project=project, policy=policy, bound=bound, schema=schema, controls=controls)


def _accept(run, task, pending, outcome, prediction, author):
    """Create the formal annotation through the native bulk path, authored by the service identity.

    The provenance snapshot lives on the annotation itself (``Annotation.prediction`` is the native
    "prediction viewed at the time of annotation"), so a later prediction purge, which nulls
    ``parent_prediction``, cannot erase that the result came from a machine.
    """
    bound = run.bound
    item = pending.item
    annotation = Annotation(
        result=list(outcome.result),
        result_count=len(outcome.result),
        task=task,
        project=run.project,
        completed_by=author,
        parent_prediction=prediction,
        prediction={
            'result': list(outcome.result),
            'score': outcome.score,
            'model_version': bound.model_version,
            'mzs': {
                'source': AUTO_ACCEPT_SOURCE,
                'job_id': str(item.job_id),
                'job_item_id': item.pk,
                'model_endpoint_id': bound.model_id,
                'binding_version': bound.binding_version,
                'model_version': bound.model_version,
                'mapping_version': mapping_version(bound.label_map),
                'config_digest': bound.config_digest,
                'input_revision': pending.revision,
                'input_versions': pending.inputs.immutable_versions,
                'accept_threshold': run.policy.accept_threshold,
            },
        },
    )
    created = bulk_create_annotations_with_side_effects(
        [annotation],
        project=run.project,
        # Counters and is_labeled are recomputed below inside this transaction: the queued recount
        # could run before the publication commits and find no annotation.
        update_task_counters=False,
        recalculate_stats=False,
    )
    run.project.update_tasks_counters_and_is_labeled(Task.objects.filter(pk=task.pk), run_sync=True)
    return created[0]


def _store(run, task, pending, outcome, author):
    """Move the model's current prediction pointer and, with a verified author, accept it."""
    bound = run.bound
    if author is not None:
        # Auto-acceptance is a human-facing commitment: re-read the media at the point of
        # writing so a replacement between the publication recheck and this insert cannot
        # turn a stale prediction into a formal annotation.
        try:
            verify_inputs = item_inputs(task, run.controls, project=run.project)
        except InputError:
            author = None
        else:
            if input_revision(task, verify_inputs.payload) != pending.revision or (
                pending.inputs.immutable_versions is not None
                and verify_inputs.immutable_versions != pending.inputs.immutable_versions
            ):
                author = None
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
    if run.project.model_version != bound.model_version:
        Project.objects.filter(pk=run.project.pk).update(model_version=bound.model_version)
        run.project.model_version = bound.model_version
    annotation = _accept(run, task, pending, outcome, prediction, author) if author is not None else None
    fields = {
        'binding_version': bound.binding_version,
        'model_version': bound.model_version,
        'config_digest': bound.config_digest,
        'input_revision': pending.revision,
        'mapping_version': mapping_version(bound.label_map),
        'score': outcome.score,
        'job_item': pending.item,
        'annotation': annotation,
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
    if pending is None:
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
        run = _validate_publication(run)
        if outcome.state != OK:
            if not publish(lease, item_id=task_id, outcome=outcome.item_state, reason=outcome.reason):
                raise _LostFence
            return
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
        media_gate = 'INPUT_UNVERIFIED'
        if reason is None:
            if task_input_revision(task) != pending.task_revision:
                reason = 'INPUT_CHANGED'
            else:
                try:
                    current_inputs = item_inputs(task, run.controls, project=run.project)
                except InputError:
                    # The inferred result may still be retained as a prediction.
                    pass
                else:
                    original_versions = pending.inputs.immutable_versions
                    current_versions = current_inputs.immutable_versions
                    if input_revision(task, current_inputs.payload) != pending.revision or (
                        original_versions is not None
                        and current_versions is not None
                        and current_versions != original_versions
                    ):
                        reason = 'INPUT_CHANGED'
                    elif original_versions is None or current_versions is None:
                        media_gate = 'INPUT_NOT_IMMUTABLE'
                    else:
                        media_gate = ''
        if reason is not None:
            if not publish(lease, item_id=task_id, outcome=ItemState.SKIPPED, reason=reason):
                raise _LostFence
            return
        # Every acceptance gate, including the human ones, is evaluated with the task row locked.
        decision = Decision(False, media_gate) if media_gate else acceptance(run, outcome, task_id)
        author = service_identity(run.org_id) if decision.accept else None
        if decision.accept and author is None:
            decision = Decision(False, 'MACHINE_AUTHOR_UNVERIFIED')
        _store(run, task, pending, outcome, author)
        if decision.accept:
            logger.info('mzs prelabel: task %s auto-accepted by job %s', task_id, lease.job_id)
        else:
            logger.debug('mzs prelabel: task %s keeps its prediction only (%s)', task_id, decision.reason)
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
        ready.append(Pending(item, inputs, input_revision(task, inputs.payload), task_input_revision(task)))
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
            {'task_id': pending.item.task_id, 'inputs': pending.inputs.payload, 'input_revision': pending.revision}
            for pending in batch
        ],
        # Automatic acceptance needs to see every region before local display filtering.
        min_score=0.0 if run.policy.auto_accept and run.source != 'on_open' else run.policy.display_threshold,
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
        .values('org_id', 'project_id', 'config_snapshot', 'number', 'total', 'source', 'actor_member_id')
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
            project = Project.objects.filter(pk=row['project_id'], organization_id=row['org_id']).first()
            if project is None:
                raise _Stop('INVALID_PRELABEL_SNAPSHOT')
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
                source=row['source'],
                actor_member_id=row['actor_member_id'],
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
