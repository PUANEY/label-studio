import hashlib
import json
import os
import stat
from pathlib import Path
from time import monotonic
from urllib.parse import unquote, urlsplit

from data_export.mixins import ExportMixin, write_json_array
from data_import.models import FileUpload
from django.conf import settings
from django.db import connection, transaction
from django.db.models import Exists, OuterRef
from mzs.access.api_base import AccessError
from mzs.project_ops.maintenance import require_open
from projects.models import Project
from tasks.models import Annotation, Task

from .formats import check_format, converter_for
from .storage import max_bytes


class SourceChanged(Exception):
    pass


def formal(queryset):
    return queryset.filter(was_cancelled=False, result__isnull=False).exclude(result=[]).exclude(result=None)


def freeze_ids(project_id, scope):
    limit = int(getattr(settings, "MZS_JOB_MAX_ITEMS", 10000))
    selected = scope.get("task_ids")
    if selected is not None and len(selected) > limit:
        raise AccessError("RATE_LIMITED", "Task selection exceeds the limit.", 429)
    tasks = Task.objects.filter(project_id=project_id)
    if selected is not None:
        tasks = tasks.filter(pk__in=selected)
        if tasks.count() != len(selected):
            raise AccessError("INVALID_PARAMETER", "The task selection is invalid.", 400)
    ids = list(
        tasks.filter(Exists(formal(Annotation.objects.filter(task_id=OuterRef("pk"), project_id=project_id))))
        .order_by("pk")
        .values_list("pk", flat=True)[: limit + 1]
    )
    if not ids or (selected is not None and len(ids) != len(selected)):
        raise AccessError(
            "INELIGIBLE_TASKS",
            "The selection must contain tasks with formal annotations.",
            422,
        )
    if len(ids) > limit:
        raise AccessError("RATE_LIMITED", "Task selection exceeds the limit.", 429)
    return ids


class SnapshotExport(ExportMixin):
    def __init__(self, project):
        self.project = project
        self.project_id = project.pk

    def _get_filtered_annotations_queryset(self, *args, **kwargs):
        return formal(super()._get_filtered_annotations_queryset(*args, **kwargs)).filter(project_id=self.project_id)

    @staticmethod
    def _get_export_serializer_option(*args, **kwargs):
        options = ExportMixin._get_export_serializer_option(*args, **kwargs)
        options["omit"] = [
            "annotations.history",
            "drafts",
            "predictions",
            "annotations.parent_prediction",
        ]
        return options


def file_identity(info):
    if not stat.S_ISREG(info.st_mode):
        raise SourceChanged
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def stream_media(source, output=None):
    """Hash the same bounded, identity-checked bytes during capture and copy."""
    path = Path(source["path"])
    try:
        if path.parent.resolve() != path.parent:
            raise SourceChanged
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise SourceChanged from exc
    digest = hashlib.sha256()
    with os.fdopen(fd, "rb") as stream:
        if file_identity(os.fstat(fd)) != source["identity"]:
            raise SourceChanged
        remaining = source["identity"][2]
        while remaining:
            chunk = stream.read(min(1024**2, remaining))
            if not chunk:
                raise SourceChanged
            digest.update(chunk)
            if output is not None:
                output.write(chunk)
            remaining -= len(chunk)
        if file_identity(os.fstat(fd)) != source["identity"]:
            raise SourceChanged
    return digest.hexdigest()


def media_metadata(project_id, ref):
    if not isinstance(ref, str):
        raise SourceChanged
    url = urlsplit(ref)
    path = unquote(url.path)
    prefix = f'{settings.MEDIA_URL.rstrip("/")}/{settings.UPLOAD_DIR}/{project_id}/'
    if url.scheme or url.netloc or url.query or url.fragment or not path.startswith(prefix):
        raise SourceChanged
    basename = path[len(prefix) :]
    if not basename or basename in (".", "..") or "/" in basename or "\\" in basename:
        raise SourceChanged
    key = f"{settings.UPLOAD_DIR}/{project_id}/{basename}"
    upload = FileUpload.objects.filter(project_id=project_id, file=key).only("file").first()
    if not upload:
        raise SourceChanged
    try:
        local = Path(upload.file.path)
        directory = (Path(settings.MEDIA_ROOT) / settings.UPLOAD_DIR / str(project_id)).absolute()
        if local.absolute().parent != directory or directory.resolve() != directory:
            raise SourceChanged
        identity = file_identity(local.lstat())
    except (OSError, NotImplementedError, ValueError) as exc:
        raise SourceChanged from exc
    return {"name": basename, "path": str(local), "identity": identity}


def capture(delivery, directory):
    timeout = int(getattr(settings, "MZS_DELIVERY_SNAPSHOT_TIMEOUT_SECONDS", 30))
    deadline = monotonic() + timeout

    def limit_query(execute, sql, params, many, context):
        remaining_ms = int((deadline - monotonic()) * 1000)
        if remaining_ms <= 0:
            raise TimeoutError
        execute(f"SET LOCAL statement_timeout = {remaining_ms}", None, False, context)
        return execute(sql, params, many, context)

    with transaction.atomic(durable=True), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if connection.pg_version >= 170000:
            cursor.execute(f"SET LOCAL transaction_timeout = {timeout * 1000}")
        cursor.execute(f"SET LOCAL idle_in_transaction_session_timeout = {timeout * 1000}")
        with connection.execute_wrapper(limit_query):
            captured_at, metadata = capture_rows(delivery, directory, deadline, cursor)

    # Keep media I/O outside the bounded read view, but pin bytes before publishing the snapshot.
    for source in metadata["media"].values():
        source["sha256"] = stream_media(source)
    (directory / "snapshot.json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
    return captured_at


def capture_rows(delivery, directory, deadline, cursor):
    cursor.execute("SELECT statement_timestamp()")
    captured_at = cursor.fetchone()[0]
    project = Project.objects.get(pk=delivery.project_id, organization_id=delivery.org_id, is_draft=False)
    require_open(project.pk)
    xml = project.label_config
    project.parsed_label_config = {} if not xml else converter_for(xml)._schema
    try:
        check_format(xml, delivery.format, delivery.include_media)
    except AccessError as exc:
        raise AccessError(
            "INCOMPATIBLE_CONFIG",
            "The snapshot template does not support the requested delivery.",
        ) from exc
    ids = list(delivery.job.items.order_by("task_id").values_list("task_id", flat=True))
    media = {}
    count = 0
    content_size = 0
    media_size = 0
    needs_source = delivery.include_media or delivery.format == "ASR_MANIFEST"
    data_key = converter_for(xml)._data_keys[0] if needs_source else None

    def rows():
        nonlocal count, content_size, media_size
        export = SnapshotExport(project)
        for item in export.get_export_data(
            task_filter_options={"task_ids": ids, "only_with_annotations": True},
            serialization_options={"include_annotation_history": False},
        ):
            if monotonic() >= deadline:
                raise TimeoutError
            count += 1
            if data_key:
                source = media_metadata(project.pk, item["data"].get(data_key))
                media[str(item["id"])] = source
                media_size += source["identity"][2]
            content_size += len(json.dumps(item, ensure_ascii=False).encode("utf-8")) + 2
            if content_size + media_size > max_bytes():
                raise AccessError("RATE_LIMITED", "Snapshot exceeds the delivery size limit.", 429)
            yield item

    with (directory / "tasks.json").open("wb") as stream:
        write_json_array(rows(), stream)
    if monotonic() >= deadline:
        raise TimeoutError
    if count != len(ids):
        raise SourceChanged
    metadata = {
        "captured_at": captured_at.isoformat(),
        "xml": xml,
        "media": media,
        "data_key": data_key,
    }
    return captured_at, metadata
