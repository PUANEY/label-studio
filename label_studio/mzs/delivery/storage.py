import hashlib
import os
import re
import tempfile
from pathlib import Path
from uuid import uuid4

from django.conf import settings


def root():
    path = Path(getattr(settings, "MZS_DELIVERY_ROOT", Path(settings.BASE_DATA_DIR) / "mzs-delivery")).resolve()
    if path.is_relative_to(Path(settings.MEDIA_ROOT).resolve()) or path.is_relative_to(
        Path(settings.STATIC_ROOT).resolve()
    ):
        raise ValueError("Delivery storage must be outside public roots.")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_mode & 0o077:
        raise ValueError("Delivery storage must be owner-only.")
    return path


def artifact_path(key):
    if not re.fullmatch(r"[0-9a-f]{32}/(?:snapshot|attempt-[0-9]+)-[0-9a-f]{32}(?:/[a-z.]+)?", key):
        raise ValueError("Invalid delivery storage key.")
    return root() / key


def staging():
    return tempfile.TemporaryDirectory(prefix="staging-", dir=root())


def stage_immutable(delivery, name, directory, *, on_renamed=None):
    key = f"{delivery.id.hex}/{name}-{uuid4().hex}"
    target = artifact_path(key)
    for path in directory.iterdir():
        with path.open("rb") as stream:
            os.fsync(stream.fileno())
    created_parent = False
    try:
        target.parent.mkdir(mode=0o700)
        created_parent = True
    except FileExistsError:
        pass
    try:
        os.rename(directory, target)
    except OSError:
        if created_parent:
            # A concurrent publisher may already have used the directory. Only remove it if empty.
            try:
                target.parent.rmdir()
            except OSError:
                pass
        raise
    if on_renamed is not None:
        on_renamed(key)
    for parent in (target, target.parent, target.parent.parent):
        fd = os.open(parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return key


def digest(path):
    with path.open("rb") as stream:
        return {
            "size_bytes": os.fstat(stream.fileno()).st_size,
            "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
        }


def max_bytes():
    return int(getattr(settings, "MZS_DELIVERY_MAX_BYTES", 1024**3))
