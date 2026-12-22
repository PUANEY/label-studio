"""Disk journal for demo gap-fill artifacts.

The journal lets the outer management command compensate every file staged by a run,
and leaves a reconcilable manifest if the process is interrupted before cleanup.
"""

import json
import os
import uuid
from datetime import datetime, timezone

from django.core.management.base import CommandError
from mzs.demo_artifacts import remove_artifacts
from mzs.delivery.storage import root

MANIFEST_DIR_NAME = '.mzs-gap-fill-runs'


def _manifest_root():
    path = root() / MANIFEST_DIR_NAME
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_mode & 0o077:
        raise ValueError('Gap-fill manifest directory must be owner-only.')
    return path


def _remove_dir_if_empty(path):
    try:
        path.rmdir()
    except FileNotFoundError:
        pass
    except OSError:
        pass


def _atomic_write(path, data):
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def _keys_referenced(keys):
    if not keys:
        return False
    from mzs.delivery.models import Delivery, DeliveryFile

    if DeliveryFile.objects.filter(storage_key__in=keys).exists():
        return True
    delivery_ids = []
    for key in keys:
        delivery_hex = key.split('/', 1)[0]
        try:
            delivery_ids.append(uuid.UUID(hex=delivery_hex))
        except ValueError:
            continue
    if delivery_ids and Delivery.objects.filter(pk__in=delivery_ids).exists():
        return True
    snapshot_keys = {key.rsplit('/', 1)[0] for key in keys if key.count('/') >= 2}
    if snapshot_keys and Delivery.objects.filter(snapshot_key__in=snapshot_keys).exists():
        return True
    return False


class GapFillManifest:
    def __init__(self, path, data):
        self.path = path
        self.data = data

    @classmethod
    def start(cls, *, organization_id, database_name, database_vendor, database_host='', database_port=None):
        directory = _manifest_root()
        run_id = uuid.uuid4().hex
        path = directory / f'{run_id}.json'
        data = {
            'schema_version': 1,
            'run_id': run_id,
            'organization_id': organization_id,
            'database_name': database_name,
            'database_vendor': database_vendor,
            'database_host': database_host or '',
            'database_port': database_port,
            'pid': os.getpid(),
            'started_at': datetime.now(timezone.utc).isoformat(),
            'status': 'running',
            'artifact_keys': {},
        }
        _atomic_write(path, data)
        return cls(path, data)

    @property
    def artifact_keys(self):
        return self.data['artifact_keys']

    def register(self, files):
        self.data['artifact_keys'].update(files)
        self._write()

    def mark_committed(self):
        self.data['status'] = 'committed'
        self.data['committed_at'] = datetime.now(timezone.utc).isoformat()
        self._write()

    def mark_cleanup_failed(self, error):
        self.data['status'] = 'cleanup_failed'
        self.data['cleanup_error'] = str(error)
        self._write()

    def _write(self):
        _atomic_write(self.path, self.data)

    def remove(self):
        try:
            self.path.unlink(missing_ok=True)
        finally:
            _remove_dir_if_empty(self.path.parent)

    def cleanup(self, *, keep_manifest=False):
        try:
            remove_artifacts(dict(self.data.get('artifact_keys') or {}))
        except Exception as exc:
            self.mark_cleanup_failed(exc)
            raise
        if keep_manifest:
            self.data['status'] = 'interrupted'
            self._write()
        else:
            self.remove()


def reconcile_manifests(*, organization_id, database_name, database_vendor=None):
    """Clean uncommitted journals left by an interrupted process.

    A journal whose files are already referenced by committed delivery rows is kept and
    retired; a journal with no committed references has its registered files removed after
    content verification.
    """
    directory = root() / MANIFEST_DIR_NAME
    if not directory.exists():
        return {'cleaned': [], 'kept': [], 'scanned': 0}
    cleaned = []
    kept = []
    scanned = 0
    for path in sorted(directory.glob('*.json')):
        scanned += 1
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise CommandError(f'Gap-fill manifest {path} is unreadable; inspect it manually.') from exc
        if data.get('organization_id') != organization_id:
            continue
        if database_name and data.get('database_name') != database_name:
            continue
        if database_vendor and data.get('database_vendor') not in (None, database_vendor):
            continue
        keys = data.get('artifact_keys') or {}
        if data.get('status') == 'committed' or _keys_referenced(keys):
            path.unlink(missing_ok=True)
            kept.append(data.get('run_id', path.stem))
            continue
        try:
            remove_artifacts(keys)
        except (OSError, ValueError) as exc:
            raise CommandError(
                f'Gap-fill manifest {path} could not be reconciled automatically: {exc}.'
            ) from exc
        path.unlink(missing_ok=True)
        cleaned.append(data.get('run_id', path.stem))
    _remove_dir_if_empty(directory)
    return {'cleaned': cleaned, 'kept': kept, 'scanned': scanned}
