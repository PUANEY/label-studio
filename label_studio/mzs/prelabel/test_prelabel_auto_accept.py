"""B4 automatic acceptance: off by default, explicit capability, human precedence, attribution, idempotency.

The PostgreSQL interleavings (``next``/enter, draft, submit, maintenance, cancel ↔ auto-accept) live in
``test_prelabel_auto_accept_pg.py``; everything here is deterministic on any database.
"""

import base64
import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from mzs.access.models import MemberAccess, Role
from mzs.access.services import seed_organization
from mzs.jobs.models import Job
from mzs.jobs.worker import execute
from mzs.model_registry.models import ProjectModelBinding
from mzs.model_registry.services import capabilities_digest, config_digest
from mzs.prelabel import handler, media
from mzs.prelabel.media import input_revision
from mzs.prelabel.models import PrelabelAnnotationAuthor, PrelabelOutput

# Shared fixtures and helpers of the B4 prelabel suite (pytest discovers the imported fixtures).
from mzs.prelabel.test_prelabel import (  # noqa: F401
    BASE,
    CAPABILITIES,
    PNG,
    actor,
    bound_project,
    inference,
    region,
    run,
    submit,
)
from mzs.prelabel.test_prelabel import image_task as uploaded_image_task
from mzs.project_ops.models import PrelabelPolicy, ProjectProfile
from organizations.models import Organization, OrganizationMember
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from tasks.models import Annotation, AnnotationDraft, Prediction, Task, TaskLock

pytestmark = pytest.mark.django_db


@pytest.fixture
def image_task(monkeypatch):
    """Test-only store whose allocated references can never be overwritten."""
    versions = {}
    resolve = media._resolve_image

    def resolve_version(project, reference):
        if not isinstance(reference, str) or not reference.startswith('/test/immutable/'):
            return resolve(project, reference)
        try:
            version, raw = versions[project.pk, reference]
        except KeyError as exc:
            raise media.InputError('UNSUPPORTED_INPUT') from exc
        return media.ResolvedImage(media._encode(raw), immutable_version=version)

    def create(project, user, *, name='a.png', raw=PNG):
        generation = len(versions) + 1
        reference = f'/test/immutable/{project.pk}/{generation}/{name}'
        key = (project.pk, reference)
        assert key not in versions
        versions[key] = (f'test-generation-{generation}', raw)
        return Task.objects.create(project=project, data={'image': reference})

    monkeypatch.setattr(media, '_resolve_image', resolve_version)
    return create


def accepting(org, user, **policy):
    """A bound project whose policy accepts predictions scored at or above 0.8."""
    project = bound_project(org, user, title=policy.pop('title', 'Detection'), trigger=policy.pop('trigger', 'manual'))
    PrelabelPolicy.objects.filter(project=project).update(auto_accept=True, accept_threshold=0.8, **policy)
    return project


def annotator(org, email='annotator@example.test'):
    user = get_user_model().objects.create_user(email=email, active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='annotator'))
    client = APIClient()
    client.force_authenticate(user)
    return user, client


def retry(client, job, key):
    response = client.post(
        f'{BASE}/jobs/{job.pk}/actions',
        {'action': 'retry'},
        format='json',
        HTTP_IF_MATCH=f'"{job.version}"',
        HTTP_IDEMPOTENCY_KEY=key,
    )
    assert response.status_code == 202, response.content


def test_auto_accept_needs_policy_score_and_an_untouched_task(actor, inference, image_task):
    org, user, member, client, _ = actor
    project = accepting(org, user)
    high = image_task(project, user, name='high.png')
    low = image_task(project, user, name='low.png')
    scoreless = image_task(project, user, name='scoreless.png')
    locked = image_task(project, user, name='locked.png')
    drafting = image_task(project, user, name='drafting.png')
    annotated = image_task(project, user, name='annotated.png')
    skipped = image_task(project, user, name='skipped.png')
    inference.scores = {low.pk: 0.5, scoreless.pk: None}
    human, _ = annotator(org)
    TaskLock.objects.create(task=locked, user=human, expire_at=timezone.now() + timedelta(hours=1))
    AnnotationDraft.objects.create(task=drafting, user=human, result=[])
    Annotation.objects.create(task=annotated, project=project, completed_by=human, result=[region()])
    Annotation.objects.create(task=skipped, project=project, completed_by=human, result=[], was_cancelled=True)

    job = run(Job.objects.get(pk=submit(client, project, {'scope': 'all', 'policy_version': 1}).json()['id']))
    assert job.state == 'succeeded', job.error_code
    assert Prediction.objects.filter(project=project).count() == 7, 'every task keeps its prediction'
    outputs = {output.task_id: output for output in PrelabelOutput.objects.filter(project=project)}
    assert {task_id for task_id, output in outputs.items() if output.annotation_id is not None} == {high.pk}, (
        'only the high-scoring task nobody touched is accepted'
    )
    untouched = [low, scoreless, locked, drafting]
    assert not Annotation.objects.filter(task_id__in=[task.pk for task in untouched]).exists()
    assert Annotation.objects.filter(task=annotated).count() == 1, 'the human annotation is left alone'
    skipped_annotation = Annotation.objects.get(task=skipped)
    assert skipped_annotation.was_cancelled, 'a skip is a human decision too: no annotation is added'
    assert not Task.objects.filter(pk__in=[task.pk for task in untouched]).exclude(is_labeled=False).exists()

    annotation = Annotation.objects.get(task=high)
    assert annotation.result == outputs[high.pk].prediction.result
    assert annotation.parent_prediction_id == outputs[high.pk].prediction_id
    assert annotation.was_cancelled is False and annotation.ground_truth is False

    # attribution: a dedicated machine identity, never the actor or a worker
    service = annotation.completed_by
    assert service.email == f'ai-prelabel+{org.pk}@mzs.invalid'
    assert service.pk not in (user.pk, human.pk, member.pk)
    assert not OrganizationMember.objects.filter(user=service).exists()
    assert not service.is_active and not service.has_usable_password()
    assert not Token.objects.filter(user=service).exists()
    assert PrelabelAnnotationAuthor.objects.get(organization=org).user_id == service.pk
    assert handler.service_identity(org.pk).pk == service.pk, 'the identity is stable per organization'
    provenance = annotation.prediction
    assert provenance['result'] == annotation.result and provenance['score'] == 0.9
    assert provenance['mzs'] == {
        'source': 'auto_accept',
        'job_id': str(job.pk),
        'job_item_id': job.items.get(task_id=high.pk).pk,
        'model_endpoint_id': outputs[high.pk].model_endpoint_id,
        'binding_version': outputs[high.pk].binding_version,
        'model_version': '1.0.0',
        'mapping_version': outputs[high.pk].mapping_version,
        'config_digest': outputs[high.pk].config_digest,
        'input_revision': outputs[high.pk].input_revision,
        'input_versions': {'image': 'test-generation-1'},
        'accept_threshold': 0.8,
    }

    # the annotation counts through the native rules, and the native task API still serves the task
    high.refresh_from_db()
    assert (high.is_labeled, high.total_annotations, high.cancelled_annotations) == (True, 1, 0)
    project.update_tasks_counters_and_is_labeled([high.pk], run_sync=True)
    assert Task.objects.get(pk=high.pk).is_labeled is True, 'the bulk recount agrees'
    response = client.get(f'/api/tasks/{high.pk}/')
    assert response.status_code == 200, response.content
    listed = response.json()['annotations']
    assert [item['id'] for item in listed] == [annotation.id]
    assert listed[0]['completed_by']['id'] == service.pk, 'the native API attributes it to the machine identity'


@pytest.mark.parametrize('defect', ['missing_score', 'low_score', 'filtered_score', 'required_control', 'truncated'])
def test_incomplete_or_low_confidence_output_is_prediction_only(actor, inference, monkeypatch, image_task, defect):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    if defect == 'required_control':
        project.label_config = project.label_config.replace(
            '</View>', '<TextArea name="notes" toName="image" required="true"/></View>'
        )
        project.save(update_fields=['label_config'])
        ProjectModelBinding.objects.filter(project=project).update(config_digest=config_digest(project.label_config))
    task = image_task(project, user)
    predict = handler.predict

    def defective_prediction(*args, **kwargs):
        payload = predict(*args, **kwargs)
        item = payload['items'][0]
        if defect == 'truncated':
            item['warnings'] = ['RESULTS_TRUNCATED']
        elif defect != 'required_control':
            extra = region(score=0.1 if defect == 'filtered_score' else 0.6)
            extra['id'] = 'additional'
            if defect == 'missing_score':
                extra.pop('score')
            item['result'].append(extra)
        return payload

    monkeypatch.setattr(handler, 'predict', defective_prediction)
    job = Job.objects.get(pk=submit(client, project, {'scope': 'all', 'policy_version': 1}).json()['id'])
    job = run(job)
    assert job.state == 'succeeded', job.error_code
    prediction = Prediction.objects.get(task=task)
    assert len(prediction.result) == (2 if defect in ('missing_score', 'low_score') else 1)
    assert not Annotation.objects.filter(task=task).exists()
    assert inference.calls[0]['options']['min_score'] == 0.0


@pytest.mark.parametrize(
    ('attrs', 'second_choice', 'accepted'),
    [
        ('perRegion="true"', False, False),
        ('perRegion="true"', True, True),
        ('perRegion="true" visibleWhen="region-selected" whenTagName="bboxes" whenLabelValue="red"', False, True),
        ('perRegion="true" visibleWhen="region-selected" whenTagName="bboxes" whenLabelValue="green"', False, False),
        ('perItem="true"', False, False),
    ],
    ids=['missing-second', 'complete', 'second-hidden', 'second-visible', 'unsupported'],
)
def test_required_choices_are_checked_per_applicable_region(
    actor, inference, monkeypatch, image_task, attrs, second_choice, accepted
):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    project.label_config = project.label_config.replace(
        '</View>',
        f'<Choices name="detail" toName="image" required="true" {attrs}><Choice value="reviewed"/></Choices></View>',
    )
    project.save(update_fields=['label_config'])
    binding = ProjectModelBinding.objects.get(project=project)
    capabilities = {**CAPABILITIES, 'control_types': ['RectangleLabels', 'Choices']}
    type(binding.model_endpoint).objects.filter(pk=binding.model_endpoint_id).update(capabilities=capabilities)
    ProjectModelBinding.objects.filter(pk=binding.pk).update(
        config_digest=config_digest(project.label_config), capabilities_digest=capabilities_digest(capabilities)
    )
    task = image_task(project, user)
    predict = handler.predict

    def two_boxes(*args, **kwargs):
        payload = predict(*args, **kwargs)
        result = payload['items'][0]['result']
        result.append({**region('green'), 'id': 'second'})
        for box in result[: 2 if second_choice else 1]:
            result.append(
                {
                    'id': box['id'],
                    'from_name': 'detail',
                    'to_name': 'image',
                    'type': 'choices',
                    'value': {'choices': ['reviewed']},
                    'score': 0.9,
                }
            )
        return payload

    monkeypatch.setattr(handler, 'predict', two_boxes)
    job = run(Job.objects.get(pk=submit(client, project).json()['id']))
    assert job.state == 'succeeded', job.error_code
    assert len(Prediction.objects.get(task=task).result) == (4 if second_choice else 3)
    assert Annotation.objects.filter(task=task).exists() == accepted


@pytest.fixture(params=['upload', 'local-files'])
def mutable_image(actor, settings, tmp_path, request):
    from io_storages.localfiles.models import LocalFilesImportStorage

    def create(project, user):
        if request.param == 'upload':
            task = uploaded_image_task(project, user)
            return task, Path(settings.MEDIA_ROOT) / urlsplit(task.data['image']).path.removeprefix('/data/')
        root = tmp_path / 'local-files'
        root.mkdir()
        settings.LOCAL_FILES_SERVING_ENABLED = True
        settings.LOCAL_FILES_DOCUMENT_ROOT = str(root)
        LocalFilesImportStorage.objects.create(project=project, path=str(root))
        media_path = root / 'local.png'
        media_path.write_bytes(PNG)
        return Task.objects.create(project=project, data={'image': '/data/local-files/?d=local.png'}), media_path

    return create


@pytest.mark.parametrize('change', ['replaced', 'same-bytes', 'unreadable'])
def test_auto_accept_rechecks_the_bytes_sent_to_inference(
    actor, inference, monkeypatch, mutable_image, change, request
):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task, media_path = mutable_image(project, user)
    original_data = task.data.copy()
    infer = handler._infer

    def change_after_inference(*args, **kwargs):
        result = infer(*args, **kwargs)
        assert base64.b64decode(inference.calls[0]['items'][0]['inputs']['image']['data_base64']) == PNG
        if change == 'unreadable':
            media_path.unlink()
        else:
            info = media_path.stat()
            replacement = media_path.with_suffix('.new')
            replacement.write_bytes(PNG[:-1] + b'\x00' if change == 'replaced' else PNG)
            assert replacement.stat().st_size == info.st_size
            os.utime(replacement, ns=(info.st_atime_ns, info.st_mtime_ns))
            replacement.replace(media_path)
        return result

    monkeypatch.setattr(handler, '_infer', change_after_inference)
    job = run(Job.objects.get(pk=submit(client, project).json()['id']))
    task.refresh_from_db()
    assert task.data == original_data
    item = job.items.get(task_id=task.pk)
    if change == 'replaced':
        assert item.terminal_reason == 'INPUT_CHANGED'
        assert not Prediction.objects.filter(task=task).exists()
    else:
        assert job.state == 'succeeded', job.error_code
        output = PrelabelOutput.objects.get(task=task)
        assert output.input_revision == input_revision(task, inference.calls[0]['items'][0]['inputs'])
    if request.node.callspec.params['mutable_image'] == 'upload' and change == 'same-bytes':
        # FileUpload rows are pinned by row identity and content; identical bytes stay safe to accept.
        assert Annotation.objects.filter(task=task).exists()
    else:
        assert not Annotation.objects.filter(task=task).exists()


def test_mutable_media_replaced_after_recheck_never_becomes_annotation(actor, inference, monkeypatch, mutable_image):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task, media_path = mutable_image(project, user)
    original_data = task.data.copy()
    store = handler._store
    replacements = []

    def replace_at_store(*args, **kwargs):
        assert media_path.read_bytes() == PNG
        replacement = media_path.with_suffix('.new')
        replacement.write_bytes(PNG + b'updated')
        replacement.replace(media_path)
        replacements.append(media_path.read_bytes())
        return store(*args, **kwargs)

    monkeypatch.setattr(handler, '_store', replace_at_store)
    job = run(Job.objects.get(pk=submit(client, project).json()['id']))
    assert job.state == 'succeeded', job.error_code
    assert replacements == [PNG + b'updated']
    assert base64.b64decode(inference.calls[0]['items'][0]['inputs']['image']['data_base64']) == PNG
    task.refresh_from_db()
    assert task.data == original_data
    assert PrelabelOutput.objects.get(task=task).annotation_id is None
    assert not Annotation.objects.filter(task=task).exists()


@pytest.mark.parametrize('phase', ['inference', 'publication', 'version-changed'])
def test_auto_accept_requires_the_same_pinned_version_at_both_reads(actor, inference, monkeypatch, image_task, phase):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    resolve = media._resolve_image
    seen = []

    def resolve_media(project, reference):
        image = resolve(project, reference)
        seen.append(image.payload)
        if (phase == 'inference' and len(seen) == 1) or (phase == 'publication' and len(seen) == 2):
            return media.ResolvedImage(image.payload)
        if phase == 'version-changed' and len(seen) == 2:
            return media.ResolvedImage(image.payload, immutable_version='other-generation')
        return image

    monkeypatch.setattr(media, '_resolve_image', resolve_media)
    job = run(Job.objects.get(pk=submit(client, project).json()['id']))
    assert len(seen) == 2 and seen[0] == seen[1]
    assert not Annotation.objects.filter(task=task).exists()
    if phase == 'version-changed':
        assert job.items.get(task_id=task.pk).terminal_reason == 'INPUT_CHANGED'
        assert not Prediction.objects.filter(task=task).exists()
    else:
        assert job.state == 'succeeded', job.error_code
        assert PrelabelOutput.objects.get(task=task).annotation_id is None


@pytest.mark.parametrize('legacy_active', [True, False])
def test_auto_accept_does_not_claim_an_unverified_legacy_account(actor, inference, image_task, legacy_active):
    org, user, _, client, _ = actor
    legacy = get_user_model().objects.create_user(email=f'ai-prelabel+{org.pk}@mzs.invalid', is_active=legacy_active)
    project = accepting(org, user)
    tasks = [image_task(project, user, name=f'{index}.png') for index in range(2)]
    job = run(Job.objects.get(pk=submit(client, project).json()['id']))
    assert job.state == 'succeeded', job.error_code
    authors = set(Annotation.objects.filter(task__in=tasks).values_list('completed_by_id', flat=True))
    assert len(authors) == 1 and legacy.pk not in authors
    service = get_user_model().objects.get(pk=authors.pop())
    assert not service.is_active and not service.has_usable_password()
    assert handler.service_identity(org.pk).pk == service.pk
    legacy.refresh_from_db()
    assert legacy.is_active == legacy_active


@pytest.mark.parametrize('defect', ['member', 'token', 'wrong-organization'])
def test_auto_accept_rechecks_the_bound_author(actor, inference, image_task, defect):
    org, user, _, client, _ = actor
    service = handler.service_identity(org.pk)
    if defect == 'member':
        another_org = Organization.objects.create(title='Another organization')
        OrganizationMember.objects.create(organization=another_org, user=service)
    elif defect == 'token':
        Token.objects.create(user=service)
    else:
        get_user_model().objects.filter(pk=service.pk).update(email=f'ai-prelabel+{org.pk + 1}@mzs.invalid')
    project = accepting(org, user)
    task = image_task(project, user)
    job = run(Job.objects.get(pk=submit(client, project).json()['id']))
    assert job.state == 'succeeded', job.error_code
    assert Prediction.objects.filter(task=task).exists()
    assert not Annotation.objects.filter(task=task).exists()
    assert PrelabelAnnotationAuthor.objects.get(organization=org).user_id == service.pk


def test_auto_accept_requires_the_actor_to_hold_the_explicit_capability(actor, inference, image_task):
    org, user, _, client, access = actor
    project = accepting(org, user)
    task = image_task(project, user)
    # Managers run and manage prelabeling but are not granted automatic acceptance.
    access.roles.set([Role.objects.get(organization=org, key='manager')])
    job = run(Job.objects.get(pk=submit(client, project).json()['id']))
    assert job.state == 'succeeded', job.error_code
    assert Prediction.objects.filter(task=task).count() == 1 and not Annotation.objects.exists()
    access.roles.add(Role.objects.get(organization=org, key='admin'))
    job = run(
        Job.objects.get(
            pk=submit(client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key='granted').json()[
                'id'
            ]
        )
    )
    assert job.state == 'succeeded', job.error_code
    accepted = Annotation.objects.get(task=task)
    assert accepted.completed_by.email == f'ai-prelabel+{org.pk}@mzs.invalid'
    assert accepted.prediction['mzs']['job_id'] == str(job.pk)

    # each organization labels machine work with its own identity
    other = Organization.objects.create(title='Other tenant')
    other_user = get_user_model().objects.create_user(email='other@example.test', active_organization=other)
    other_member = OrganizationMember.objects.create(organization=other, user=other_user)
    seed_organization(other.pk)
    MemberAccess.objects.get_or_create(member=other_member)[0].roles.add(
        Role.objects.get(organization=other, key='admin')
    )
    other_project = accepting(other, other_user, title='Other detection')
    other_task = image_task(other_project, other_user)
    other_client = APIClient()
    other_client.force_authenticate(other_user)
    other_job = run(Job.objects.get(pk=submit(other_client, other_project).json()['id']))
    assert other_job.state == 'succeeded', other_job.error_code
    other_service = Annotation.objects.get(task=other_task).completed_by
    assert (
        other_service.email == f'ai-prelabel+{other.pk}@mzs.invalid' and other_service.pk != accepted.completed_by_id
    )


def test_on_open_never_accepts_and_humans_keep_working_after_an_acceptance(actor, inference, image_task):
    org, user, _, client, _ = actor
    project = accepting(org, user, trigger='on_open')
    opened = image_task(project, user, name='opened.png')
    root = f'{BASE}/projects/{project.pk}/tasks/{opened.pk}/prelabels'
    opened_job = run(
        Job.objects.get(
            pk=client.post(root, {'reason': 'on_open'}, format='json', HTTP_IDEMPOTENCY_KEY='open').json()['id']
        )
    )
    assert opened_job.state == 'succeeded', opened_job.error_code
    assert Prediction.objects.filter(task=opened).count() == 1 and not Annotation.objects.exists(), (
        'the actor of an on_open job is the annotator the editor just opened the task for'
    )
    manual = client.post(root, {'reason': 'manual'}, format='json', HTTP_IDEMPOTENCY_KEY='ai')
    assert manual.status_code == 202, manual.content
    job = run(Job.objects.get(pk=manual.json()['id']))
    assert job.state == 'succeeded' and Annotation.objects.filter(task=opened).count() == 1
    accepted = Annotation.objects.get(task=opened)

    # a human who submits afterwards succeeds; their result stays theirs and the machine one stays distinct
    human, human_client = annotator(org)
    submitted = human_client.post(
        f'/api/tasks/{opened.pk}/annotations', {'result': [region('blue')], 'task': opened.pk}, format='json'
    )
    assert submitted.status_code == 201, submitted.content
    assert Annotation.objects.filter(task=opened, completed_by=human).count() == 1
    accepted.refresh_from_db()
    assert accepted.completed_by.email.startswith('ai-prelabel+') and accepted.result[0]['value'][
        'rectanglelabels'
    ] == ['red']

    # an expired lock and a removed draft are no human presence
    stale = image_task(project, user, name='stale.png')
    TaskLock.objects.create(task=stale, user=human, expire_at=timezone.now() - timedelta(minutes=1))
    removed = image_task(project, user, name='removed.png')
    AnnotationDraft.objects.create(task=removed, user=human, result=[]).delete()
    job = run(
        Job.objects.get(pk=submit(client, project, {'scope': 'all', 'policy_version': 1}, key='stale').json()['id'])
    )
    assert job.state == 'succeeded', job.error_code
    assert Annotation.objects.filter(task_id__in=[stale.pk, removed.pk]).count() == 2
    assert {output.task_id for output in PrelabelOutput.objects.filter(project=project, annotation__isnull=False)} == {
        opened.pk,
        stale.pk,
        removed.pk,
    }


def test_redelivery_and_overwrite_never_duplicate_or_rewrite_annotations(actor, inference, image_task):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    job = run(Job.objects.get(pk=submit(client, project).json()['id']))
    annotation = Annotation.objects.get(task=task)
    first = PrelabelOutput.objects.get(task=task)
    assert first.annotation_id == annotation.id

    # a redelivery of the finished job finds nothing pending and writes nothing
    execute(str(job.pk), job.generation, job.deployment_epoch)
    annotation.refresh_from_db()
    assert (
        Annotation.objects.count() == 1 and PrelabelOutput.objects.get(task=task).prediction_id == first.prediction_id
    )

    # a later run replaces the prediction pointer only: the accepted annotation is history now
    inference.label = 'green'
    job = run(
        Job.objects.get(
            pk=submit(
                client, project, {'scope': 'all', 'overwrite': True, 'policy_version': 1}, key='overwrite'
            ).json()['id']
        )
    )
    assert job.state == 'succeeded', job.error_code
    output = PrelabelOutput.objects.get(task=task)
    assert output.annotation_id is None, 'a task that already has an annotation is never accepted twice'
    assert output.prediction.result[0]['value']['rectanglelabels'] == ['green']
    assert Annotation.objects.count() == 1
    annotation.refresh_from_db()
    assert (
        annotation.result[0]['value']['rectanglelabels'] == ['red']
        and annotation.parent_prediction_id == first.prediction_id
    )
    assert Prediction.objects.filter(task=task).count() == 2, 'a prediction an annotation was created from is kept'

    # a prediction purge detaches parent_prediction but never the machine origin
    annotation.parent_prediction.delete()
    annotation.refresh_from_db()
    assert annotation.parent_prediction_id is None and annotation.prediction['mzs']['source'] == 'auto_accept'


def test_latch_or_cancel_after_inference_publishes_nothing(actor, inference, monkeypatch, image_task):
    org, user, _, client, _ = actor
    project = accepting(org, user)
    task = image_task(project, user)
    job = Job.objects.get(pk=submit(client, project).json()['id'])
    infer = handler._infer

    def latch_after_inference(*args, **kwargs):
        result = infer(*args, **kwargs)
        ProjectProfile.objects.update_or_create(project=project, defaults={'maintenance_state': 'queued'})
        return result

    monkeypatch.setattr(handler, '_infer', latch_after_inference)
    run(job)
    assert (job.state, job.error_code) == ('failed', 'MAINTENANCE_LOCKED')
    assert not Prediction.objects.filter(task=task).exists() and not Annotation.objects.exists(), (
        'the maintenance latch taken after inference discards the inferred result'
    )
    ProjectProfile.objects.filter(project=project).update(maintenance_state='')
    monkeypatch.setattr(handler, '_infer', infer)  # the retried run infers against the live project again
    retry(client, job, 'r1')
    run(job)
    assert job.state == 'succeeded', job.error_code
    assert Annotation.objects.filter(task=task).count() == 1

    second = image_task(project, user, name='second.png')
    job = Job.objects.get(pk=submit(client, project, {'scope': 'all', 'policy_version': 1}, key='two').json()['id'])

    def cancel_after_inference(*args, **kwargs):
        result = infer(*args, **kwargs)
        canceled = client.post(
            f'{BASE}/jobs/{job.pk}/actions',
            {'action': 'cancel'},
            format='json',
            HTTP_IF_MATCH=f'"{Job.objects.get(pk=job.pk).version}"',
        )
        assert canceled.status_code == 200, canceled.content
        return result

    monkeypatch.setattr(handler, '_infer', cancel_after_inference)
    run(job)
    assert job.state == 'canceled'
    assert not Prediction.objects.filter(task=second).exists(), 'a canceled job publishes nothing'
    assert Annotation.objects.count() == 1
