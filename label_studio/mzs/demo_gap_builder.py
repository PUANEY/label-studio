"""Idempotent, additive builder for the approved 8082 demo data-gap fill.

This builder never adopts or rewrites the existing demo ledger. It only adds the missing
projects, reviewer role, timeline corrections, terminal jobs and real delivery artifacts.
"""

import json
from datetime import timedelta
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
from mzs.delivery.storage import stage_immutable, staging
from mzs.demo_artifacts import remember_files
from mzs.demo_gap_corpus import GAP_CORPORA, GapCorpus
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

MODEL_NAME = '演示补齐｜离线规则样本'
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
TIMELINE_TASKS = {2: (14, 15), 4: (36, 37, 38, 39, 40, 41)}


def backdate(obj, when):
    fields = {field.name for field in obj._meta.concrete_fields}
    dates = {name: when for name in ('created_at', 'updated_at', 'date_joined') if name in fields}
    type(obj)._base_manager.filter(pk=obj.pk).update(**dates)
    for name, value in dates.items():
        setattr(obj, name, value)
    return obj


class DemoGapBuilder:
    def __init__(self, org):
        self.org = org
        self.now = timezone.now().replace(microsecond=0)
        self.members = {}
        self.artifact_keys = {}
        self.role_created = 0
        self.role_assigned = 0
        self.timeline_fixed = []

    def member(self, key):
        if key not in self.members:
            email = f'mzs-demo-1-{key}@example.invalid'
            self.members[key] = OrganizationMember.objects.select_related('user').get(
                organization=self.org,
                user__email__iexact=email,
                deleted_at__isnull=True,
                user__is_active=True,
            )
        return self.members[key]

    def build(self):
        role = self.ensure_reviewer_role()
        self.assign_reviewer(role)
        self.fix_timelines()
        model = self.ensure_model()
        created_projects = []
        skipped_projects = []
        for corpus in GAP_CORPORA:
            if Project.objects.filter(organization=self.org, title=corpus.title).exists():
                skipped_projects.append(corpus.title)
                continue
            before = set(self.artifact_keys)
            try:
                with transaction.atomic():
                    project = self.create_project(corpus, model)
                created_projects.append(project.pk)
            except Exception:
                new_keys = {k: v for k, v in self.artifact_keys.items() if k not in before}
                if new_keys:
                    from mzs.demo_artifacts import remove_artifacts

                    remove_artifacts(new_keys)
                raise
        return {
            'role_created': self.role_created,
            'role_assigned': self.role_assigned,
            'timeline_fixed': self.timeline_fixed,
            'created_projects': created_projects,
            'skipped_projects': skipped_projects,
            'artifact_keys': sorted(self.artifact_keys),
        }

    def ensure_reviewer_role(self):
        role, created = Role.objects.get_or_create(
            organization=self.org,
            key=REVIEWER_KEY,
            defaults={
                'name': REVIEWER_NAME,
                'description': REVIEWER_DESCRIPTION,
                'enabled': True,
                'system': False,
                'permission_codes': REVIEWER_CODES,
            },
        )
        if created:
            self.role_created = 1
        elif not role.system:
            changed = False
            for field, value in (
                ('name', REVIEWER_NAME),
                ('description', REVIEWER_DESCRIPTION),
                ('enabled', True),
                ('permission_codes', REVIEWER_CODES),
            ):
                if getattr(role, field) != value:
                    setattr(role, field, value)
                    changed = True
            if changed:
                role.version += 1
                role.save(update_fields=['name', 'description', 'enabled', 'permission_codes', 'version'])
        return role

    def assign_reviewer(self, role):
        access_version = OrganizationAccess.objects.select_for_update().get_or_create(organization=self.org)[0]
        changed = False
        for email in REVIEWER_EMAILS:
            member = (
                OrganizationMember.objects.select_related('user')
                .filter(organization=self.org, user__email__iexact=email, deleted_at__isnull=True, user__is_active=True)
                .first()
            )
            if member is None:
                continue
            access, _ = MemberAccess.objects.select_for_update().get_or_create(member=member)
            if access.roles.filter(pk=role.pk).exists():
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
                after={'role_ids': after_ids, 'source': 'demo_gap_fill'},
                access_version=access_version.version + 1,
            )
            self.role_assigned += 1
            changed = True
        if changed:
            access_version.version += 1
            access_version.save(update_fields=['version'])

    def fix_timelines(self):
        for project_id, task_ids in TIMELINE_TASKS.items():
            tasks = Task.objects.filter(project_id=project_id, pk__in=task_ids).order_by('pk')
            for task in tasks:
                times = list(
                    Prediction.objects.filter(task=task).values_list('updated_at', flat=True)
                )
                times += list(Annotation.objects.filter(task=task).values_list('updated_at', flat=True))
                times += list(AnnotationDraft.objects.filter(task=task).values_list('updated_at', flat=True))
                if not times:
                    continue
                latest = max(times)
                if task.updated_at > latest:
                    Task.objects.filter(pk=task.pk).update(updated_at=latest)
                    self.timeline_fixed.append(task.pk)

    def ensure_model(self):
        model, created = ModelEndpoint.objects.get_or_create(
            organization=self.org,
            name=MODEL_NAME,
            defaults={
                'endpoint': 'https://mzs-demo.invalid/gap-rules',
                'adapter': Adapter.LS_ML,
                'model_key': 'demo-gap-rules',
                'enabled': False,
                'capabilities': {'modalities': ['text'], 'control_types': ['choices'], 'modes': ['batch']},
                'health_status': Health.UNKNOWN,
            },
        )
        if created:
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
        for task in tasks:
            if task.pk in events:
                when, user = events[task.pk]
                Task.objects.filter(pk=task.pk).update(updated_at=when, updated_by=user)
            else:
                Task.objects.filter(pk=task.pk).update(updated_at=task.created_at)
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
            meta, converted = artifacts.convert(delivery, snapshot, work)
            files = artifacts.package(delivery, meta, converted, output)
            key = stage_immutable(
                delivery,
                'snapshot',
                snapshot,
                on_renamed=remember_files(self.artifact_keys, snapshot),
            )
            final_key = stage_immutable(
                delivery,
                f'attempt-{job.attempt}',
                output,
                on_renamed=remember_files(self.artifact_keys, output),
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
        job.snapshot_status = 'available'
        job.save(update_fields=['snapshot_status'])
        audit(job, 'delivery.snapshot')
        audit(job, 'delivery.publish')
        job.phase = 'publish'
        job.result_ref = {'type': 'delivery', 'id': str(delivery.pk)}
        self.finish_job(job, when, captured + timedelta(minutes=2), State.SUCCEEDED, ItemState.SUCCEEDED)
