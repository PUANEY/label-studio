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
import os
import stat
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from io_storages.localfiles.functions import project_local_files_resolver

UPLOAD_PREFIX = '/data/upload/'
LOCAL_FILES_PREFIX = '/data/local-files/'
DEFAULT_MAX_IMAGE_BYTES = 2 * 1024 * 1024  # matches the I1 reference service bound
MAGIC = ((b'\x89PNG\r\n\x1a\n', 'image/png'), (b'\xff\xd8\xff', 'image/jpeg'))


class InputError(Exception):
    """A deterministic per-item input failure. ``code`` becomes the item's terminal reason."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def max_image_bytes():
    return int(getattr(settings, 'MZS_PRELABEL_MAX_IMAGE_BYTES', DEFAULT_MAX_IMAGE_BYTES))


def input_revision(task):
    """Digest of the task input (``task.data``), independent of annotations, drafts or locks."""
    import hashlib
    import json

    return hashlib.sha256(
        json.dumps(task.data or {}, sort_keys=True, separators=(',', ':'), default=str).encode('utf-8')
    ).hexdigest()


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
        fd = os.open(real, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except OSError as exc:
        raise InputError('UNSUPPORTED_INPUT') from exc
    with os.fdopen(fd, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise InputError('UNSUPPORTED_INPUT')
        if info.st_size > limit:
            raise InputError('INPUT_TOO_LARGE')
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise InputError('INPUT_TOO_LARGE')
    return _encode(raw)


def inline_image(project, reference):
    """Return the I1 ``inputs[to_name]`` object for a task media reference, or raise :class:`InputError`."""
    if not isinstance(reference, str) or not reference.strip():
        raise InputError('INVALID_INPUT')
    parts = urlsplit(reference)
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
        return _read_path(resolved, settings.LOCAL_FILES_DOCUMENT_ROOT)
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
        return _read_path(local, settings.MEDIA_ROOT)
    raise InputError('UNSUPPORTED_INPUT')


def item_inputs(task, controls, *, project):
    """Map the object tags of ``controls`` to inline inputs for one task."""
    data = task.data if isinstance(task.data, dict) else {}
    inputs = {}
    for control in controls:
        if control.to_name in inputs:
            continue
        inputs[control.to_name] = inline_image(project, data.get(control.data_key))
    return inputs
