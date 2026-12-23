"""Idempotent, additive builder for the approved 8082 demo data-gap fill.

This builder never adopts or rewrites the existing demo ledger. It only adds the missing
projects, reviewer role, timeline corrections, terminal jobs and real delivery artifacts.
Ownership of the role, model and projects is recorded in a dedicated gap-fill ledger so a
later run never claims a pre-existing row by title, name or key.
"""

import hashlib
import json
import logging
import shutil
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path

from data_export.mixins import write_json_array
from django.conf import settings
from django.core.management.base import CommandError
from django.db import transaction
from django.utils import timezone
from mzs.access.models import AccessAudit, MemberAccess, OrganizationAccess, Role
from mzs.delivery import artifacts
from mzs.delivery.formats import check_format
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.delivery.snapshot import SnapshotExport, freeze_ids
from mzs.delivery.storage import artifact_path, stage_immutable, staging
from mzs.demo_artifacts import remember_files
from mzs.demo_gap_corpus import GAP_CORPORA, GapCorpus
from mzs.demo_gap_manifest import load_task_maps, record_task_map
from mzs.demo_models import DemoGapLedger, DemoSeed
from mzs.jobs.models import DEMO_SOURCE, DispatchState, IdempotencyRecord, ItemState, JobAudit, Kind, State
from mzs.jobs.service import audit, submit, transition
from mzs.model_registry.compatibility import config_digest
from mzs.model_registry.models import Adapter, Health, ModelEndpoint, ProjectModelBinding
from mzs.model_registry.services import capabilities_digest
from mzs.prelabel.client import mapping_version
from mzs.prelabel.media import task_input_revision
from mzs.prelabel.models import PrelabelOutput
from mzs.project_ops.models import PrelabelPolicy, ProjectProfile
from organizations.models import OrganizationMember
from projects.models import Project, ProjectMember, ProjectSummary
from tasks.models import Annotation, AnnotationDraft, Prediction, Task

logger = logging.getLogger(__name__)

MODEL_NAME = '演示补齐｜离线规则样本'
MODEL_KEY = 'demo-gap-rules'
MODEL_VERSION = 'offline-rules-2'
REVIEWER_KEY = 'reviewer'
REVIEWER_NAME = '审核员'
REVIEWER_DESCRIPTION = '复核标注结果、维护标注质量；不管理模型、项目和系统设置。'
REVIEWER_CODES = [
    'dashboard.view',
    'projects.view',
    'tasks.view',
    'annotations.view',
    'annotations.create',
    'annotations.change',
    'annotations.delete',
    'predictions.view',
    'deliveries.view',
    'deliveries.download',
    'jobs.view',
]
REVIEWER_EMAILS = (
    'mzs-demo-1-gu@example.invalid',
    'mzs-demo-1-shen@example.invalid',
)
APPROVED_ORGANIZATION_ID = 1
# Approved timeline corrections. The expected drift timestamp is the exact pre-gap value
# from the 8082 backup; a task is only touched when its current value still matches it.
# task_id: (project_id, inner_id, expected_original_drift_updated_at)
TIMELINE_FIXES = {
    14: (2, 13, datetime(2026, 12, 22, 14, 28, 23, 622706, tzinfo=dt_timezone.utc)),
    15: (2, 14, datetime(2026, 12, 22, 14, 28, 23, 624572, tzinfo=dt_timezone.utc)),
    36: (4, 1, datetime(2026, 12, 22, 14, 28, 24, 16494, tzinfo=dt_timezone.utc)),
    37: (4, 2, datetime(2026, 12, 22, 14, 28, 24, 18785, tzinfo=dt_timezone.utc)),
    38: (4, 3, datetime(2026, 12, 22, 14, 28, 24, 20817, tzinfo=dt_timezone.utc)),
    39: (4, 4, datetime(2026, 12, 22, 14, 28, 24, 22772, tzinfo=dt_timezone.utc)),
    40: (4, 5, datetime(2026, 12, 22, 14, 28, 24, 25147, tzinfo=dt_timezone.utc)),
    41: (4, 6, datetime(2026, 12, 22, 14, 28, 24, 26804, tzinfo=dt_timezone.utc)),
}


SNAPSHOT_DIGEST_ACTION = 'demo_gap_fill.snapshot_digest'
SNAPSHOT_FILES = ('snapshot.json', 'tasks.json')


def snapshot_content_digest(directory):
    """Digest the persisted snapshot content, including file names and lengths."""
    digest = hashlib.sha256()
    directory = Path(directory)
    for name in SNAPSHOT_FILES:
        path = directory / name
        data = path.read_bytes()
        digest.update(name.encode('utf-8'))
        digest.update(len(data).to_bytes(8, 'big'))
        digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest()


def backdate(obj, when):
    fields = {field.name for field in obj._meta.concrete_fields}
    dates = {name: when for name in ('created_at', 'updated_at', 'date_joined') if name in fields}
    type(obj)._base_manager.filter(pk=obj.pk).update(**dates)
    for name, value in dates.items():
        setattr(obj, name, value)
    return obj


def _matches_expected_drift(actual, expected):
    if actual is None:
        return False
    # Full backup precision is required; whole-second inputs must be confirmed
    # explicitly rather than treated as a wildcard for sub-second differences.
    if expected.microsecond == 0:
        return False
    return actual == expected


class DemoGapBuilder:
    def __init__(self, org, manifest=None, *, ledger=None, ledger_is_new=None):
        self.org = org
        self.manifest = manifest
        self.now = timezone.now().replace(microsecond=0)
        self.members = {}
        self.artifact_keys = manifest.artifact_keys if manifest is not None else {}
        self.role_created = 0
        self.role_assigned = 0
        self.role_drift = []
        self.member_drift = []
        self.expired_artifacts = []
        self.timeline_fixed = []
        self.timeline_skipped = []
        self.existing_projects = []
        self._ledger = ledger
        self._ledger_is_new = ledger_is_new
        self._role_created_this_run = False
        self._task_maps = {}
        self._task_maps_loaded = False
        self._snapshot_digests = None

    def _ensure_ledger(self):
        if self._ledger is None:
            self._ledger, self._ledger_is_new = DemoGapLedger.objects.get_or_create(organization=self.org)
        elif self._ledger_is_new is None:
            self._ledger_is_new = False
        return self._ledger

    def _load_task_maps(self):
        if not self._task_maps_loaded:
            self._task_maps = load_task_maps(self.org.pk)
            self._task_maps_loaded = True
        return self._task_maps

    def _load_snapshot_digests(self):
        if self._snapshot_digests is None:
            digests = {}
            rows = AccessAudit.objects.filter(
                organization=self.org, action=SNAPSHOT_DIGEST_ACTION
            ).values_list('after', flat=True)
            for after in rows:
                if not isinstance(after, dict):
                    continue
                delivery_id = after.get('delivery_id')
                snapshot_key = after.get('snapshot_key')
                digest = after.get('digest')
                if delivery_id and snapshot_key and digest:
                    digests[(str(delivery_id), str(snapshot_key))] = str(digest)
            self._snapshot_digests = digests
        return self._snapshot_digests

    def _remember_files(self, source):
        def on_prepublish(files):
            if self.manifest is not None:
                self.manifest.prepare(files)

        def on_registered(files):
            if self.manifest is not None:
                self.manifest.register(files)

        return remember_files(
            self.artifact_keys, source, on_registered=on_registered, on_prepublish=on_prepublish
        )

    def member_email(self, key):
        return f'mzs-demo-{self.org.pk}-{key}@example.invalid'

    def reviewer_emails(self):
        return tuple(self.member_email(key) for key in ('gu', 'shen'))

    def _active_member(self, email):
        return (
            OrganizationMember.objects.select_related('user')
            .filter(
                organization=self.org,
                user__email__iexact=email,
                deleted_at__isnull=True,
                user__is_active=True,
            )
            .first()
        )

    def member(self, key):
        if key not in self.members:
            email = self.member_email(key)
            member = self._active_member(email)
            if member is None:
                raise OrganizationMember.DoesNotExist(
                    f'Active demo member {email!r} is missing in organization {self.org.pk}.'
                )
            self.members[key] = member
        return self.members[key]

    def build(self):
        if self.org.pk != APPROVED_ORGANIZATION_ID:
            raise CommandError(
                f'Gap-fill is only approved for organization {APPROVED_ORGANIZATION_ID}; '
                f'refusing organization {self.org.pk}.'
            )
        with transaction.atomic():
            ledger = self._ensure_ledger()
            self.preflight()
            role = self.ensure_reviewer_role()
            self.assign_reviewer(role)
            self.fix_timelines()
            model = self.ensure_model()
            created_projects = []
            skipped_projects = []
            for corpus in GAP_CORPORA:
                owned_id = (ledger.projects or {}).get(corpus.key)
                if owned_id is not None:
                    project = Project.objects.filter(pk=owned_id, organization=self.org).first()
                    if project is None:
                        raise CommandError(
                            f'Gap-fill ownership state is incomplete: owned project for {corpus.key} is missing.'
                        )
                    self.existing_projects.append(project.pk)
                    skipped_projects.append(project.title)
                    continue
                if Project.objects.filter(organization=self.org, title=corpus.title).exists():
                    raise CommandError(
                        f'Gap-fill refused: project title {corpus.title!r} already exists '
                        'without a gap-fill ownership record.'
                    )
                project = self.create_project(corpus, model)
                ledger.projects[corpus.key] = project.pk
                ledger.save(update_fields=['projects', 'updated_at'])
                created_projects.append(project.pk)
            return {
                'role_created': self.role_created,
                'role_assigned': self.role_assigned,
                'role_drift': self.role_drift,
                'member_drift': self.member_drift,
                'expired_artifacts': self.expired_artifacts,
                'timeline_fixed': self.timeline_fixed,
                'timeline_skipped': self.timeline_skipped,
                'created_projects': created_projects,
                'existing_projects': self.existing_projects,
                'skipped_projects': skipped_projects,
                'artifact_keys': sorted(self.artifact_keys),
            }

    def preflight(self):
        ledger = self._ensure_ledger()
        if self._ledger_is_new:
            conflicts = []
            if Role.objects.filter(organization=self.org, key=REVIEWER_KEY).exists():
                conflicts.append('reviewer role')
            if ModelEndpoint.objects.filter(organization=self.org, name=MODEL_NAME).exists():
                conflicts.append('demo model')
            titles = [corpus.title for corpus in GAP_CORPORA]
            project_conflicts = list(
                Project.objects.filter(organization=self.org, title__in=titles).values_list('title', flat=True)
            )
            conflicts.extend(project_conflicts)
            if conflicts:
                has_legacy_demo = (
                    DemoSeed.objects.filter(organization=self.org).exists()
                    or OrganizationMember.objects.filter(
                        organization=self.org,
                        user__email__startswith=f'mzs-demo-{self.org.pk}-',
                    ).exists()
                )
                if has_legacy_demo:
                    raise CommandError(
                        'Gap-fill refused: legacy demo data without a gap-fill ownership '
                        'record was found (existing demo data has no gap ledger). '
                        'Refusing to adopt or modify legacy 8082 demo data; a separately '
                        f'approved backfill plan is required. Conflicts: {conflicts}.'
                    )
                if any(item in ('reviewer role', 'demo model') for item in conflicts):
                    kind = 'reviewer role' if 'reviewer role' in conflicts else 'demo model'
                    raise CommandError(
                        f'Gap-fill refused: {kind} already exists without a gap-fill ownership record.'
                    )
                raise CommandError(
                    f'Gap-fill refused: project title(s) {project_conflicts} already exist '
                    'without a gap-fill ownership record.'
                )
            return

        if not ledger.role_id:
            raise CommandError('Gap-fill ownership state is incomplete: missing reviewer role ownership.')
        if not Role.objects.filter(
            pk=ledger.role_id, organization=self.org, key=REVIEWER_KEY
        ).exists():
            raise CommandError(
                'Gap-fill ownership state is incomplete: owned reviewer role is missing or changed.'
            )
        if not ledger.model_endpoint_id:
            raise CommandError('Gap-fill ownership state is incomplete: missing model ownership.')
        model = ModelEndpoint.objects.filter(pk=ledger.model_endpoint_id, organization=self.org).first()
        if model is None:
            raise CommandError('Gap-fill ownership state is incomplete: owned model endpoint is missing or changed.')
        expected_keys = {corpus.key for corpus in GAP_CORPORA}
        missing = sorted(key for key in expected_keys if not (ledger.projects or {}).get(key))
        if missing:
            raise CommandError(f'Gap-fill ownership state is incomplete: missing project ownership {missing}.')
        unknown = sorted(set(ledger.projects or {}) - expected_keys)
        if unknown:
            raise CommandError(f'Gap-fill ownership state is incomplete: unknown project ownership {unknown}.')
        for corpus in GAP_CORPORA:
            project = Project.objects.filter(pk=ledger.projects[corpus.key], organization=self.org).first()
            if project is None:
                raise CommandError(
                    f'Gap-fill ownership state is incomplete: owned project for {corpus.key} is missing or moved.'
                )
            self.validate_owned_project(corpus, project, model)

    def validate_owned_project(self, corpus, project, model):
        expected_tasks = {
            index + 1: f'{corpus.key.upper()}-{index + 1:03d}'
            for index in range(len(corpus.samples))
        }
        task_maps = self._load_task_maps()
        task_map = task_maps.get(corpus.key)
        if not isinstance(task_map, dict) or task_map.get('project_id') != project.pk:
            raise CommandError(
                f'Gap-fill ownership state for project {project.pk} appears to be legacy R3 '
                'data: the gap ledger exists but the R4 task primary-key map marker is '
                'missing or changed. Refusing to guess task ownership; a separately '
                'approved task-map backfill plan is required.'
            )
        try:
            mapped_task_ids = {
                int(inner_id): int(task_pk)
                for inner_id, task_pk in (task_map.get('task_ids') or {}).items()
            }
        except (TypeError, ValueError) as exc:
            raise CommandError(
                f'Gap-fill ownership state is incomplete for project {project.pk}: '
                'task primary-key mapping is malformed; a separately approved task-map '
                'backfill plan is required.'
            ) from exc
        if set(mapped_task_ids) != set(expected_tasks) or len(set(mapped_task_ids.values())) != len(
            expected_tasks
        ):
            raise CommandError(
                f'Gap-fill ownership state is incomplete for project {project.pk}: '
                'task primary-key mapping does not match the approved corpus; a separately '
                'approved task-map backfill plan is required.'
            )
        task_rows = list(
            Task.objects.filter(project=project).values_list('pk', 'inner_id', 'data', 'meta')
        )
        if len(task_rows) != len(expected_tasks):
            raise CommandError(
                f'Gap-fill ownership state is incomplete for project {project.pk}: '
                f'expected {len(corpus.samples)} tasks, found {len(task_rows)}.'
            )
        actual_by_pk = {}
        for task_pk, inner_id, data, meta in task_rows:
            if task_pk in actual_by_pk:
                raise CommandError(
                    f'Gap-fill ownership state is incomplete for project {project.pk}: '
                    'duplicate task primary key.'
                )
            actual_by_pk[task_pk] = (inner_id, data, meta)
        if set(actual_by_pk) != set(mapped_task_ids.values()):
            raise CommandError(
                f'Gap-fill ownership state is incomplete for project {project.pk}: '
                'task primary-key set does not match the first-run mapping.'
            )
        for inner_id, case_code in expected_tasks.items():
            task_pk = mapped_task_ids[inner_id]
            actual_inner_id, data, meta = actual_by_pk[task_pk]
            sample = corpus.samples[inner_id - 1]
            if (
                actual_inner_id != inner_id
                or not isinstance(meta, dict)
                or meta.get('demo_gap_case') != case_code
                or not isinstance(data, dict)
                or data.get('text') != sample.text
            ):
                raise CommandError(
                    f'Gap-fill ownership state is incomplete for project {project.pk}: '
                    'task identity content does not match the approved corpus.'
                )
        if not ProjectModelBinding.objects.filter(
            project=project, organization=self.org, model_endpoint=model
        ).exists():
            raise CommandError(
                f'Gap-fill ownership state is incomplete for project {project.pk}: model binding is missing.'
            )
        if not ProjectProfile.objects.filter(project=project).exists() or not PrelabelPolicy.objects.filter(
            project=project
        ).exists():
            raise CommandError(
                f'Gap-fill ownership state is incomplete for project {project.pk}: profile or policy is missing.'
            )
        now = timezone.now()
        for spec in corpus.deliveries:
            job = self._owned_delivery_job(project, spec)
            delivery = Delivery.objects.filter(
                job=job, org=self.org, project_id=project.pk
            ).first()
            if delivery is None or delivery.task_count != spec.task_count:
                raise CommandError(
                    f'Gap-fill ownership state is incomplete for project {project.pk}: '
                    f'delivery {spec.format} is missing or changed.'
                )
            files = list(DeliveryFile.objects.filter(delivery=delivery))
            if len(files) != 2 or {item.kind for item in files} != {'package', 'manifest'}:
                raise CommandError(
                    f'Gap-fill ownership state is incomplete for project {project.pk}: '
                    f'delivery {spec.format} files are missing.'
                )
            for item in files:
                path = artifact_path(item.storage_key)
                if not path.is_file():
                    if item.expires_at <= now or delivery.deleted_at is not None:
                        self.expired_artifacts.append(item.storage_key)
                        continue
                    raise CommandError(
                        f'Gap-fill ownership state is incomplete for project {project.pk}: '
                        f'artifact {item.storage_key} is missing before expiry.'
                    )
                if path.stat().st_size != item.size_bytes:
                    raise CommandError(
                        f'Gap-fill ownership state is incomplete for project {project.pk}: '
                        f'artifact {item.storage_key} is missing or changed.'
                    )
                with path.open('rb') as stream:
                    if hashlib.file_digest(stream, 'sha256').hexdigest() != item.sha256:
                        raise CommandError(
                            f'Gap-fill ownership state is incomplete for project {project.pk}: '
                            f'artifact {item.storage_key} content does not match its digest.'
                        )
            snapshot_expired = (
                delivery.snapshot_expires_at is not None
                and delivery.snapshot_expires_at <= now
            )
            withdrawn = delivery.deleted_at is not None
            if not delivery.snapshot_key:
                if not snapshot_expired and not withdrawn:
                    raise CommandError(
                        f'Gap-fill ownership state is incomplete for project {project.pk}: '
                        'snapshot key is missing before expiry.'
                    )
                self.expired_artifacts.append(f'{delivery.pk}:snapshot')
                continue
            snapshot_dir = artifact_path(delivery.snapshot_key)
            missing_snapshot = [
                name
                for name in ('snapshot.json', 'tasks.json')
                if not (snapshot_dir / name).is_file()
            ]
            if missing_snapshot:
                if snapshot_expired or withdrawn:
                    self.expired_artifacts.append(delivery.snapshot_key)
                    continue
                raise CommandError(
                    f'Gap-fill ownership state is incomplete for project {project.pk}: '
                    'snapshot files are missing before expiry.'
                )
            expected_digest = self._load_snapshot_digests().get(
                (str(delivery.pk), str(delivery.snapshot_key))
            )
            if not expected_digest:
                if snapshot_expired or withdrawn:
                    self.expired_artifacts.append(delivery.snapshot_key)
                    continue
                raise CommandError(
                    f'Gap-fill ownership state is incomplete for project {project.pk}: '
                    'snapshot content digest marker is missing before expiry; a separately '
                    'approved snapshot verification/backfill plan is required.'
                )
            try:
                actual_digest = snapshot_content_digest(snapshot_dir)
            except OSError as exc:
                raise CommandError(
                    f'Gap-fill ownership state is incomplete for project {project.pk}: '
                    f'snapshot content could not be read: {exc}.'
                ) from exc
            if actual_digest != expected_digest:
                raise CommandError(
                    f'Gap-fill ownership state is incomplete for project {project.pk}: '
                    'snapshot content digest does not match the persisted digest.'
                )

    def _owned_delivery_job(self, project, spec):
        from mzs.jobs.models import Job

        key = f'mzs-demo-gap:{project.pk}-{spec.format}'
        job = Job.objects.filter(
            org=self.org,
            project_id=project.pk,
            kind=Kind.DELIVERY,
            idempotency_key=key,
        ).first()
        if job is None:
            raise CommandError(
                f'Gap-fill ownership state is incomplete for project {project.pk}: '
                f'delivery job {spec.format} is missing.'
            )
        return job

    def ensure_reviewer_role(self):
        ledger = self._ensure_ledger()
        if ledger.role_id:
            role = Role.objects.filter(
                pk=ledger.role_id, organization=self.org, key=REVIEWER_KEY
            ).first()
            if role is None:
                raise CommandError(
                    'Gap-fill ownership state is incomplete: owned reviewer role is missing or changed.'
                )
            expected = {
                'name': REVIEWER_NAME,
                'description': REVIEWER_DESCRIPTION,
                'enabled': True,
                'system': False,
                'permission_codes': REVIEWER_CODES,
            }
            drift = {
                field: {'expected': value, 'actual': getattr(role, field)}
                for field, value in expected.items()
                if getattr(role, field) != value
            }
            if drift:
                self.role_drift.append({'role_id': role.pk, 'fields': drift})
                logger.warning(
                    'Gap-fill reviewer role %s has drifted from the approved definition; '
                    'reporting without rewriting: %s',
                    role.pk,
                    sorted(drift),
                )
            return role
        if Role.objects.filter(organization=self.org, key=REVIEWER_KEY).exists():
            raise CommandError(
                'Gap-fill refused: reviewer role already exists without a gap-fill ownership record.'
            )
        role = Role.objects.create(
            organization=self.org,
            key=REVIEWER_KEY,
            name=REVIEWER_NAME,
            description=REVIEWER_DESCRIPTION,
            enabled=True,
            system=False,
            permission_codes=REVIEWER_CODES,
        )
        ledger.role_id = role.pk
        ledger.save(update_fields=['role_id', 'updated_at'])
        self.role_created = 1
        self._role_created_this_run = True
        return role

    def assign_reviewer(self, role):
        ledger = self._ensure_ledger()
        access_version = OrganizationAccess.objects.select_for_update().get_or_create(organization=self.org)[0]
        approved = dict(ledger.approved_members or {})
        assigned = list(ledger.assigned_members or [])
        if not self._role_created_this_run:
            # Completed runs only verify/report authorization drift.  Re-granting
            # a role or re-enabling it would override an administrator decision.
            for email, member_id in approved.items():
                member = (
                    OrganizationMember.objects.select_related('user')
                    .filter(
                        pk=member_id,
                        organization=self.org,
                        user__email__iexact=email,
                        deleted_at__isnull=True,
                        user__is_active=True,
                    )
                    .first()
                )
                if member is None:
                    self.member_drift.append(
                        {
                            'email': email,
                            'member_id': member_id,
                            'reason': 'approved_member_inactive_or_missing',
                        }
                    )
                    continue
                access = MemberAccess.objects.select_for_update().filter(member=member).first()
                if access is None or not access.roles.filter(pk=role.pk).exists():
                    self.member_drift.append(
                        {
                            'email': email,
                            'member_id': member.pk,
                            'reason': 'role_removed',
                        }
                    )
                    continue
                if member.pk not in assigned:
                    self.member_drift.append(
                        {
                            'email': email,
                            'member_id': member.pk,
                            'reason': 'assignment_record_missing',
                        }
                    )
            if self.member_drift:
                logger.warning(
                    'Gap-fill reviewer membership drifted for organization %s; reporting without regranting: %s',
                    self.org.pk,
                    self.member_drift,
                )
            return
        changed = False
        for email in self.reviewer_emails():
            member = (
                OrganizationMember.objects.select_related('user')
                .filter(
                    organization=self.org,
                    user__email__iexact=email,
                    deleted_at__isnull=True,
                    user__is_active=True,
                )
                .order_by('pk')
                .first()
            )
            if member is None:
                continue
            approved[email] = member.pk
            ledger.approved_members = approved
            ledger.save(update_fields=['approved_members', 'updated_at'])
            access, _ = MemberAccess.objects.select_for_update().get_or_create(member=member)
            if access.roles.filter(pk=role.pk).exists():
                if member.pk not in assigned:
                    assigned.append(member.pk)
                    ledger.assigned_members = assigned
                    ledger.save(update_fields=['assigned_members', 'updated_at'])
                continue
            before_ids = list(access.roles.order_by('pk').values_list('pk', flat=True))
            access.roles.add(role)
            access.version += 1
            access.save(update_fields=['version'])
            after_ids = list(access.roles.order_by('pk').values_list('pk', flat=True))
            AccessAudit.objects.create(
                organization=self.org,
                actor=None,
                action='role.assign',
                object_id=member.pk,
                before={'role_ids': before_ids},
                after={
                    'role_ids': after_ids,
                    'source': 'demo_gap_fill',
                    'approved_email': email,
                    'approved_member_id': member.pk,
                },
                access_version=access_version.version + 1,
            )
            if member.pk not in assigned:
                assigned.append(member.pk)
                ledger.assigned_members = assigned
                ledger.save(update_fields=['assigned_members', 'updated_at'])
            self.role_assigned += 1
            changed = True
        if changed:
            access_version.version += 1
            access_version.save(update_fields=['version'])

    def fix_timelines(self):
        if self.org.pk != APPROVED_ORGANIZATION_ID:
            return
        now = timezone.now()
        for task_id, (project_id, inner_id, expected_drift) in TIMELINE_FIXES.items():
            task = (
                Task.objects.select_for_update()
                .filter(
                    pk=task_id,
                    project_id=project_id,
                    project__organization_id=self.org.pk,
                    inner_id=inner_id,
                )
                .first()
            )
            if task is None:
                self.timeline_skipped.append({'id': task_id, 'reason': 'approved_task_not_found'})
                continue
            if expected_drift.microsecond == 0:
                self.timeline_skipped.append(
                    {'id': task_id, 'reason': 'timestamp_precision_requires_confirmation'}
                )
                continue
            if not _matches_expected_drift(task.updated_at, expected_drift):
                self.timeline_skipped.append({'id': task_id, 'reason': 'not_original_drift'})
                continue
            times = list(Prediction.objects.filter(task=task).values_list('updated_at', flat=True))
            times += list(Annotation.objects.filter(task=task).values_list('updated_at', flat=True))
            times += list(AnnotationDraft.objects.filter(task=task).values_list('updated_at', flat=True))
            if not times:
                self.timeline_skipped.append({'id': task_id, 'reason': 'no_business_event'})
                continue
            latest = max(times)
            if latest < task.created_at:
                self.timeline_skipped.append({'id': task_id, 'reason': 'event_before_created'})
                continue
            if latest > now:
                self.timeline_skipped.append({'id': task_id, 'reason': 'event_in_future'})
                continue
            if latest >= task.updated_at:
                self.timeline_skipped.append({'id': task_id, 'reason': 'not_drifted_ahead'})
                continue
            updated = self._conditional_timeline_update(task, latest)
            if updated:
                self.timeline_fixed.append(task_id)
            else:
                self.timeline_skipped.append({'id': task_id, 'reason': 'concurrent_modification'})

    def _conditional_timeline_update(self, task, latest):
        return Task.objects.filter(
            pk=task.pk,
            project_id=task.project_id,
            project__organization_id=self.org.pk,
            updated_at=task.updated_at,
        ).update(updated_at=latest)

    def ensure_model(self):
        ledger = self._ensure_ledger()
        if ledger.model_endpoint_id:
            model = ModelEndpoint.objects.filter(
                pk=ledger.model_endpoint_id, organization=self.org
            ).first()
            if model is None:
                raise CommandError(
                    'Gap-fill ownership state is incomplete: owned model endpoint is missing or changed.'
                )
            return model
        if ModelEndpoint.objects.filter(organization=self.org, name=MODEL_NAME).exists():
            raise CommandError(
                'Gap-fill refused: demo model name already exists without a gap-fill ownership record.'
            )
        model = ModelEndpoint.objects.create(
            organization=self.org,
            name=MODEL_NAME,
            endpoint='https://mzs-demo.invalid/gap-rules',
            adapter=Adapter.LS_ML,
            model_key=MODEL_KEY,
            enabled=False,
            capabilities={'modalities': ['text'], 'control_types': ['choices'], 'modes': ['batch']},
            health_status=Health.UNKNOWN,
        )
        ledger.model_endpoint_id = model.pk
        ledger.save(update_fields=['model_endpoint_id', 'updated_at'])
        when = self.now - timedelta(days=10)
        ModelEndpoint.objects.filter(pk=model.pk).update(created_at=when, updated_at=when)
        return model

    def create_project(self, corpus: GapCorpus, model):
        born = self.now - timedelta(days=corpus.created_days_ago)
        creator = self.member(corpus.creator_key)
        project = Project(
            organization=self.org,
            title=corpus.title,
            color=corpus.color,
            description=f'【演示补齐】{corpus.description}',
            created_by=creator.user,
            label_config=corpus.xml(),
            is_draft=False,
            is_published=True,
        )
        project.save(recalc=False)
        backdate(project, born)
        ProjectSummary.objects.get_or_create(project=project)
        for key in corpus.member_keys:
            member = self.member(key)
            pm = ProjectMember.objects.create(project=project, user=member.user)
            backdate(pm, born)
        self.add_profile_and_policy(project, born)
        binding, _ = ProjectModelBinding.objects.get_or_create(
            project=project,
            defaults={
                'organization': self.org,
                'model_endpoint': model,
                'label_map': {label: label for label in corpus.labels},
                'config_digest': config_digest(project.label_config),
                'validated_endpoint_revision': 1,
                'model_version': MODEL_VERSION,
                'requires_revalidation': False,
                'capabilities_digest': capabilities_digest(model.capabilities),
            },
        )
        tasks = [
            self.create_task(project, corpus, index, sample, born)
            for index, sample in enumerate(corpus.samples)
        ]
        task_ids = {str(task.inner_id): task.pk for task in tasks}
        record_task_map(self.org.pk, project.pk, corpus.key, task_ids)
        self._task_maps[corpus.key] = {
            'project_id': project.pk,
            'task_ids': task_ids,
        }
        predictions = self.predict(corpus, project, tasks, binding)
        events = self.annotate(corpus, project, tasks, predictions, born)
        self.finish_profile(project, born, events)
        for spec in corpus.deliveries:
            self.deliver(corpus, project, tasks[: spec.task_count], spec)
        return project

    def add_profile_and_policy(self, project, born):
        ProjectProfile.objects.create(
            project=project,
            started_at=None,
            last_activity_at=born,
        )
        PrelabelPolicy.objects.create(project=project, enabled=False, auto_accept=False)

    def create_task(self, project, corpus, index, sample, born):
        task = Task.objects.create(
            project=project,
            data={'text': sample.text},
            meta={'demo_gap_case': f'{corpus.key.upper()}-{index + 1:03d}'},
            inner_id=index + 1,
            overlap=1,
        )
        when = born + timedelta(days=1 + index % 2, minutes=index * 7)
        backdate(task, when)
        return task

    def start_job(self, member, project, kind, title, key, tasks, **config):
        job = submit(
            member=member,
            project=project,
            kind=kind,
            title=title,
            key=f'mzs-demo-gap:{key}',
            items={task.pk: task_input_revision(task) for task in tasks},
            source=DEMO_SOURCE,
            config={'offline_demo': True, 'gap_fill': True, **config},
        )
        IdempotencyRecord.objects.get(job=job)
        return job

    def finish_job(self, job, begin, end, state, item_state, *, reason=''):
        job.items.update(state=item_state, terminal_reason=reason)
        job.total = job.items.count()
        job.succeeded = job.total if item_state == ItemState.SUCCEEDED else 0
        job.failed = job.total if item_state == ItemState.FAILED else 0
        job.processed = job.succeeded + job.failed
        job.save(update_fields=['succeeded', 'failed', 'processed', 'phase', 'result_ref'])
        transition(job, state, 'demo.finish', error_code=reason if state == State.FAILED else '')
        type(job).objects.filter(pk=job.pk).update(created_at=begin, updated_at=end)
        audit_rows = list(JobAudit.objects.filter(job=job).order_by('pk'))
        for index, row in enumerate(audit_rows):
            at = begin + (end - begin) * index / max(len(audit_rows) - 1, 1)
            JobAudit.objects.filter(pk=row.pk).update(created_at=at)
        for outbox_row in job.outbox.all():
            assert outbox_row.dispatch_status == DispatchState.CLOSED
            outbox_row.next_attempt_at = begin
            outbox_row.save(update_fields=['next_attempt_at'])

    def predict(self, corpus, project, tasks, binding):
        selected = tasks[: corpus.predicted_count]
        if not selected:
            return {}
        start = max(task.created_at for task in selected) + timedelta(hours=3)
        end = start + timedelta(minutes=4)
        job = self.start_job(
            self.member('zhou'),
            project,
            Kind.PRELABEL,
            '离线样本生成｜' + project.title,
            f'{corpus.key}-predict',
            selected,
            binding=binding.pk,
            policy_version=1,
        )
        transition(job, State.RUNNING, 'demo.generate')
        job.phase = 'offline_generate'
        items = {item.task_id: item for item in job.items.all()}
        predictions = {}
        for index, task in enumerate(selected):
            sample = corpus.samples[index]
            prediction = Prediction.objects.create(
                project=project,
                task=task,
                result=corpus.result(sample, prediction=True),
                model_version=MODEL_VERSION,
                score=0.91,
            )
            backdate(prediction, end)
            item = items[task.pk]
            PrelabelOutput.objects.create(
                project=project,
                task=task,
                model_endpoint_id=binding.model_endpoint_id,
                prediction=prediction,
                job_item=item,
                binding_version=binding.version,
                model_version=MODEL_VERSION,
                config_digest=binding.config_digest,
                mapping_version=mapping_version(binding.label_map),
                input_revision=task_input_revision(task),
                score=0.91,
            )
            item.result_ref = {'type': 'task', 'id': task.pk}
            item.save(update_fields=['result_ref'])
            predictions[task.pk] = prediction
        job.result_ref = {'type': 'project', 'id': project.pk}
        self.finish_job(job, start, end, State.SUCCEEDED, ItemState.SUCCEEDED)
        return predictions

    def annotate(self, corpus, project, tasks, predictions, born):
        events = {}
        start = born + timedelta(days=4, hours=2)
        reviewers = [self.member(key).user for key in corpus.member_keys]
        for index, task in enumerate(tasks[: corpus.annotated_count]):
            when = start + timedelta(minutes=index * 11)
            user = reviewers[index % len(reviewers)]
            prediction = predictions.get(task.pk)
            annotation = Annotation.objects.create(
                task=task,
                project=project,
                completed_by=user,
                updated_by=user,
                lead_time=35 + index * 2,
                result=corpus.result(corpus.samples[index]),
                was_cancelled=False,
                parent_prediction=prediction,
                prediction={'result': prediction.result, 'model_version': prediction.model_version}
                if prediction
                else {},
            )
            backdate(annotation, when)
            events[task.pk] = (when, user)
        for offset, task in enumerate(
            tasks[corpus.annotated_count : corpus.annotated_count + corpus.skipped_count]
        ):
            when = start + timedelta(minutes=(corpus.annotated_count + offset) * 11)
            user = reviewers[offset % len(reviewers)]
            annotation = Annotation.objects.create(
                task=task,
                project=project,
                completed_by=user,
                updated_by=user,
                lead_time=18 + offset,
                result=[],
                was_cancelled=True,
            )
            backdate(annotation, when)
            events[task.pk] = (when, user)
        draft_start = start + timedelta(hours=2)
        draft_offset = corpus.annotated_count + corpus.skipped_count
        for offset, task in enumerate(tasks[draft_offset : draft_offset + corpus.draft_count]):
            when = draft_start + timedelta(minutes=offset * 9)
            user = reviewers[(offset + 1) % len(reviewers)]
            draft = AnnotationDraft.objects.create(
                task=task,
                user=user,
                result=corpus.result(corpus.samples[draft_offset + offset]),
                lead_time=42 + offset,
            )
            backdate(draft, when)
            events[task.pk] = (when, user)
        prediction_times = {}
        for task_id, updated_at in Prediction.objects.filter(task__in=tasks).values_list(
            'task_id', 'updated_at'
        ):
            prediction_times.setdefault(task_id, []).append(updated_at)
        for task in tasks:
            times = [task.created_at, *prediction_times.get(task.pk, [])]
            event = events.get(task.pk)
            if event is not None:
                when, user = event
                times.append(when)
            latest = max(times)
            if latest > self.now:
                raise CommandError('Gap-fill produced a task timestamp in the future.')
            if event is not None:
                Task.objects.filter(pk=task.pk).update(updated_at=latest, updated_by=user)
            else:
                Task.objects.filter(pk=task.pk).update(updated_at=latest)
        return events

    def finish_profile(self, project, born, events):
        prediction_times = list(
            Prediction.objects.filter(project=project).values_list('updated_at', flat=True)
        )
        if events:
            latest = max([when for when, _ in events.values()] + prediction_times)
            started = (
                born + timedelta(days=2)
                if project.mzs_profile.started_at is None
                else project.mzs_profile.started_at
            )
        else:
            latest = max(prediction_times, default=born + timedelta(days=1))
            started = None
        ProjectProfile.objects.filter(project=project).update(
            started_at=started,
            last_activity_at=latest,
            version=1,
        )
        Project.objects.filter(pk=project.pk).update(created_at=born, updated_at=latest)

    def deliver(self, corpus, project, tasks, spec):
        when = self.now - timedelta(days=spec.days_ago)
        ids = [task.pk for task in tasks]
        scope = {'type': 'selected', 'task_ids': ids}
        if freeze_ids(project.pk, scope) != sorted(ids):
            raise CommandError('Gap-fill deliverable contains a task without a formal annotation.')
        check_format(project.label_config, spec.format, False)
        member = self.member('xu') if spec.format == 'CSV' else self.member('zhou')
        title = f'{project.title}｜{spec.label}'
        job = self.start_job(
            member,
            project,
            Kind.DELIVERY,
            title,
            f'{project.pk}-{spec.format}',
            tasks,
            format=spec.format,
        )
        transition(job, State.RUNNING, 'demo.export')
        delivery = Delivery.objects.create(
            org=self.org,
            project_id=project.pk,
            job=job,
            created_by=member.user,
            name=title,
            format=spec.format,
            task_count=len(tasks),
            selection=scope,
            include_media=False,
        )
        Delivery.objects.filter(pk=delivery.pk).update(created_at=when)
        delivery.created_at = when
        captured = when + timedelta(minutes=1)
        with staging() as directory:
            work = Path(directory)
            snapshot, output = work / 'snapshot', work / 'artifacts'
            snapshot.mkdir()
            output.mkdir()
            meta = {'captured_at': captured.isoformat(), 'xml': project.label_config, 'media': {}, 'data_key': None}
            (snapshot / 'snapshot.json').write_text(
                json.dumps(meta, ensure_ascii=False), encoding='utf-8'
            )
            rows = list(
                SnapshotExport(project).get_export_data(
                    task_filter_options={'task_ids': ids, 'only_with_annotations': True},
                    serialization_options={'include_annotation_history': False},
                )
            )
            if {row['id'] for row in rows} != set(ids) or len(rows) != len(ids):
                raise CommandError('Gap-fill snapshot did not contain the frozen task selection.')
            for row in rows:
                for annotation in row['annotations']:
                    annotation.pop('prediction', None)
            with (snapshot / 'tasks.json').open('wb') as stream:
                write_json_array(iter(rows), stream)
            # Fix the digest before conversion input is handed to the converter.
            # Conversion and publication must share the same immutable frozen
            # input, and the initial digest is revalidated after conversion and
            # after publish.
            snapshot_digest = snapshot_content_digest(snapshot)
            frozen_snapshot = work / 'snapshot-frozen'
            shutil.copytree(snapshot, frozen_snapshot)
            if snapshot_content_digest(frozen_snapshot) != snapshot_digest:
                raise CommandError(
                    'Gap-fill snapshot content changed during publish; refusing to record it.'
                )
            meta, converted = artifacts.convert(delivery, frozen_snapshot, work)
            files = artifacts.package(delivery, meta, converted, output)
            if snapshot_content_digest(frozen_snapshot) != snapshot_digest:
                raise CommandError(
                    'Gap-fill snapshot content changed during publish; refusing to record it.'
                )
            if snapshot_content_digest(snapshot) != snapshot_digest:
                raise CommandError(
                    'Gap-fill snapshot content changed during publish; refusing to record it.'
                )
            snapshot_files = self._remember_files(frozen_snapshot)
            key = stage_immutable(
                delivery,
                'snapshot',
                frozen_snapshot,
                on_renamed=snapshot_files,
                on_prepublish=snapshot_files.prepublish,
            )
            if snapshot_content_digest(artifact_path(key)) != snapshot_digest:
                raise CommandError(
                    'Gap-fill snapshot content changed during publish; refusing to record it.'
                )
            output_files = self._remember_files(output)
            final_key = stage_immutable(
                delivery,
                f'attempt-{job.attempt}',
                output,
                on_renamed=output_files,
                on_prepublish=output_files.prepublish,
            )
            for name, fields in files:
                DeliveryFile.objects.create(
                    delivery=delivery,
                    attempt=job.attempt,
                    storage_key=f'{final_key}/{name}',
                    **fields,
                )
        delivery.captured_at = captured
        delivery.snapshot_key = key
        delivery.snapshot_expires_at = self.now + timedelta(
            seconds=int(getattr(settings, 'MZS_DELIVERY_SNAPSHOT_TTL_SECONDS', 604800))
        )
        delivery.save(update_fields=['captured_at', 'snapshot_key', 'snapshot_expires_at'])
        AccessAudit.objects.create(
            organization=self.org,
            actor=None,
            action=SNAPSHOT_DIGEST_ACTION,
            object_id=0,
            before=None,
            after={
                'delivery_id': str(delivery.pk),
                'snapshot_key': key,
                'digest': snapshot_digest,
            },
            access_version=0,
        )
        job.snapshot_status = 'available'
        job.save(update_fields=['snapshot_status'])
        audit(job, 'delivery.snapshot')
        audit(job, 'delivery.publish')
        job.phase = 'publish'
        job.result_ref = {'type': 'delivery', 'id': str(delivery.pk)}
        self.finish_job(job, when, captured + timedelta(minutes=2), State.SUCCEEDED, ItemState.SUCCEEDED)
