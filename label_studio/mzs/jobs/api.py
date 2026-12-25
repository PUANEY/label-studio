import re
from functools import wraps
from uuid import UUID

from django.db import OperationalError, transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from mzs.access.api_base import AccessError, AccessView, StrictInput, validated
from organizations.models import Organization
from projects.models import Project
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .models import DEMO_SOURCE, TERMINAL, IdempotencyRecord, ItemState, Job, JobDismissal, Kind, State
from .service import (
    CONTROL_CODES,
    VIEW_CODES,
    admit_retry,
    audit,
    checked_key,
    replay_entry,
    request_hash,
    transition,
)

BUSINESS_KINDS = (Kind.PRELABEL, Kind.DELIVERY)
RETRYABLE = (State.CANCELED, State.FAILED, State.PARTIAL_FAILED)
CANCEL = {
    State.QUEUED: State.CANCELED,
    State.PAUSED: State.CANCELED,
    State.RUNNING: State.CANCELING,
    State.PAUSING: State.CANCELING,
}
PAUSE = {State.QUEUED: State.PAUSED, State.RUNNING: State.PAUSING}


def delivery_state(job):
    delivery = getattr(job, 'delivery', None) if job.kind == Kind.DELIVERY else None
    if delivery and delivery.deleted_at:
        return 'withdrawn'
    if job.snapshot_status == 'available' and delivery and delivery.snapshot_expires_at <= timezone.now():
        return 'expired'
    return job.snapshot_status


def retry_error(job):
    status = delivery_state(job)
    if status == 'withdrawn':
        return 'INVALID_JOB_STATE'
    if status == 'expired' or job.error_code == 'SNAPSHOT_EXPIRED':
        return 'SNAPSHOT_EXPIRED'
    if job.error_code in ('SOURCE_CHANGED', 'ACCESS_REVOKED', 'HANDLER_UNAVAILABLE', 'INCOMPATIBLE_CONFIG'):
        return job.error_code
    if job.kind == Kind.MAINTENANCE:
        if job.items.filter(terminal_reason='INPUT_REVISION_CHANGED').exists():
            return 'PURGE_CONFIRMATION_INVALID'
        try:
            admit_retry(job)
        except AccessError as exc:
            return exc.get_codes()
        except PermissionDenied:
            return 'PERMISSION_DENIED'
    return ''


def actions(job, codes):
    allowed = []
    if job.source != DEMO_SOURCE and CONTROL_CODES[job.kind] in codes:
        if job.kind == Kind.PRELABEL:
            if job.state in PAUSE:
                allowed.append('pause')
            if job.state == State.PAUSED:
                allowed.append('resume')
        if job.state in CANCEL and not job.irreversible:
            allowed.append('cancel')
        if job.state in RETRYABLE and not retry_error(job):
            allowed.append('retry')
    if job.state in TERMINAL:
        allowed.append('dismiss')
    return allowed


def serialize(job, codes):
    data = {
        'id': str(job.id),
        'number': job.number,
        'kind': job.kind,
        'project_id': job.project_id,
        'title': job.title,
        'state': job.state,
        'version': job.version,
        'progress': {
            name: getattr(job, name) for name in ('total', 'processed', 'succeeded', 'failed', 'skipped', 'phase')
        },
        'created_at': job.created_at.isoformat(),
        'updated_at': job.updated_at.isoformat(),
        'allowed_actions': actions(job, codes),
    }
    for name in ('result_ref', 'error_code'):
        if getattr(job, name):
            data[name] = getattr(job, name)
    if job.failed:
        reason_counts = {}
        for reason in job.items.filter(state=ItemState.FAILED).values_list('terminal_reason', flat=True):
            code = reason or 'UPSTREAM_ITEM_ERROR'
            reason_counts[code] = reason_counts.get(code, 0) + 1
        if reason_counts:
            data['failure_reasons'] = [
                {'code': code, 'count': count} for code, count in sorted(reason_counts.items())
            ]
    if job.kind == Kind.DELIVERY:
        status = delivery_state(job)
        data['snapshot_status'] = (
            ('expired' if job.snapshot_status == 'available' else 'not_captured') if status == 'withdrawn' else status
        )
    return data


def persistent(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except OperationalError as exc:
            raise AccessError('PERSISTENCE_UNAVAILABLE', 'Job storage is unavailable.', 503) from exc

    return wrapper


class JobView(AccessView):
    capability = 'jobs.view'

    def visible(self):
        kinds = [kind for kind, code in VIEW_CODES.items() if code in self.codes]
        project_ids = Project.objects.filter(organization_id=self.org_id).values('pk')
        return Job.objects.filter(org_id=self.org_id, kind__in=kinds).filter(
            Q(project_id__isnull=True) | Q(project_id__in=project_ids)
        )

    def find_job(self, pk, *, lock=False):
        try:
            pk = UUID(pk)
        except ValueError as exc:
            raise Http404 from exc
        jobs = self.visible()
        if lock:
            jobs = jobs.select_for_update()
        job = jobs.filter(pk=pk).first()
        if job is None:
            raise Http404
        return job

    def lock_org(self):
        org_id = self.org_id
        if not Organization.objects.select_for_update().filter(pk=org_id).exists():
            raise PermissionDenied()
        self.authorize()
        if self.org_id != org_id:
            raise PermissionDenied()

    def store_response(self, entry, data, status, *, job=None):
        if entry['key'] is not None:
            IdempotencyRecord.objects.create(**entry, job=job, response={'data': data, 'status': status})
        return Response(data, status=status)


class JobList(JobView):
    @persistent
    def get(self, request):
        query = request.query_params
        kind = query.get('kind')
        if kind is not None and kind not in Kind.values:
            raise serializers.ValidationError({'kind': 'Invalid job kind.'})
        jobs = self.visible().filter(kind__in=[kind] if kind else BUSINESS_KINDS)
        states = query.getlist('state')
        if states:
            if any(state not in State.values for state in states):
                raise serializers.ValidationError({'state': 'Invalid job state.'})
            jobs = jobs.filter(state__in=states)
        if 'project_id' in query:
            value = query['project_id']
            if not re.fullmatch(r'[0-9]{1,19}', value) or not 0 < int(value) <= 2**63 - 1:
                raise serializers.ValidationError({'project_id': 'Invalid project ID.'})
            jobs = jobs.filter(project_id=int(value))
        dismissed = JobDismissal.objects.filter(user=request.user).values('job_id')
        jobs = jobs.exclude(pk__in=dismissed).select_related('delivery').order_by('-updated_at', '-id')
        return self.page(jobs, lambda job: serialize(job, self.codes))


class JobDetail(JobView):
    @persistent
    def get(self, request, pk):
        return Response(serialize(self.find_job(pk), self.codes))


class ActionInput(StrictInput):
    action = serializers.ChoiceField(choices=('pause', 'resume', 'cancel', 'retry', 'dismiss'))


class JobActions(JobView):
    @persistent
    @transaction.atomic
    def post(self, request, pk):
        self.lock_org()
        job = self.find_job(pk, lock=True)
        action = validated(ActionInput, request.data)['action']
        if action != 'dismiss' and CONTROL_CODES[job.kind] not in self.codes:
            raise PermissionDenied()
        key = checked_key(request.headers.get('Idempotency-Key'), required=action == 'retry')
        digest = request_hash([str(job.pk), request.data, request.headers.get('If-Match')])
        record, entry = replay_entry(self.member, 'job:action', key, digest)
        if record:
            return Response(record.response['data'], status=record.response['status'])
        self.version(job.version)
        if action not in actions(job, self.codes):
            code = retry_error(job) if action == 'retry' and job.state in RETRYABLE else ''
            raise AccessError(code or 'INVALID_JOB_STATE', 'Action is unavailable in the current job state.')
        if action == 'dismiss':
            _, created = JobDismissal.objects.get_or_create(job=job, user=request.user)
            if created:
                audit(job, action, member_id=self.member.pk)
        else:
            state = State.QUEUED
            if action == 'pause':
                state = PAUSE[job.state]
            elif action == 'cancel':
                state = CANCEL[job.state]
            elif action == 'retry':
                # A retry is admitted like a new run of the same kind: the shared limits and the
                # scope checks of the kind (a maintenance retry must still own its latch).
                admit_retry(job)
                self.prepare_retry(job)
            transition(job, state, action, member_id=self.member.pk)
        return self.store_response(entry, serialize(job, self.codes), 202 if action == 'retry' else 200, job=job)

    @staticmethod
    def prepare_retry(job):
        job.items.filter(state__in=(ItemState.FAILED, ItemState.CANCELED)).update(
            state=ItemState.PENDING, terminal_reason='', result_ref=None
        )
        job.processed -= job.failed
        job.failed = 0
        job.attempt += 1
        job.save(update_fields=['processed', 'failed', 'attempt'])


class DismissTerminal(JobView):
    @persistent
    @transaction.atomic
    def post(self, request):
        self.lock_org()
        validated(StrictInput, request.data)
        key = checked_key(request.headers.get('Idempotency-Key'), required=True)
        record, entry = replay_entry(self.member, 'job:dismiss-terminal', key, request_hash(request.data))
        if record:
            return Response(record.response['data'], status=record.response['status'])
        dismissed = JobDismissal.objects.filter(user=request.user).values('job_id')
        jobs = self.visible().filter(kind__in=BUSINESS_KINDS, state__in=TERMINAL).exclude(pk__in=dismissed)
        count = 0
        for job in jobs.order_by('pk').iterator(chunk_size=1000):
            JobDismissal.objects.create(job=job, user=request.user)
            audit(job, 'dismiss', member_id=self.member.pk)
            count += 1
        return self.store_response(entry, {'dismissed_count': count}, 200)
