import hashlib
import io
import json
import wave
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest
from django.core.files.base import ContentFile
from django.db import connection
from django.utils import timezone
from mzs.jobs.test_jobs import actor  # noqa: F401

BASE = "/api/mzs/v1"
IMAGE = '<View><Image name="image" value="$image"/><RectangleLabels name="box" toName="image"><Label value="猫"/></RectangleLabels></View>'
AUDIO = '<View><Audio name="audio" value="$audio"/><TextArea name="transcript" toName="audio"/></View>'


@pytest.mark.django_db
def test_formats_follow_template(actor, settings):
    settings.MZS_ACCESS_ENFORCED = True
    _, project, client, _ = actor
    for xml, expected in (
        (IMAGE, {"JSON", "CSV", "YOLO", "YOLO_WITH_IMAGES"}),
        (AUDIO, {"JSON", "CSV", "ASR_MANIFEST"}),
    ):
        project.label_config = xml
        project.save(update_fields=["label_config"])
        response = client.get(f"{BASE}/projects/{project.pk}/delivery-formats")
        assert response.status_code == 200
        formats = response.json()["formats"]
        assert {entry["key"] for entry in formats if entry["enabled"]} == expected
        assert next(entry for entry in formats if entry["key"] == "ASR_MANIFEST")["includes_media"]


@pytest.fixture
def dataset(actor, settings, tmp_path):
    from data_import.models import FileUpload
    from tasks.models import Annotation, Task

    settings.MZS_ACCESS_ENFORCED = True
    settings.MZS_DELIVERY_ROOT = tmp_path / "private"
    settings.MEDIA_ROOT = str(tmp_path / "media")
    member, project, client, access = actor

    def create(fmt, *, include_media=None):
        from PIL import Image

        audio = fmt == "ASR_MANIFEST"
        project.label_config = AUDIO if audio else IMAGE
        project.save(update_fields=["label_config"])
        sample = io.BytesIO()
        if audio:
            with wave.open(sample, "wb") as wav:
                wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                wav.writeframes(b"\0\0" * 800)
            filename = "sample.wav"
            key = "audio"
            result = {
                "from_name": "transcript",
                "to_name": "audio",
                "type": "textarea",
                "value": {"text": ["你好"]},
            }
        else:
            Image.new("RGB", (20, 20)).save(sample, format="PNG")
            filename = "sample.png"
            key = "image"
            result = {
                "from_name": "box",
                "to_name": "image",
                "type": "rectanglelabels",
                "original_width": 20,
                "original_height": 20,
                "value": {
                    "x": 20,
                    "y": 20,
                    "width": 40,
                    "height": 40,
                    "rotation": 0,
                    "rectanglelabels": ["猫"],
                },
            }
        upload = FileUpload(project=project, user=member.user)
        upload.file.save(filename, ContentFile(sample.getvalue()))
        task = Task.objects.create(project=project, data={key: upload.file.url}, file_upload=upload)
        Annotation.objects.create(project=project, task=task, result=[result], completed_by=member.user)
        Annotation.objects.create(project=project, task=task, result=[result], was_cancelled=True)
        unlabelled = Task.objects.create(project=project, data={key: upload.file.url})
        from tasks.models import Prediction

        Prediction.objects.create(project=project, task=unlabelled, result=[result])
        payload = {
            "project_id": project.pk,
            "name": "交付",
            "format": fmt,
            "scope": {"type": "all"},
        }
        if include_media is not None:
            payload["include_media"] = include_media
        response = client.post(
            f"{BASE}/deliveries",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"create-{task.pk}",
        )
        assert response.status_code == 202, response.content
        replay = client.post(
            f"{BASE}/deliveries",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"create-{task.pk}",
        )
        assert replay.json() == response.json()
        from mzs.delivery.models import Delivery

        return (
            Delivery.objects.select_related("job").get(pk=response.json()["delivery"]["id"]),
            task,
        )

    return client, access, create


def execute(delivery):
    from mzs.jobs.worker import execute as run

    delivery.job.refresh_from_db()
    job = delivery.job
    run(job.pk, job.generation, job.deployment_epoch)
    delivery.refresh_from_db()
    return delivery.job


def url(delivery):
    return f"{BASE}/deliveries/{delivery.pk}"


def get_bytes(client, path):
    response = client.get(path)
    assert response.status_code == 200, getattr(response, "data", None)
    assert response["Cache-Control"] == "private, no-store"
    return b"".join(response.streaming_content)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("fmt", "media"),
    [
        ("JSON", None),
        ("CSV", None),
        ("YOLO", None),
        ("YOLO_WITH_IMAGES", None),
        ("ASR_MANIFEST", None),
        ("ASR_MANIFEST", False),
    ],
)
def test_packages_are_verified_and_revocable(dataset, fmt, media):
    if connection.vendor != "postgresql":
        pytest.skip("Requires a PostgreSQL snapshot")
    client, access, create = dataset
    delivery, _ = create(fmt, include_media=media)
    assert delivery.task_count == 1
    assert client.get(f"{url(delivery)}/files/package").status_code == 404
    job = execute(delivery)
    assert job.state == "succeeded", job.error_code
    assert job.processed == job.succeeded == 1
    detail = client.get(url(delivery)).json()
    assert detail["snapshot_status"] == "available"
    blobs = {}
    for kind in ("package", "manifest"):
        file = detail[kind]
        blobs[kind] = get_bytes(client, file["download_path"])
        assert file["size_bytes"] == len(blobs[kind])
        assert file["checksum"]["value"] == hashlib.sha256(blobs[kind]).hexdigest()
    manifest = json.loads(blobs["manifest"])
    assert manifest["package"]["sha256"] == detail["package"]["checksum"]["value"]
    assert manifest["package"]["size_bytes"] == len(blobs["package"])
    if zipfile.is_zipfile(io.BytesIO(blobs["package"])):
        with zipfile.ZipFile(io.BytesIO(blobs["package"])) as archive:
            assert set(archive.namelist()) == {file["relative_path"] for file in manifest["files"]}
            for file in manifest["files"]:
                assert hashlib.sha256(archive.read(file["relative_path"])).hexdigest() == file["sha256"]
    if fmt == "JSON":
        (row,) = json.loads(blobs["package"])
        assert len(row["annotations"]) == 1
        assert not {"predictions", "drafts"} & row.keys()
    if fmt == "ASR_MANIFEST":
        assert any(f["relative_path"].startswith("audio/") for f in manifest["files"]) == (media is not False)
    access.enabled = False
    access.save(update_fields=["enabled"])
    assert client.get(f"{url(delivery)}/files/package").status_code == 403
    access.enabled = True
    access.save(update_fields=["enabled"])
    delivery.files.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert client.get(f"{url(delivery)}/files/manifest").status_code == 404
    assert client.delete(url(delivery), HTTP_IDEMPOTENCY_KEY="delete").status_code == 204
    assert client.delete(url(delivery), HTTP_IDEMPOTENCY_KEY="delete").status_code == 204
    assert client.get(url(delivery)).status_code == 404


def action(client, job, name, key):
    return client.post(
        f"{BASE}/jobs/{job.pk}/actions",
        {"action": name},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
        HTTP_IF_MATCH=f'"{job.version}"',
    )


@pytest.mark.django_db(transaction=True)
def test_snapshot_retry_reuses_original_data_and_hides_expired_action(dataset, monkeypatch):
    from mzs.delivery import artifacts
    from tasks.models import Annotation

    if connection.vendor != "postgresql":
        pytest.skip("Requires a PostgreSQL snapshot")
    client, _, create = dataset
    delivery, task = create("JSON")
    assert action(client, delivery.job, "pause", "pause").status_code == 409
    original_convert = artifacts.convert
    with monkeypatch.context() as temporary:

        def fail(*args):
            raise ValueError("temporary fixture conversion failure")

        temporary.setattr(artifacts, "convert", fail)
        failed = execute(delivery)
    assert failed.state == "failed" and failed.snapshot_status == "available"
    original_capture = delivery.captured_at
    Annotation.objects.filter(task=task).update(result=[])
    assert action(client, failed, "retry", "retry").status_code == 202
    assert execute(delivery).state == "succeeded"
    assert delivery.captured_at == original_capture
    assert json.loads(get_bytes(client, f"{url(delivery)}/files/package"))[0]["annotations"][0]["result"]

    delivery, _ = create("YOLO_WITH_IMAGES")
    with monkeypatch.context() as temporary:

        def cancel_at_convert(delivery, *args):
            delivery.job.refresh_from_db()
            assert action(client, delivery.job, "cancel", "cancel").status_code == 200
            return original_convert(delivery, *args)

        temporary.setattr(artifacts, "convert", cancel_at_convert)
        canceled = execute(delivery)
    assert canceled.state == "canceled" and not delivery.files.exists()
    delivery.snapshot_expires_at = timezone.now() - timedelta(seconds=1)
    delivery.save(update_fields=["snapshot_expires_at"])
    assert client.get(url(delivery)).json()["snapshot_status"] == "expired"
    response = action(client, canceled, "retry", "retry-expired")
    assert response.status_code == 409 and response.json()["error"]["code"] == "SNAPSHOT_EXPIRED"


@pytest.mark.django_db(transaction=True)
def test_snapshot_uses_one_database_view_during_concurrent_edit(dataset, monkeypatch):
    from django.db import connections
    from mzs.delivery.snapshot import SnapshotExport
    from projects.models import Project
    from tasks.models import Annotation

    if connection.vendor != "postgresql":
        pytest.skip("Requires a PostgreSQL snapshot")
    client, _, create = dataset
    delivery, task = create("JSON")
    original = SnapshotExport.get_export_data

    def edit():
        try:
            Project.objects.filter(pk=task.project_id).update(label_config=AUDIO)
            Annotation.objects.filter(task=task).update(result=[])
        finally:
            connections.close_all()

    def concurrent_read(self, *args, **kwargs):
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(edit).result(timeout=5)
        yield from original(self, *args, **kwargs)

    monkeypatch.setattr(SnapshotExport, "get_export_data", concurrent_read)
    assert execute(delivery).state == "succeeded"
    manifest = json.loads(get_bytes(client, f"{url(delivery)}/files/manifest"))
    assert manifest["config_digest"] == hashlib.sha256(IMAGE.encode()).hexdigest()
    assert json.loads(get_bytes(client, f"{url(delivery)}/files/package"))[0]["annotations"][0]["result"]


@pytest.mark.django_db(transaction=True)
def test_changed_source_cannot_publish_or_retry(dataset, monkeypatch):
    from mzs.delivery import artifacts

    if connection.vendor != "postgresql":
        pytest.skip("Requires a PostgreSQL snapshot")
    client, _, create = dataset
    delivery, task = create("YOLO_WITH_IMAGES")
    original = artifacts.convert

    def change_source(*args):
        with open(task.file_upload.file.path, "ab") as stream:
            stream.write(b"changed")
        return original(*args)

    monkeypatch.setattr(artifacts, "convert", change_source)
    job = execute(delivery)
    assert job.state == "failed" and job.error_code == "SOURCE_CHANGED"
    assert not delivery.files.exists()
    assert action(client, job, "retry", "retry").json()["error"]["code"] == "SOURCE_CHANGED"


@pytest.mark.django_db(transaction=True)
def test_capture_timeout_recovers_and_long_conversion_keeps_lease(dataset, settings, monkeypatch):
    from mzs.delivery import worker

    if connection.vendor != 'postgresql':
        pytest.skip('Requires a PostgreSQL snapshot')
    client, _, create = dataset
    settings.MZS_JOB_MAX_ATTEMPTS = 1
    settings.MZS_DELIVERY_SNAPSHOT_TIMEOUT_SECONDS = 0
    delivery, _ = create('JSON')
    failed = execute(delivery)
    assert (failed.state, failed.error_code, failed.snapshot_status) == (
        'failed',
        'UPSTREAM_TEMPORARY',
        'not_captured',
    )
    assert delivery.captured_at is None
    assert action(client, failed, 'retry', 'retry-timeout').status_code == 202
    settings.MZS_DELIVERY_SNAPSHOT_TIMEOUT_SECONDS = 30
    settings.MZS_JOB_LEASE_SECONDS = 1
    original = worker.artifacts.convert

    def slow_convert(*args):
        Event().wait(1.3)
        return original(*args)

    monkeypatch.setattr(worker.artifacts, 'convert', slow_convert)
    assert execute(delivery).state == 'succeeded'
    assert delivery.captured_at is not None
