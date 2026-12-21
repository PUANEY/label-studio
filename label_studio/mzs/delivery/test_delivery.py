import hashlib
import io
import json
import os
import shutil
import wave
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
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

    def create(fmt, *, include_media=None, source_name=None):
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
        if source_name:
            # Store the exact source name without the normal random upload prefix.
            key_path = f"{settings.UPLOAD_DIR}/{project.pk}/{source_name}"
            upload.file.name = upload.file.storage.save(key_path, ContentFile(sample.getvalue()))
            upload.save()
        else:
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
@pytest.mark.parametrize("fmt", ["YOLO", "YOLO_WITH_IMAGES"])
def test_yolo_maps_colliding_chinese_names_to_distinct_labels(dataset, fmt):
    if connection.vendor != "postgresql":
        pytest.skip("Requires a PostgreSQL snapshot")
    client, _, create = dataset
    _, first = create(fmt, source_name="样本甲.png")
    delivery, second = create(fmt, source_name="样本乙.png")
    job = execute(delivery)
    assert job.state == "succeeded", job.error_code
    manifest = json.loads(get_bytes(client, f"{url(delivery)}/files/manifest"))
    mappings = {entry["task_id"]: entry for entry in manifest["source_mappings"]}
    assert set(mappings) == {first.pk, second.pk}
    with zipfile.ZipFile(io.BytesIO(get_bytes(client, f"{url(delivery)}/files/package"))) as archive:
        for task in (first, second):
            entry = mappings[task.pk]
            assert entry["source_name"] == task.file_upload.file_name
            assert entry["label_path"] == f"labels/{task.pk}-media.txt"
            assert archive.read(entry["label_path"])
            if fmt == "YOLO_WITH_IMAGES":
                assert entry["image_path"] == f"images/{task.pk}-media.png"
                assert archive.read(entry["image_path"]) == Path(task.file_upload.file.path).read_bytes()
            else:
                assert "image_path" not in entry


@pytest.mark.django_db(transaction=True)
def test_snapshot_verifies_content_even_when_file_identity_matches(dataset, monkeypatch):
    from mzs.delivery import artifacts, snapshot
    from mzs.delivery.storage import artifact_path

    if connection.vendor != "postgresql":
        pytest.skip("Requires a PostgreSQL snapshot")
    _, _, create = dataset
    delivery, task = create("YOLO_WITH_IMAGES")
    source = Path(task.file_upload.file.path)
    initial = source.read_bytes()
    identity = snapshot.file_identity(source.stat())
    original = artifacts.convert

    def change_source(*args):
        source.write_bytes(initial[:-1] + bytes([initial[-1] ^ 1]))
        # Simulate storage reporting unchanged metadata for a same-size rewrite.
        monkeypatch.setattr(snapshot, "file_identity", lambda info: identity)
        return original(*args)

    monkeypatch.setattr(artifacts, "convert", change_source)
    job = execute(delivery)
    assert (job.state, job.error_code) == ("failed", "SOURCE_CHANGED")
    assert not delivery.files.exists()
    meta = json.loads((artifact_path(delivery.snapshot_key) / "snapshot.json").read_text())
    assert meta["media"][str(task.pk)]["sha256"] == hashlib.sha256(initial).hexdigest()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("missing", ["sha256", "media"])
def test_unverifiable_media_cannot_be_published(dataset, monkeypatch, missing):
    from mzs.delivery import artifacts

    if connection.vendor != "postgresql":
        pytest.skip("Requires a PostgreSQL snapshot")
    _, _, create = dataset
    delivery, task = create("YOLO_WITH_IMAGES")
    original = artifacts.convert

    def remove_metadata(delivery, snapshot, work):
        path = snapshot / "snapshot.json"
        meta = json.loads(path.read_text())
        if missing == "sha256":
            del meta["media"][str(task.pk)]["sha256"]
        else:
            del meta["media"][str(task.pk)]
        path.write_text(json.dumps(meta))
        return original(delivery, snapshot, work)

    monkeypatch.setattr(artifacts, "convert", remove_metadata)
    job = execute(delivery)
    assert (job.state, job.error_code) == ("failed", "SOURCE_CHANGED")
    assert not delivery.files.exists()


@pytest.mark.django_db(transaction=True)
def test_lost_lease_cannot_expire_snapshot(dataset, monkeypatch):
    from mzs.delivery import artifacts

    if connection.vendor != "postgresql":
        pytest.skip("Requires a PostgreSQL snapshot")
    _, _, create = dataset
    delivery, _ = create("JSON")

    def lose_lease(delivery, snapshot, work):
        job = delivery.job
        type(job).objects.filter(pk=job.pk).update(lease_until=timezone.now() - timedelta(seconds=1))
        (snapshot / "tasks.json").unlink()
        raise FileNotFoundError

    monkeypatch.setattr(artifacts, "convert", lose_lease)
    job = execute(delivery)
    assert (job.state, job.error_code, job.snapshot_status) == ("running", "", "available")
    assert job.lease_until < timezone.now() and not delivery.files.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("missing", ["directory", "snapshot.json", "tasks.json"])
def test_missing_snapshot_expires_in_both_details_on_retry(dataset, monkeypatch, missing):
    from mzs.delivery import artifacts
    from mzs.delivery.storage import artifact_path

    if connection.vendor != "postgresql":
        pytest.skip("Requires a PostgreSQL snapshot")
    client, _, create = dataset
    delivery, _ = create("JSON")

    def fail(*args):
        raise ValueError("conversion interrupted")

    with monkeypatch.context() as temporary:
        temporary.setattr(artifacts, "convert", fail)
        failed = execute(delivery)
    assert action(client, failed, "retry", "retry").status_code == 202
    directory = artifact_path(delivery.snapshot_key)
    if missing == "directory":
        shutil.rmtree(directory)
    else:
        (directory / missing).unlink()
    job = execute(delivery)
    assert (job.state, job.error_code, job.snapshot_status) == ("failed", "SNAPSHOT_EXPIRED", "expired")
    assert not delivery.files.exists()
    detail = client.get(f"{BASE}/jobs/{job.pk}").json()
    assert detail["snapshot_status"] == client.get(url(delivery)).json()["snapshot_status"] == "expired"
    assert "retry" not in detail["allowed_actions"]
    response = action(client, job, "retry", "retry-missing")
    assert response.status_code == 409 and response.json()["error"]["code"] == "SNAPSHOT_EXPIRED"


@pytest.mark.django_db(transaction=True)
def test_gc_preserves_soft_deleted_project_until_each_ttl(dataset):
    from django.core.management import call_command
    from mzs.delivery.storage import artifact_path
    from projects.models import Project

    if connection.vendor != "postgresql":
        pytest.skip("Requires a PostgreSQL snapshot")
    client, _, create = dataset
    delivery, _ = create("JSON")
    assert execute(delivery).state == "succeeded"
    snapshot = artifact_path(delivery.snapshot_key)
    files = [artifact_path(file.storage_key) for file in delivery.files.all()]
    past = timezone.now() - timedelta(days=2)
    for directory in {snapshot, *(file.parent for file in files)}:
        os.utime(directory, (past.timestamp(), past.timestamp()))
    Project.objects.filter(pk=delivery.project_id).update(deleted_at=timezone.now())
    assert client.get(f"{url(delivery)}/files/package").status_code == 404
    call_command("mzs_collect_deliveries")
    assert snapshot.is_dir() and all(file.is_file() for file in files)
    delivery.snapshot_expires_at = past
    delivery.save(update_fields=["snapshot_expires_at"])
    call_command("mzs_collect_deliveries")
    assert not snapshot.exists() and all(file.is_file() for file in files)
    delivery.files.update(expires_at=past)
    call_command("mzs_collect_deliveries")
    assert not any(file.exists() for file in files)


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
