"""Safe local media for prelabeling (architecture §3/§6.3: bounded inline data, never open-ended egress).

Only platform-managed files with a verified relationship to the task's project are read:

* ``/data/upload/...`` — a ``FileUpload`` row of the *same* project (the lookup key is the storage
  name, so ``..`` or foreign project paths simply never match);
* ``/data/local-files/?d=...`` — only while local file serving is enabled and the resolved path is
  inside one of the project's own Local Files storages (``safe_join`` + realpath containment).

Every other reference (remote URLs, cloud storage proxies, presigned links) is rejected with a
deterministic per-item reason. Files are opened without following symlinks, must be regular files,
are bounded in size and their magic bytes must match the declared image type.
"""

import base64
import hashlib
import json
import os
import stat
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from io_storages.localfiles.functions import project_local_files_resolver

UPLOAD_PREFIX = '/data/upload/'
LOCAL_FILES_PREFIX = '/data/local-files/'
DEFAULT_MAX_IMAGE_BYTES = 2 * 1024 * 1024  # matches the I1 reference service bound
MAGIC = ((b'\x89PNG\r\n\x1a\n', 'image/png'), (b'\xff\xd8\xff', 'image/jpeg'))


@dataclass(frozen=True)
class ResolvedImage:
    payload: dict
    # A trusted resolver may provide this only when the task reference itself is pinned
    # to the exact version read and will keep resolving to those bytes for the editor.
    # A hash from reading a mutable path, a URL or a storage object's latest version is insufficient.
    immutable_version: str | None = None


@dataclass(frozen=True)
class ItemInputs:
    payload: dict
    # None when even one target lacks a pinned version.
    immutable_versions: dict[str, str] | None


class InputError(Exception):
    """A deterministic per-item input failure. ``code`` becomes the item's terminal reason."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def max_image_bytes():
    return int(getattr(settings, 'MZS_PRELABEL_MAX_IMAGE_BYTES', DEFAULT_MAX_IMAGE_BYTES))


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), default=str).encode()).hexdigest()


def task_input_revision(task):
    """Revision of task metadata, without reading any media."""
    return _digest(task.data or {})


def input_revision(task, inputs):
    """Bind task data to the exact media sent on the wire (losslessly encoded as inline base64)."""
    return _digest({'task': task.data or {}, 'inputs': inputs})


def _encode(raw):
    for magic, content_type in MAGIC:
        if raw.startswith(magic):
            return {
                'kind': 'inline_base64',
                'content_type': content_type,
                'data_base64': base64.b64encode(raw).decode(),
            }
    raise InputError('UNSUPPORTED_MEDIA')


def _read_path(path, root):
    limit = max_image_bytes()
    real_root = os.path.realpath(root)
    real = os.path.realpath(path)
    if os.path.commonpath([real, real_root]) != real_root:
        raise InputError('UNSUPPORTED_INPUT')
    try:
        fd = os.open(real, os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(fd, 'rb') as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise InputError('UNSUPPORTED_INPUT')
            if info.st_size > limit:
                raise InputError('INPUT_TOO_LARGE')
            raw = handle.read(limit + 1)
    except OSError as exc:
        raise InputError('UNSUPPORTED_INPUT') from exc
    if len(raw) > limit:
        raise InputError('INPUT_TOO_LARGE')
    return _encode(raw)


def _resolve_image(project, reference):
    """Read a project-owned reference. Uploads are pinned; local-files paths stay mutable."""
    if not isinstance(reference, str) or not reference.strip():
        raise InputError('INVALID_INPUT')
    try:
        parts = urlsplit(reference)
    except ValueError as exc:
        raise InputError('INVALID_INPUT') from exc
    if parts.scheme or parts.netloc:
        raise InputError('UNSUPPORTED_INPUT')
    path = parts.path
    if path.startswith(LOCAL_FILES_PREFIX):
        if not getattr(settings, 'LOCAL_FILES_SERVING_ENABLED', False):
            raise InputError('UNSUPPORTED_INPUT')
        relative = (parse_qs(parts.query).get('d') or [None])[0]
        resolved = project_local_files_resolver(project)(relative) if relative else None
        if resolved is None:
            raise InputError('UNSUPPORTED_INPUT')
        return ResolvedImage(_read_path(resolved, settings.LOCAL_FILES_DOCUMENT_ROOT))
    if path.startswith(UPLOAD_PREFIX):
        from data_import.models import FileUpload

        name = settings.UPLOAD_DIR + '/' + path[len(UPLOAD_PREFIX) :]
        upload = FileUpload.objects.filter(project_id=project.pk, file=name).first()
        if upload is None:
            raise InputError('UNSUPPORTED_INPUT')
        try:
            local = upload.file.storage.path(upload.file.name)
        except (NotImplementedError, ValueError):
            raise InputError('UNSUPPORTED_INPUT') from None
        # Uploaded files are written once under a unique name per FileUpload row, so the row
        # identity plus the exact payload digest is a stable pinned version. Publication and
        # auto-acceptance still re-read the file and compare the revision, so an in-place
        # replacement between reads is caught.
        payload = _read_path(local, settings.MEDIA_ROOT)
        return ResolvedImage(
            payload,
            immutable_version=f'upload:{upload.pk}:{_digest(payload)}',
        )
    raise InputError('UNSUPPORTED_INPUT')


def inline_image(project, reference):
    """Return the I1 payload for one media reference."""
    return _resolve_image(project, reference).payload


def item_inputs(task, controls, *, project):
    """Collect the wire payload and any proven pinned versions from the same reads."""
    data = task.data if isinstance(task.data, dict) else {}
    inputs, versions = {}, {}
    for control in controls:
        if control.to_name in inputs:
            continue
        image = _resolve_image(project, data.get(control.data_key))
        inputs[control.to_name] = image.payload
        if image.immutable_version:
            versions[control.to_name] = image.immutable_version
    return ItemInputs(inputs, versions if versions and versions.keys() == inputs.keys() else None)
