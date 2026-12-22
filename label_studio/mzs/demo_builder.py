"""Build the demo with native project/annotation data and private delivery artifacts."""

import json
from datetime import timedelta
from pathlib import Path

from data_export.mixins import write_json_array
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import CommandError
from django.db.models.functions import Lower
from django.utils import timezone
from mzs.access.models import MemberAccess, Role
from mzs.delivery import artifacts
from mzs.delivery.formats import check_format
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.delivery.snapshot import SnapshotExport, freeze_ids
from mzs.delivery.storage import stage_immutable, staging
from mzs.demo_artifacts import remember_files
from mzs.demo_corpus import CORPORA
from mzs.jobs.models import DEMO_SOURCE, DispatchState, IdempotencyRecord, ItemState, JobAudit, Kind, State
from mzs.jobs.service import audit, submit, transition
from mzs.model_registry.compatibility import config_digest
from mzs.model_registry.models import Adapter, ModelEndpoint, ProjectModelBinding
from mzs.model_registry.outbound import allowed_origins
from mzs.model_registry.services import apply_probe, capabilities_digest, probe_of
from mzs.prelabel.client import mapping_version
from mzs.prelabel.media import task_input_revision
from mzs.prelabel.models import PrelabelOutput
from mzs.project_ops.models import PrelabelPolicy, ProjectProfile
from organizations.models import OrganizationMember
from projects.models import Project, ProjectMember
from tasks.models import Annotation, AnnotationDraft, Prediction, Task

DEMO_ORIGIN = 'https://mzs-demo.invalid'
DEMO_VERSION = 'offline-rules-1'
PEOPLE = (
    ('lin', '林知远', 'admin'),
    ('zhou', '周明玥', 'manager'),
    ('xu', '许文澜', 'manager'),
    ('chen', '陈思宁', 'annotator'),
    ('wu', '吴清禾', 'annotator'),
    ('tang', '唐予安', 'annotator'),
    ('gu', '顾亦然', 'annotator'),
    ('shen', '沈嘉言', 'annotator'),
)


def backdate(obj, when):
    fields = {field.name for field in obj._meta.concrete_fields}
    dates = {name: when for name in ('created_at', 'updated_at', 'date_joined') if name in fields}
    type(obj)._base_manager.filter(pk=obj.pk).update(**dates)
    for name, value in dates.items():
        setattr(obj, name, value)
    return obj


class DemoBuilder:
    def __init__(self, org, owned):
        self.org, self.owned = org, owned
        self.now = timezone.now().replace(microsecond=0)
        self.members = {}
        self.probes = {}

    def add(self, model, *, when=None, **fields):
        obj = self.owned.remember(model.objects.create(**fields))
        return backdate(obj, when) if when is not None else obj

    def build(self):
        self.create_members()
        models = self.create_models()
        for index, corpus in enumerate(CORPORA):
            project, tasks, binding = self.create_project(corpus, models[corpus.key], index)
            predictions = self.predict(corpus, project, tasks, binding)
            self.annotate(corpus, project, tasks, predictions)
            if corpus.key != 'clinic':
                annotated = tasks[: corpus.submitted]
                self.deliver(project, annotated, 'JSON', '正式标注归档', 2)
                self.deliver(project, annotated[: len(annotated) // 2], 'CSV', '抽样复核清单', 1)
            if corpus.key == 'support':
                self.probe_failure(project, tasks[-2:], models[corpus.key])
            elif corpus.key == 'clinic':
                self.cancel_preview(project, tasks[-3:])
        return self.counts()

    def create_members(self):
        roles = {role.key: role for role in Role.objects.filter(organization=self.org, system=True, enabled=True)}
        if not {'admin', 'manager', 'annotator'} <= roles.keys():
            raise CommandError('Enable the existing built-in MZS roles before seeding demo data.')
        users = get_user_model().objects
        emails = {key: f'mzs-demo-{self.org.pk}-{key}@example.invalid' for key, _, _ in PEOPLE}
        if users.annotate(email_lower=Lower('email')).filter(email_lower__in=emails.values()).exists():
            raise CommandError('An unowned demo email already exists; no accounts were adopted.')
        created = self.now - timedelta(days=16)
        for key, name, role in PEOPLE:
            user = self.owned.remember(users.create_user(emails[key], first_name=name, active_organization=self.org))
            backdate(user, created)
            # The native User signal creates a legacy API token even for unusable passwords.
            # Do not leave a second way to authenticate these roster-only identities.
            token = user.get_token()
            if token is not None:
                token.delete()
            member = self.add(OrganizationMember, when=created, organization=self.org, user=user)
            access = self.add(MemberAccess, member=member, display_name=name)
            access.roles.add(roles[role])
            self.owned.remember(access.roles.through.objects.get(memberaccess=access, role=roles[role]))
            self.members[key] = member

    def create_models(self):
        if DEMO_ORIGIN in allowed_origins():
            raise CommandError('The reserved offline demo origin must not be in the outbound allowlist.')
        records = {}
        specs = (
            ('support', '客服意图分类 · 离线规则样本', 'choices', 'probe'),
            ('contracts', '采购合同要素抽取 · 离线规则样本', 'labels', 'stale'),
            ('clinic', '门诊咨询分流 · 离线规则样本', 'choices', 'unknown'),
            ('baseline', '客服关键词基线 · 已停用', 'choices', 'disabled'),
        )
        for key, name, control, state in specs:
            model = self.add(
                ModelEndpoint,
                when=self.now - timedelta(days=14),
                organization=self.org,
                name=name,
                endpoint=f'{DEMO_ORIGIN}/{key}',
                adapter=Adapter.LS_ML,
                model_key=f'demo-{key}',
                enabled=state != 'disabled',
                capabilities={'modalities': ['text'], 'control_types': [control], 'modes': ['batch']},
            )
            if state in ('probe', 'stale'):
                # Real probe of the configuration: the configured outbound policy denies this reserved
                # address before HTTP. Persist the actual negative observation, never an invented success.
                probe = probe_of(model)
                check = self.owned.remember(apply_probe(model, probe))
                self.probes[key] = (probe.code, check)
                if state == 'stale':
                    model.endpoint += '/revision-2'
                    model.endpoint_revision += 1
                    model.version += 1
                    model.save(update_fields=['endpoint', 'endpoint_revision', 'version', 'updated_at'])
            records[key] = model
        return records

    def create_project(self, corpus, model, index):
        actor_keys = ('zhou', 'xu', 'zhou')
        team_keys = (('zhou', 'chen', 'wu', 'gu'), ('xu', 'tang', 'shen', 'gu'), ('zhou', 'wu', 'shen'))
        born = self.now - timedelta(days=12 - index * 2)
        project = Project(
            organization=self.org,
            title=corpus.title,
            color=corpus.color,
            description=f'【演示】{corpus.description}',
            created_by=self.members[actor_keys[index]].user,
            label_config=corpus.xml(),
            is_draft=False,
            is_published=True,
        )
        project.save(recalc=False)
        self.owned.remember(backdate(project, born))
        for key in team_keys[index]:
            self.add(ProjectMember, when=born, project=project, user=self.members[key].user)
        self.add(
            ProjectProfile,
            project=project,
            started_at=born + timedelta(days=3) if corpus.submitted else None,
            last_activity_at=born + timedelta(days=3) if corpus.submitted else born + timedelta(days=1),
        )
        self.add(PrelabelPolicy, project=project, enabled=False, auto_accept=False)
        binding = self.add(
            ProjectModelBinding,
            when=born,
            project=project,
            organization=self.org,
            model_endpoint=model,
            label_map={label: label for label in corpus.labels},
            config_digest=config_digest(project.label_config),
            validated_endpoint_revision=1,
            model_version=DEMO_VERSION,
            requires_revalidation=True,
            capabilities_digest=capabilities_digest(model.capabilities),
        )
        tasks = [
            self.add(
                Task,
                when=born + timedelta(days=1 + i % 2, minutes=i * 7),
                project=project,
                data={'text': sample.text},
                meta={'demo_case': f'{corpus.key.upper()}-{i + 1:03d}'},
                inner_id=i + 1,
                overlap=1,
            )
            for i, sample in enumerate(corpus.samples)
        ]
        self.owned.remember_related(
            project, {'projects.ProjectSummary', 'projects.ProjectOnboarding', 'fsm.ProjectState'}
        )
        for task in tasks:
            self.owned.remember_related(task, {'fsm.TaskState'})
        return project, tasks, binding

    def start_job(self, member, project, kind, title, key, tasks, **config):
        job = self.owned.remember(
            submit(
                member=member,
                project=project,
                kind=kind,
                title=title,
                key=f'mzs-demo:{key}',
                items={task.pk: task_input_revision(task) for task in tasks},
                source=DEMO_SOURCE,
                config={'offline_demo': True, **config},
            )
        )
        self.owned.remember(IdempotencyRecord.objects.get(job=job))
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
        for i, row in enumerate(audit_rows):
            at = begin + (end - begin) * i / (len(audit_rows) - 1)
            JobAudit.objects.filter(pk=row.pk).update(created_at=at)
            self.owned.remember(row)
        for row in job.outbox.all():
            assert row.dispatch_status == DispatchState.CLOSED
            row.next_attempt_at = begin
            row.save(update_fields=['next_attempt_at'])
            self.owned.remember(row)
        for item in job.items.all():
            self.owned.remember(item)

    def predict(self, corpus, project, tasks, binding):
        indexes = tuple(range(7)) + (12, 13) if corpus.key == 'support' else range(corpus.predicted)
        selected = [tasks[i] for i in indexes]
        start = max(task.created_at for task in selected) + timedelta(hours=3)
        end = start + timedelta(minutes=4)
        job = self.start_job(
            self.members['zhou'],
            project,
            Kind.PRELABEL,
            '离线样本生成｜' + project.title,
            corpus.key,
            selected,
            binding=project.pk,
        )
        transition(job, State.RUNNING, 'demo.generate')
        job.phase = 'offline_generate'
        items = {item.task_id: item for item in job.items.all()}
        predictions = {}
        for i in indexes:
            task = tasks[i]
            prediction = self.add(
                Prediction,
                project=project,
                task=task,
                when=end,
                result=corpus.result(corpus.samples[i], prediction=True),
                model_version=DEMO_VERSION,
            )
            item = items[task.pk]
            self.add(
                PrelabelOutput,
                when=end,
                project=project,
                task=task,
                model_endpoint_id=binding.model_endpoint_id,
                prediction=prediction,
                job_item=item,
                binding_version=binding.version,
                model_version=DEMO_VERSION,
                config_digest=binding.config_digest,
                mapping_version=mapping_version(binding.label_map),
                input_revision=task_input_revision(task),
            )
            item.result_ref = {'type': 'task', 'id': task.pk}
            item.save(update_fields=['result_ref'])
            predictions[task.pk] = prediction
        job.result_ref = {'type': 'project', 'id': project.pk}
        self.finish_job(job, start, end, State.SUCCEEDED, ItemState.SUCCEEDED)
        return predictions

    def annotate(self, corpus, project, tasks, predictions):
        if not corpus.submitted:
            return
        reviewers = ('chen', 'wu', 'gu') if corpus.key == 'support' else ('tang', 'shen', 'gu')
        start = project.created_at + timedelta(days=3, hours=2)
        for i, task in enumerate(tasks[: corpus.submitted + (4 if corpus.key == 'support' else 0)]):
            when = start + timedelta(minutes=i * 13)
            user = self.members[reviewers[i % len(reviewers)]].user
            result = corpus.result(corpus.samples[i])
            if i >= corpus.submitted + 2:
                draft = self.add(AnnotationDraft, when=when, task=task, user=user, result=result, lead_time=38 + i)
                self.owned.remember_related(draft, {'fsm.AnnotationDraftState'})
            else:
                skipped = i >= corpus.submitted
                prediction = predictions.get(task.pk)
                annotation = self.add(
                    Annotation,
                    when=when,
                    task=task,
                    project=project,
                    completed_by=user,
                    updated_by=user,
                    lead_time=32 + i * 3,
                    result=[] if skipped else result,
                    was_cancelled=skipped,
                    parent_prediction=prediction,
                    prediction={'result': prediction.result, 'model_version': prediction.model_version}
                    if prediction
                    else {},
                )
                self.owned.remember_related(annotation, {'fsm.AnnotationState'})
                Task.objects.filter(pk=task.pk).update(updated_at=when, updated_by=user)
        ProjectProfile.objects.filter(project=project).update(last_activity_at=when)

    def deliver(self, project, tasks, file_format, label, days_ago):
        when = self.now - timedelta(days=days_ago)
        ids = [task.pk for task in tasks]
        scope = {'type': 'selected', 'task_ids': ids}
        if freeze_ids(project.pk, scope) != sorted(ids):
            raise CommandError('Demo deliverable contains a task without a formal annotation.')
        check_format(project.label_config, file_format, False)
        member = self.members['xu'] if file_format == 'CSV' else self.members['zhou']
        title = f'{project.title}｜{label}'
        job = self.start_job(
            member, project, Kind.DELIVERY, title, f'{project.pk}-{file_format}', tasks, format=file_format
        )
        transition(job, State.RUNNING, 'demo.export')
        delivery = self.add(
            Delivery,
            when=when,
            org=self.org,
            project_id=project.pk,
            job=job,
            created_by=member.user,
            name=title,
            format=file_format,
            task_count=len(tasks),
            selection=scope,
            include_media=False,
        )
        captured = when + timedelta(minutes=1)
        with staging() as directory:
            work = Path(directory)
            snapshot, output = work / 'snapshot', work / 'artifacts'
            snapshot.mkdir()
            output.mkdir()
            meta = {'captured_at': captured.isoformat(), 'xml': project.label_config, 'media': {}, 'data_key': None}
            (snapshot / 'snapshot.json').write_text(json.dumps(meta, ensure_ascii=False), encoding='utf-8')
            rows = list(
                SnapshotExport(project).get_export_data(
                    task_filter_options={'task_ids': ids, 'only_with_annotations': True},
                    serialization_options={'include_annotation_history': False},
                )
            )
            if {row['id'] for row in rows} != set(ids) or len(rows) != len(ids):
                raise CommandError('Demo snapshot did not contain the frozen task selection.')
            # Keep viewed predictions on the review record, not in the formal delivery snapshot.
            for row in rows:
                for annotation in row['annotations']:
                    annotation.pop('prediction', None)
            with (snapshot / 'tasks.json').open('wb') as out:
                write_json_array(iter(rows), out)
            meta, converted = artifacts.convert(delivery, snapshot, work)
            files = artifacts.package(delivery, meta, converted, output)
            key = stage_immutable(
                delivery, 'snapshot', snapshot, on_renamed=remember_files(self.owned.artifact_keys, snapshot)
            )
            final_key = stage_immutable(
                delivery, f'attempt-{job.attempt}', output, on_renamed=remember_files(self.owned.artifact_keys, output)
            )
            for name, fields in files:
                self.add(
                    DeliveryFile, delivery=delivery, attempt=job.attempt, storage_key=f'{final_key}/{name}', **fields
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

    def probe_failure(self, project, tasks, model):
        reason, check = self.probes['support']
        job = self.start_job(
            self.members['zhou'],
            project,
            Kind.PRELABEL,
            '预标注未启动｜推理地址未获准',
            'probe-rejected',
            tasks,
            model_endpoint_id=model.pk,
            model_check_id=str(check.pk),
        )
        self.finish_job(job, check.finished_at, timezone.now(), State.FAILED, ItemState.FAILED, reason=reason)

    def cancel_preview(self, project, tasks):
        job = self.start_job(
            self.members['zhou'], project, Kind.PRELABEL, '门诊咨询试标批次｜取消发送', 'canceled-trial', tasks
        )
        self.finish_job(
            job,
            self.now - timedelta(minutes=12),
            self.now - timedelta(minutes=11),
            State.CANCELED,
            ItemState.CANCELED,
            reason='CANCELED_BY_REQUEST',
        )

    def counts(self):
        return {
            name: len(self.owned.rows.get(key, []))
            for name, key in {
                'users': 'users.User',
                'members': 'organizations.OrganizationMember',
                'projects': 'projects.Project',
                'project_members': 'projects.ProjectMember',
                'tasks': 'tasks.Task',
                'models': 'mzs.ModelEndpoint',
                'model_checks': 'mzs.ModelCheck',
                'bindings': 'mzs.ProjectModelBinding',
                'predictions': 'tasks.Prediction',
                'prelabel_outputs': 'mzs.PrelabelOutput',
                'annotations': 'tasks.Annotation',
                'drafts': 'tasks.AnnotationDraft',
                'deliveries': 'mzs.Delivery',
                'delivery_files': 'mzs.DeliveryFile',
                'jobs': 'mzs.Job',
                'job_items': 'mzs.JobItem',
                'job_audits': 'mzs.JobAudit',
                'outbox': 'mzs.JobOutbox',
            }.items()
        }
