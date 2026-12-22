"""Disk journal for demo gap-fill artifacts.

The journal lets the outer management command compensate every file staged by a run,
and leaves a reconcilable manifest if the process is interrupted before cleanup.
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from django.core.management.base import CommandError
from django.db import connection
from mzs.demo_artifacts import remove_artifacts
from mzs.delivery.storage import root

logger = logging.getLogger(__name__)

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


def database_instance_identity(db_connection):
    """Return the validated physical database identity used by manifests."""
    vendor = db_connection.vendor
    if vendor == 'postgresql':
        db_connection.ensure_connection()
        info = db_connection.connection.info
        return {
            'vendor': 'postgresql',
            'database': str(info.dbname),
            'host': str(info.host or ''),
            'port': int(info.port),
        }
    if vendor == 'sqlite':
        name = str(db_connection.settings_dict['NAME'])
        if name == ':memory:' or name.startswith('file:'):
            return {'vendor': 'sqlite', 'database': name}
        path = Path(name).resolve()
        identity = {'vendor': 'sqlite', 'database': str(path)}
        try:
            stat = path.stat()
        except OSError:
            pass
        else:
            identity['file_id'] = f'{stat.st_dev}:{stat.st_ino}'
        return identity
    raise ValueError(f'Unsupported database vendor for gap-fill identity: {vendor!r}')


def _manifest_instance(data):
    stored = data.get('database_instance')
    if isinstance(stored, dict):
        return stored
    # Legacy manifests from before the identity binding: only promote when the
    # old top-level fields are complete enough to prove the instance identity.
    vendor = data.get('database_vendor')
    name = data.get('database_name')
    host = data.get('database_host') or ''
    port = data.get('database_port')
    if vendor == 'postgresql' and name and host and port:
        return {'vendor': 'postgresql', 'database': name, 'host': host, 'port': int(port)}
    if vendor == 'sqlite' and name:
        return {'vendor': 'sqlite', 'database': name}
    return None


def instance_identity_matches(stored, current):
    if not isinstance(stored, dict) or not isinstance(current, dict):
        return False
    if stored.get('vendor') != current.get('vendor'):
        return False
    if stored.get('database') != current.get('database'):
        return False
    if current.get('vendor') == 'postgresql':
        if not stored.get('host') or not stored.get('port'):
            return False
        try:
            if int(stored['port']) != int(current['port']):
                return False
        except (TypeError, ValueError):
            return False
        return stored.get('host') == current.get('host')
    if current.get('vendor') == 'sqlite':
        if stored.get('host') or current.get('host'):
            if (stored.get('host') or '') != (current.get('host') or ''):
                return False
        if stored.get('port') is not None or current.get('port') is not None:
            try:
                if int(stored.get('port') or 0) != int(current.get('port') or 0):
                    return False
            except (TypeError, ValueError):
                return False
        stored_file = stored.get('file_id')
        current_file = current.get('file_id')
        if stored_file and current_file and stored_file != current_file:
            return False
        return True
    return False


def _manifest_keys(data):
    keys = {}
    keys.update(data.get('planned_keys') or {})
    keys.update(data.get('artifact_keys') or {})
    return keys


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
    def start(
        cls,
        *,
        organization_id,
        database_name,
        database_vendor,
        database_host='',
        database_port=None,
        database_instance=None,
    ):
        directory = _manifest_root()
        run_id = uuid.uuid4().hex
        path = directory / f'{run_id}.json'
        if database_instance is None:
            if database_vendor == 'postgresql' and database_host and database_port:
                database_instance = {
                    'vendor': 'postgresql',
                    'database': database_name,
                    'host': database_host,
                    'port': int(database_port),
                }
            elif database_vendor == 'sqlite' and database_name:
                database_instance = {'vendor': 'sqlite', 'database': database_name}
        data = {
            'schema_version': 2,
            'run_id': run_id,
            'organization_id': organization_id,
            'database_name': database_name,
            'database_vendor': database_vendor,
            'database_host': database_host or '',
            'database_port': database_port,
            'database_instance': database_instance,
            'pid': os.getpid(),
            'started_at': datetime.now(timezone.utc).isoformat(),
            'status': 'running',
            'artifact_keys': {},
            'planned_keys': {},
        }
        _atomic_write(path, data)
        return cls(path, data)

    @property
    def artifact_keys(self):
        return self.data['artifact_keys']

    def all_keys(self):
        return _manifest_keys(self.data)

    def prepare(self, files):
        """Durably record planned keys and digests before atomic publish."""
        planned = self.data.setdefault('planned_keys', {})
        planned.update(files)
        self._write()

    def register(self, files):
        self.data.setdefault('artifact_keys', {}).update(files)
        planned = self.data.get('planned_keys')
        if planned:
            for key in files:
                planned.pop(key, None)
        self._write()

    def mark_committed(self):
        self.data['status'] = 'committed'
        self.data['committed_at'] = datetime.now(timezone.utc).isoformat()
        self._write()

    def mark_commit_unknown(self, error):
        self.data['status'] = 'commit_unknown'
        self.data['commit_error'] = str(error)
        self.data['commit_unknown_at'] = datetime.now(timezone.utc).isoformat()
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
            remove_artifacts(self.all_keys())
        except Exception as exc:
            self.mark_cleanup_failed(exc)
            raise
        if keep_manifest:
            self.data['status'] = 'interrupted'
            self._write()
        else:
            self.remove()


def probe_manifest_commit(manifest, expected_instance):
    """Reconnect to the verified instance and determine whether the run committed.

    Returns ``committed``, ``rolled_back`` or ``unknown``.  A missing/unreachable
    connection or an identity mismatch is always ``unknown`` so callers keep files.
    """
    try:
        connection.close()
        connection.ensure_connection()
        actual = database_instance_identity(connection)
        if not instance_identity_matches(expected_instance, actual):
            return 'unknown'
        return 'committed' if _keys_referenced(manifest.all_keys()) else 'rolled_back'
    except Exception:
        return 'unknown'


def reconcile_manifests(
    *, organization_id, database_name=None, database_vendor=None, database_instance=None
):
    """Clean uncommitted journals left by an interrupted process.

    A journal is only eligible for cleanup when its recorded physical database
    instance identity matches the verified current instance.  Missing or
    mismatched identity is kept and reported instead of guessed.
    """
    if database_instance is None:
        database_instance = database_instance_identity(connection)
    directory = root() / MANIFEST_DIR_NAME
    if not directory.exists():
        return {'cleaned': [], 'kept': [], 'scanned': 0, 'warnings': []}
    cleaned = []
    kept = []
    warnings = []
    scanned = 0
    for path in sorted(directory.glob('*.json')):
        scanned += 1
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise CommandError(f'Gap-fill manifest {path} is unreadable; inspect it manually.') from exc
        if data.get('organization_id') != organization_id:
            continue
        run_id = data.get('run_id', path.stem)
        stored_instance = _manifest_instance(data)
        if not instance_identity_matches(stored_instance, database_instance):
            warning = (
                f'Keeping gap-fill manifest {run_id}: database instance identity '
                f'{stored_instance!r} does not match verified current instance '
                f'{database_instance!r}.'
            )
            logger.warning(warning)
            warnings.append(warning)
            kept.append(run_id)
            continue
        keys = _manifest_keys(data)
        if data.get('status') == 'committed' or _keys_referenced(keys):
            path.unlink(missing_ok=True)
            kept.append(run_id)
            continue
        try:
            remove_artifacts(keys)
        except (OSError, ValueError) as exc:
            raise CommandError(
                f'Gap-fill manifest {path} could not be reconciled automatically: {exc}.'
            ) from exc
        path.unlink(missing_ok=True)
        cleaned.append(run_id)
    _remove_dir_if_empty(directory)
    return {'cleaned': cleaned, 'kept': kept, 'scanned': scanned, 'warnings': warnings}
