"""Verify exact demo file ownership before deleting any delivery data."""

import hashlib
import os
import stat
from collections import defaultdict
from contextlib import contextmanager
from errno import ENOTEMPTY

from django.core.management.base import CommandError
from django.db.models import Q
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.delivery.storage import artifact_path, root


@contextmanager
def directory(path, *, parent=None):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def file_identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def read_file(name, *, parent):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('The demo artifact is not a regular file.')
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        identity = file_identity(info)
        if identity != file_identity(os.fstat(fd)):
            raise ValueError('The demo artifact changed while reading it.')
        return digest, identity


class RememberedFiles:
    """Capture staged file digests before publish and persist them in both phases."""

    def __init__(self, registered, source, *, on_registered=None, on_prepublish=None):
        with directory(source) as fd:
            self.digests = {name: read_file(name, parent=fd)[0] for name in os.listdir(fd)}
        self.registered = registered
        self.on_registered = on_registered
        self.on_prepublish = on_prepublish

    def _values(self, key):
        return {f'{key}/{name}': digest for name, digest in self.digests.items()}

    def prepublish(self, key):
        values = self._values(key)
        if self.on_prepublish is not None:
            self.on_prepublish(values)

    def __call__(self, key):
        values = self._values(key)
        self.registered.update(values)
        if self.on_registered is not None:
            self.on_registered(values)


def remember_files(registered, source, *, on_registered=None, on_prepublish=None):
    return RememberedFiles(
        registered,
        source,
        on_registered=on_registered,
        on_prepublish=on_prepublish,
    )


def _group_files(files):
    grouped = defaultdict(lambda: defaultdict(dict))
    for key, digest in files.items():
        artifact_path(key)  # Validate the key against the storage format.
        delivery, bucket, name = key.split('/')
        grouped[delivery][bucket][name] = digest
    return grouped


def verify_artifacts(files, rows, *, reset):
    """Missing files can be rebuilt; unexpected files, replacements and references cannot."""
    try:
        groups = _group_files(files)
        allowed = {pk.replace('-', '') for pk in rows.get('mzs.Delivery', [])}
        if not groups or groups.keys() != allowed:
            raise ValueError('delivery namespaces do not match the ownership ledger')
        refs = Q()
        snapshots = Q()
        for name in groups:
            refs |= Q(storage_key__startswith=f'{name}/')
            snapshots |= Q(snapshot_key__startswith=f'{name}/')
        if (
            Delivery.objects.filter(snapshots).exclude(pk__in=rows['mzs.Delivery']).exists()
            or DeliveryFile.objects.filter(refs).exclude(pk__in=rows.get('mzs.DeliveryFile', [])).exists()
        ):
            raise ValueError('unowned delivery references demo files')
        with directory(root()) as root_fd:
            for name, buckets in groups.items():
                try:
                    with directory(name, parent=root_fd) as delivery_fd:
                        for bucket in os.listdir(delivery_fd):
                            if bucket not in buckets:
                                raise ValueError('unowned entry in demo delivery directory')
                            try:
                                with directory(bucket, parent=delivery_fd) as bucket_fd:
                                    for filename in os.listdir(bucket_fd):
                                        if (expected := buckets[bucket].get(filename)) is None:
                                            raise ValueError('unowned file in demo delivery directory')
                                        try:
                                            actual, _ = read_file(filename, parent=bucket_fd)
                                        except FileNotFoundError:
                                            continue  # TTL collection can remove files during preflight.
                                        if actual != expected:
                                            raise ValueError('demo file contents changed')
                            except FileNotFoundError:
                                continue
                except FileNotFoundError:
                    continue
    except (OSError, ValueError) as exc:
        operation = 'Reset refused' if reset else 'Demo seed integrity check failed'
        raise CommandError(f'{operation}: {exc}.') from exc


def _rmdir(name, *, parent):
    try:
        os.rmdir(name, dir_fd=parent)
    except FileNotFoundError:
        pass
    except OSError as exc:
        if exc.errno != ENOTEMPTY:
            raise


def remove_artifacts(files):
    if not files:
        return
    with directory(root()) as root_fd:
        for name, buckets in _group_files(files).items():
            try:
                with directory(name, parent=root_fd) as delivery_fd:
                    for bucket, known in buckets.items():
                        try:
                            with directory(bucket, parent=delivery_fd) as bucket_fd:
                                for filename, expected in known.items():
                                    try:
                                        actual, identity = read_file(filename, parent=bucket_fd)
                                        entry = os.stat(filename, dir_fd=bucket_fd, follow_symlinks=False)
                                        if actual != expected or file_identity(entry) != identity:
                                            raise ValueError('A demo artifact changed before cleanup.')
                                        os.unlink(filename, dir_fd=bucket_fd)
                                    except FileNotFoundError:
                                        continue
                        except FileNotFoundError:
                            continue
                        _rmdir(bucket, parent=delivery_fd)
            except FileNotFoundError:
                continue
            _rmdir(name, parent=root_fd)
