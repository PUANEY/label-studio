"""Disk journal for demo gap-fill artifacts.

The journal lets the outer management command compensate every file staged by a run,
and leaves a reconcilable manifest if the process is interrupted before cleanup.
"""

import json
import logging
import os
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from django.core.management.base import CommandError
from django.db import connection
from mzs.demo_artifacts import remove_artifacts
from mzs.delivery.storage import root
from mzs.demo_gap_lock import (
    gap_advisory_key,
    gap_fill_lock,
    acquire_pg_session_lock,
    release_pg_session_lock,
    GapLockTimeout,
)

logger = logging.getLogger(__name__)

MANIFEST_DIR_NAME = '.mzs-gap-fill-runs'
RUN_MARKER_ACTION = 'demo_gap_fill.run'
TASK_MAP_ACTION = 'demo_gap_fill.task_map'
_PROCESS_TOKEN = secrets.token_hex(16)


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


def _sqlite_target(name):
    """Return (resolved_path, file_id) or (None, None) for in-memory SQLite."""
    if name == ':memory:':
        return None, None
    if name.startswith('file:'):
        parsed = urlparse(name)
        query = parse_qs(parsed.query)
        mode = (query.get('mode') or [''])[0]
        if mode == 'memory':
            return None, None
        raw_path = parsed.path or parsed.netloc
        path_value = unquote(raw_path)
        if path_value in (':memory:', ''):
            return None, None
    else:
        path_value = name
    path = Path(path_value).resolve()
    try:
        stat = path.stat()
    except OSError:
        return str(path), None
    return str(path), f'{stat.st_dev}:{stat.st_ino}'


def database_instance_identity(db_connection):
    """Return the validated physical database identity used by manifests."""
    vendor = db_connection.vendor
    if vendor == 'postgresql':
        db_connection.ensure_connection()
        info = db_connection.connection.info
        identity = {
            'vendor': 'postgresql',
            'database': str(info.dbname),
            'host': str(info.host or ''),
            'port': int(info.port),
        }
        try:
            with db_connection.cursor() as cursor:
                cursor.execute('SELECT system_identifier FROM pg_control_data()')
                row = cursor.fetchone()
            if row and row[0] is not None:
                identity['system_id'] = str(row[0])
        except Exception:
            # Without a verifiable cluster identifier, manifests remain untrusted
            # and reconciliation will keep them instead of guessing ownership.
            pass
        return identity
    if vendor == 'sqlite':
        name = str(db_connection.settings_dict['NAME'])
        path, file_id = _sqlite_target(name)
        if path is None:
            return {
                'vendor': 'sqlite',
                'database': name,
                'memory': True,
                'process_token': _PROCESS_TOKEN,
            }
        identity = {'vendor': 'sqlite', 'database': path}
        if file_id:
            identity['file_id'] = file_id
        return identity
    raise ValueError(f'Unsupported database vendor for gap-fill identity: {vendor!r}')


def _manifest_instance(data):
    stored = data.get('database_instance')
    if isinstance(stored, dict):
        return stored
    # Legacy manifests from before the identity binding are promoted only when
    # their old top-level fields are complete. They still lack the new verifiable
    # file/cluster identity and will be kept by the matcher.
    vendor = data.get('database_vendor')
    name = data.get('database_name')
    host = data.get('database_host') or ''
    port = data.get('database_port')
    if vendor == 'postgresql' and name and host and port:
        return {'vendor': 'postgresql', 'database': name, 'host': host, 'port': int(port)}
    if vendor == 'sqlite' and name:
        # Legacy manifests recorded only the normalized path. Do not synthesize
        # file identity from the current filesystem: without recorded file_id
        # (or process token for memory DBs) the manifest must be kept.
        path, _ = _sqlite_target(name)
        if path is None:
            return {'vendor': 'sqlite', 'database': name, 'memory': True}
        return {'vendor': 'sqlite', 'database': path}
    return None


def instance_identity_matches(stored, current):
    if not isinstance(stored, dict) or not isinstance(current, dict):
        return False
    if stored.get('vendor') != current.get('vendor'):
        return False
    if stored.get('database') != current.get('database'):
        return False
    if current.get('vendor') == 'postgresql':
        # Host/port alone cannot distinguish clusters behind the same proxy.
        # Require a verifiable cluster identifier on both sides.
        return bool(
            stored.get('system_id')
            and current.get('system_id')
            and stored.get('system_id') == current.get('system_id')
        )
    if current.get('vendor') == 'sqlite':
        if stored.get('memory') or current.get('memory'):
            return bool(
                stored.get('memory')
                and current.get('memory')
                and stored.get('process_token')
                and stored.get('process_token') == current.get('process_token')
            )
        if not stored.get('file_id') or not current.get('file_id'):
            return False
        return stored.get('file_id') == current.get('file_id')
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


def record_run_marker(organization_id, run_id, *, manifest_path=None):
    """Persist the run marker in the caller's DB transaction."""
    from mzs.access.models import AccessAudit

    return AccessAudit.objects.create(
        organization_id=organization_id,
        actor=None,
        action=RUN_MARKER_ACTION,
        object_id=organization_id,
        before=None,
        after={
            'run_id': run_id,
            'status': 'committed',
            'manifest_path': str(manifest_path) if manifest_path else None,
        },
        access_version=1,
    )


def run_marker_exists(organization_id, run_id):
    from mzs.access.models import AccessAudit

    rows = AccessAudit.objects.filter(
        organization_id=organization_id, action=RUN_MARKER_ACTION
    ).values_list('after', flat=True)
    return any(
        isinstance(after, dict) and after.get('run_id') == run_id for after in rows
    )


def record_task_map(organization_id, project_id, corpus_key, task_ids):
    """Persist the first-run task PK mapping in the caller's transaction."""
    from mzs.access.models import AccessAudit

    return AccessAudit.objects.create(
        organization_id=organization_id,
        actor=None,
        action=TASK_MAP_ACTION,
        object_id=project_id,
        before=None,
        after={
            'corpus_key': corpus_key,
            'project_id': project_id,
            'task_ids': {str(key): value for key, value in task_ids.items()},
        },
        access_version=1,
    )


def load_task_maps(organization_id):
    from mzs.access.models import AccessAudit

    maps = {}
    rows = AccessAudit.objects.filter(
        organization_id=organization_id, action=TASK_MAP_ACTION
    ).order_by('pk')
    for after in rows.values_list('after', flat=True):
        if not isinstance(after, dict):
            continue
        corpus_key = after.get('corpus_key')
        task_ids = after.get('task_ids')
        if corpus_key and isinstance(task_ids, dict):
            maps[corpus_key] = {
                'project_id': after.get('project_id'),
                'task_ids': task_ids,
            }
    return maps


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
        data = {
            'schema_version': 3,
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


def probe_manifest_commit(manifest, expected_instance, *, timeout=None):
    """Reconnect under the shared lock and determine whether the run committed.

    Returns ``committed``, ``rolled_back`` or ``unknown``.  A missing/unreachable
    connection, lock timeout, or identity mismatch is always ``unknown`` so callers
    keep files and the manifest.
    """
    from django.conf import settings

    timeout = timeout if timeout is not None else getattr(settings, 'MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS', 5)
    organization_id = manifest.data.get('organization_id')
    run_id = manifest.data.get('run_id')
    root_path = root()
    try:
        with gap_fill_lock(root_path, timeout=timeout):
            try:
                connection.close()
                connection.ensure_connection()
                actual = database_instance_identity(connection)
                if not instance_identity_matches(expected_instance, actual):
                    return 'unknown'
                key = gap_advisory_key(expected_instance, organization_id)
                locked = False
                if connection.vendor == 'postgresql':
                    acquire_pg_session_lock(connection, key, timeout=timeout)
                    locked = True
                try:
                    if run_marker_exists(organization_id, run_id):
                        return 'committed'
                    if _keys_referenced(manifest.all_keys()):
                        return 'committed'
                    return 'rolled_back'
                finally:
                    if locked:
                        try:
                            release_pg_session_lock(connection, key)
                        except Exception:
                            connection.close()
            except GapLockTimeout:
                return 'unknown'
            except Exception:
                return 'unknown'
    except GapLockTimeout:
        return 'unknown'


def reconcile_manifests(
    *, organization_id, database_name=None, database_vendor=None, database_instance=None
):
    """Clean uncommitted journals left by an interrupted process.

    A journal is only eligible for cleanup when its recorded physical database
    instance identity matches the verified current instance and no persistent
    run marker or delivery reference proves a commit.  Missing or mismatched
    identity is kept and reported instead of guessed.
    """
    from django.conf import settings

    timeout = getattr(settings, 'MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS', 5)
    with gap_fill_lock(root(), timeout=timeout):
        return _reconcile_manifests(
            organization_id=organization_id,
            database_name=database_name,
            database_vendor=database_vendor,
            database_instance=database_instance,
        )


def _reconcile_manifests(
    *, organization_id, database_name=None, database_vendor=None, database_instance=None
):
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
        if (
            data.get('status') == 'committed'
            or run_marker_exists(organization_id, run_id)
            or _keys_referenced(keys)
        ):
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
