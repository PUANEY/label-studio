"""Disk journal for demo gap-fill artifacts.

The journal lets the outer management command compensate every file staged by a run,
and leaves a reconcilable manifest if the process is interrupted before cleanup.
"""

import ctypes
import ctypes.util
import json
import logging
import os
import sqlite3
import struct
import sys
import secrets
import stat
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from django.core.management.base import CommandError
from django.db import connection, DatabaseError, transaction
from mzs.demo_artifacts import remove_artifacts
from mzs.delivery.storage import root
from mzs.demo_gap_lock import (
    acquire_pg_transaction_lock,
    gap_advisory_key,
    gap_fill_lock,
    acquire_pg_session_lock,
    release_pg_session_lock,
    GapLockTimeout,
)

logger = logging.getLogger(__name__)

MANIFEST_DIR_NAME = '.mzs-gap-fill-runs'
ROOT_OWNER_FILENAME = '.root-owner'
ROOT_OWNER_ACTION = 'demo_gap_fill.root_owner'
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


def _sqlite_connection_path(db_connection):
    """Return the path reported by the live SQLite connection, if available."""
    if not hasattr(db_connection, 'cursor'):
        return None
    try:
        db_connection.ensure_connection()
        with db_connection.cursor() as cursor:
            cursor.execute('PRAGMA database_list')
            rows = cursor.fetchall()
        for _seq, name, filename in rows:
            if name == 'main':
                return filename or None
    except Exception:
        return None
    return None


def _postgres_identity(db_connection):
    identity = {
        'vendor': 'postgresql',
        'database': str(db_connection.settings_dict.get('NAME') or ''),
        'host': str(db_connection.settings_dict.get('HOST') or ''),
        'port': int(db_connection.settings_dict.get('PORT') or 0),
    }
    try:
        db_connection.ensure_connection()
        info = db_connection.connection.info
        identity['database'] = str(info.dbname)
        identity['host'] = str(info.host or '')
        identity['port'] = int(info.port)
    except Exception:
        pass
    errors = []
    try:
        with db_connection.cursor() as cursor:
            cursor.execute('SELECT system_identifier FROM pg_control_system()')
            row = cursor.fetchone()
        if not row or row[0] is None:
            raise RuntimeError('pg_control_system() returned no system_identifier')
        identity['system_id'] = str(row[0])
    except Exception as exc:  # permissions or unsupported function
        errors.append(f'pg_control_system(): {exc}')
    try:
        with db_connection.cursor() as cursor:
            cursor.execute(
                'SELECT pg_is_in_recovery(), '
                '(SELECT timeline_id FROM pg_control_checkpoint()), '
                '(SELECT oid FROM pg_database WHERE datname = current_database())'
            )
            row = cursor.fetchone()
        if not row or row[0] is None or row[1] is None or row[2] is None:
            raise RuntimeError('recovery/database identity returned no evidence')
        identity['in_recovery'] = bool(row[0])
        identity['timeline_id'] = int(row[1])
        identity['database_oid'] = int(row[2])
        if identity.get('system_id') is not None:
            identity['recovery_generation'] = (
                f"{identity['system_id']}:{identity['timeline_id']}:{identity['database_oid']}"
            )
    except Exception as exc:
        errors.append(f'pg recovery identity: {exc}')
    if errors:
        identity['identity_error'] = '; '.join(errors)
        identity['complete'] = False
    else:
        identity['complete'] = bool(
            identity.get('system_id') is not None
            and identity.get('database_oid') is not None
            and identity.get('recovery_generation')
        )
    return identity


def _sqlite_open_file_descriptors():
    """Return [(fd, 'dev:inode')] for open regular files in this process."""
    fd_dir = Path('/proc/self/fd') if os.path.exists('/proc/self/fd') else Path('/dev/fd')
    try:
        names = os.listdir(fd_dir)
    except OSError:
        return []
    candidates = []
    for name in names:
        try:
            fd = int(name)
        except ValueError:
            continue
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                continue
        except OSError:
            continue
        candidates.append((fd, f'{st.st_dev}:{st.st_ino}'))
    return candidates


def _macho_main_symbol_address(symbol_name):
    """Resolve a static symbol from the main Mach-O executable (cached by caller)."""
    if sys.platform != 'darwin':
        return None
    try:
        libc = ctypes.CDLL(None)
        libc._dyld_get_image_header.argtypes = [ctypes.c_uint32]
        libc._dyld_get_image_header.restype = ctypes.c_void_p
        header = libc._dyld_get_image_header(0)
        data = open(os.path.realpath(sys.executable), 'rb').read()
        (magic, _cputype, _cpusubtype, _filetype, ncmds,
         _sizeofcmds, _flags, _reserved) = struct.unpack_from('<IIIIIIII', data, 0)
        if magic != 0xFEEDFACF:
            return None
        offset = 32
        symtab = None
        text_vmaddr = None
        for _ in range(ncmds):
            cmd, cmdsize = struct.unpack_from('<II', data, offset)
            if cmd == 0x19:  # LC_SEGMENT_64
                segname = data[offset + 8:offset + 24].split(b'\x00', 1)[0].decode('ascii', 'replace')
                vmaddr = struct.unpack_from('<Q', data, offset + 24)[0]
                if segname == '__TEXT':
                    text_vmaddr = vmaddr
            elif cmd == 0x2:  # LC_SYMTAB
                symtab = struct.unpack_from('<IIII', data, offset + 8)
            offset += cmdsize
        if not symtab or text_vmaddr is None:
            return None
        symoff, nsyms, stroff, _strsize = symtab
        for index in range(nsyms):
            n_strx, _n_type, _n_sect, _n_desc, n_value = struct.unpack_from(
                '<IBBHQ', data, symoff + index * 16
            )
            if not n_strx:
                continue
            end = data.find(b'\x00', stroff + n_strx)
            if end < 0:
                continue
            name = data[stroff + n_strx:end].decode('ascii', 'replace')
            if name == symbol_name:
                return header - text_vmaddr + n_value
    except Exception:
        return None
    return None


_SQLITE_FILE_CONTROL = None
_SQLITE_FILE_CONTROL_LOOKED_UP = False


def _sqlite_file_control_function():
    """Return a callable sqlite3_file_control with the matching runtime library."""
    global _SQLITE_FILE_CONTROL, _SQLITE_FILE_CONTROL_LOOKED_UP
    if _SQLITE_FILE_CONTROL_LOOKED_UP:
        return _SQLITE_FILE_CONTROL
    _SQLITE_FILE_CONTROL_LOOKED_UP = True
    for loader in (
        lambda: ctypes.CDLL(None),
        lambda: ctypes.CDLL(ctypes.util.find_library('sqlite3')),
    ):
        try:
            library = loader()
            if not hasattr(library, 'sqlite3_file_control'):
                continue
            if hasattr(library, 'sqlite3_libversion'):
                library.sqlite3_libversion.restype = ctypes.c_char_p
                runtime = library.sqlite3_libversion()
                expected = getattr(sqlite3, 'sqlite_version', None)
                if expected and runtime and runtime.decode('ascii', 'replace') != expected:
                    # A different libsqlite3 instance than the one backing the
                    # sqlite3 module; passing a sqlite3* to it is unsafe.
                    continue
            function = library.sqlite3_file_control
            function.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_void_p,
            ]
            function.restype = ctypes.c_int
            _SQLITE_FILE_CONTROL = function
            return _SQLITE_FILE_CONTROL
        except Exception:
            continue
    if sys.platform == 'darwin':
        address = _macho_main_symbol_address('_sqlite3_file_control')
        if address:
            try:
                _SQLITE_FILE_CONTROL = ctypes.CFUNCTYPE(
                    ctypes.c_int,
                    ctypes.c_void_p,
                    ctypes.c_char_p,
                    ctypes.c_int,
                    ctypes.c_void_p,
                )(address)
            except Exception:
                _SQLITE_FILE_CONTROL = None
    return _SQLITE_FILE_CONTROL


_SQLITE_HANDLE_LAYOUT_LOCK = threading.Lock()
_SQLITE_HANDLE_LAYOUT = None


def _sqlite_file_pointer(raw_connection):
    """Return the sqlite3_file* for the main database of a live connection."""
    if sys.implementation.name != 'cpython' or ctypes is None:
        return None
    if not isinstance(raw_connection, sqlite3.Connection):
        return None
    ptr_size = ctypes.sizeof(ctypes.c_void_p)
    db_ptr = ctypes.c_void_p.from_address(id(raw_connection) + 2 * ptr_size).value
    if not db_ptr:
        return None
    function = _sqlite_file_control_function()
    if function is None:
        return None
    file_ptr = ctypes.c_void_p()
    rc = function(
        db_ptr,
        b'main',
        7,  # SQLITE_FCNTL_FILE_POINTER
        ctypes.cast(ctypes.byref(file_ptr), ctypes.c_void_p),
    )
    if rc != 0 or not file_ptr.value:
        return None
    return file_ptr.value


def _sqlite_calibrated_unix_layout():
    """Calibrate the VFS file layout against a private temp SQLite handle.

    We do not guess an fd by scanning the target connection's sqlite3_file.
    Instead, open a private temp DB, identify its real fd via /dev/fd, verify
    the unix VFS method table and locate the descriptor field once.  A target
    connection is accepted only when its sqlite3_file uses the same method
    table, and the descriptor is read at that verified offset.
    """
    global _SQLITE_HANDLE_LAYOUT
    if _SQLITE_HANDLE_LAYOUT is not None:
        return _SQLITE_HANDLE_LAYOUT or None
    with _SQLITE_HANDLE_LAYOUT_LOCK:
        if _SQLITE_HANDLE_LAYOUT is not None:
            return _SQLITE_HANDLE_LAYOUT or None
        result = None
        try:
            with tempfile.TemporaryDirectory(prefix='mzs-sqlite-layout-') as tmp:
                probe_path = Path(tmp) / 'probe.db'
                probe = sqlite3.connect(str(probe_path))
                try:
                    probe.execute('CREATE TABLE probe (value INTEGER)')
                    probe.commit()
                    st = probe_path.stat()
                    target_id = f'{st.st_dev}:{st.st_ino}'
                    fds = [
                        fd
                        for fd, file_id in _sqlite_open_file_descriptors()
                        if file_id == target_id
                    ]
                    if len(fds) != 1:
                        return None
                    probe_fd = fds[0]
                    file_ptr = _sqlite_file_pointer(probe)
                    if not file_ptr:
                        return None
                    methods = ctypes.c_void_p.from_address(file_ptr).value
                    if not methods:
                        return None
                    matches = []
                    for offset in range(0, 64, ctypes.sizeof(ctypes.c_void_p)):
                        try:
                            value = ctypes.c_int32.from_address(file_ptr + offset).value
                        except Exception:
                            break
                        if value == probe_fd:
                            matches.append(offset)
                    if len(matches) == 1:
                        result = (methods, matches[0])
                finally:
                    probe.close()
        except Exception:
            result = None
        _SQLITE_HANDLE_LAYOUT = result if result is not None else False
        return result


def _sqlite_handle_file_id(raw_connection):
    """Return fstat(dev:inode) for the actual live SQLite connection handle.

    No single-candidate shortcut and no scanning of the target sqlite3_file:
    only a VFS/driver handle binding verified against a private calibrated
    connection is accepted.  If the handle cannot be verified, return None so
    destructive operations refuse to rely on path stat alone.
    """
    if sys.implementation.name != 'cpython' or ctypes is None:
        return None
    if not isinstance(raw_connection, sqlite3.Connection):
        return None
    try:
        layout = _sqlite_calibrated_unix_layout()
        if not layout:
            return None
        expected_methods, fd_offset = layout
        file_ptr = _sqlite_file_pointer(raw_connection)
        if not file_ptr:
            return None
        methods = ctypes.c_void_p.from_address(file_ptr).value
        if not methods or methods != expected_methods:
            return None
        fd = ctypes.c_int32.from_address(file_ptr + fd_offset).value
        if fd <= 2:
            return None
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        return f'{st.st_dev}:{st.st_ino}'
    except Exception:
        return None


def _sqlite_database_instance_identity(db_connection):
    """Bind SQLite identity to the open connection handle, not just the path.

    ``stat(path)`` alone is wrong after an atomic swap: an already-open handle
    still points at the old inode while the path points at the new file.  Read
    the identity from the actual open SQLite file descriptor and cache it on
    the Django wrapper together with the live sqlite3 handle; a handle swap
    (or explicit reconnect) forces a fresh lookup.
    """
    db_connection.ensure_connection()
    raw = getattr(db_connection, 'connection', None)
    cached = getattr(db_connection, '_mzs_gap_sqlite_identity', None)
    if isinstance(cached, dict) and raw is not None and cached.get('raw') is raw:
        return dict(cached['identity'])
    name = str(db_connection.settings_dict['NAME'])
    live_path = _sqlite_connection_path(db_connection)
    if live_path:
        path, path_file_id = _sqlite_target(live_path)
    else:
        path, path_file_id = _sqlite_target(name)
    if path is None:
        token = getattr(db_connection, '_mzs_gap_connection_token', None)
        if token is None:
            token = secrets.token_hex(16)
            try:
                setattr(db_connection, '_mzs_gap_connection_token', token)
            except Exception:
                pass
        identity = {
            'vendor': 'sqlite',
            'database': name,
            'memory': True,
            'process_token': _PROCESS_TOKEN,
            'connection_token': token,
        }
    else:
        file_id = _sqlite_handle_file_id(raw)
        if file_id:
            identity = {
                'vendor': 'sqlite',
                'database': path,
                'complete': True,
                'file_id': file_id,
            }
        else:
            # Keep the path evidence for diagnostics/unit callers, but mark the
            # identity incomplete so no destructive path can rely on it.
            identity = {'vendor': 'sqlite', 'database': path, 'complete': False}
            if path_file_id:
                identity['file_id'] = path_file_id
            identity['identity_error'] = (
                'Could not bind the SQLite identity to the actual open connection handle; '
                'refusing destructive cleanup based on path stat alone.'
            )
    if identity.get('complete') is not False:
        try:
            setattr(db_connection, '_mzs_gap_sqlite_identity', {'raw': raw, 'identity': dict(identity)})
        except Exception:
            pass
    return identity


def database_instance_identity(db_connection):
    """Return the validated physical database identity used by manifests."""
    vendor = db_connection.vendor
    if vendor == 'postgresql':
        return _postgres_identity(db_connection)
    if vendor == 'sqlite':
        return _sqlite_database_instance_identity(db_connection)
    raise ValueError(f'Unsupported database vendor for gap-fill identity: {vendor!r}')


def refresh_connection_identity(db_connection):
    """Reconnect (unless in-memory) so identity reflects the configured path now.

    Returns ``(identity, error)``.  A connection inside an existing atomic block
    cannot be replaced safely; callers must treat that as insufficient evidence.
    """
    try:
        if db_connection.vendor == 'sqlite':
            name = str(db_connection.settings_dict.get('NAME') or '')
            if name == ':memory:' or (name.startswith('file:') and 'mode=memory' in name):
                return database_instance_identity(db_connection), None
        if db_connection.in_atomic_block:
            return (
                database_instance_identity(db_connection),
                'database connection is inside an existing transaction; a fresh connection could not be verified',
            )
        db_connection.close()
        try:
            delattr(db_connection, '_mzs_gap_sqlite_identity')
        except Exception:
            pass
        db_connection.ensure_connection()
        return database_instance_identity(db_connection), None
    except Exception as exc:
        return None, f'could not open a fresh database connection: {exc}'


def instance_reconcile_ready(identity):
    """Whether identity positively proves a writer database that may be cleaned."""
    if not isinstance(identity, dict):
        return False
    if identity.get('identity_error') or identity.get('complete') is False:
        return False
    vendor = identity.get('vendor')
    if vendor == 'postgresql':
        if not identity.get('system_id') or not identity.get('database'):
            return False
        if identity.get('in_recovery') is True:
            return False
        if not identity.get('database_oid') or not identity.get('recovery_generation'):
            return False
        return True
    if vendor == 'sqlite':
        if identity.get('memory'):
            return bool(identity.get('connection_token'))
        return bool(identity.get('database') and identity.get('file_id'))
    return False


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


def _legacy_pg_manifest_identity_matches(stored, current):
    """Verify an old PG manifest by every legacy field it actually recorded."""
    if not isinstance(stored, dict) or not isinstance(current, dict):
        return False
    if stored.get('vendor') != 'postgresql' or current.get('vendor') != 'postgresql':
        return False
    if current.get('in_recovery') is True:
        return False
    if not stored.get('system_id') or stored.get('system_id') != current.get('system_id'):
        return False
    if stored.get('database') != current.get('database'):
        return False
    if (stored.get('host') or '') != (current.get('host') or ''):
        return False
    try:
        if int(stored.get('port') or 0) != int(current.get('port') or 0):
            return False
    except (TypeError, ValueError):
        return False
    return True


def _is_legacy_pg_manifest(stored, current, data=None):
    if not isinstance(stored, dict) or stored.get('vendor') != 'postgresql':
        return False
    if not stored.get('system_id'):
        return False
    if not stored.get('recovery_generation'):
        return True
    if not stored.get('database_oid'):
        # R5 manifests predate the database OID binding.  Schema v4 test/helper
        # manifests that intentionally omit OID are not silently archived.
        return data is None or int(data.get('schema_version') or 0) < 4
    return False


def _archive_manifest_file(path, data, *, reason):
    directory = path.parent
    archive_dir = directory / 'archive'
    archive_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = archive_dir / path.name
    payload = dict(data)
    payload['status'] = 'archived'
    payload['phase'] = 'archived'
    payload['archived_at'] = datetime.now(timezone.utc).isoformat()
    payload['archive_reason'] = reason
    _atomic_write(target, payload)
    path.unlink(missing_ok=True)
    try:
        dir_fd = os.open(directory, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass
    return target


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
        if not (
            stored.get('system_id')
            and current.get('system_id')
            and stored.get('system_id') == current.get('system_id')
        ):
            return False
        if stored.get('in_recovery') is True or current.get('in_recovery') is True:
            return False
        stored_oid = stored.get('database_oid')
        current_oid = current.get('database_oid')
        if stored_oid is not None or current_oid is not None:
            if not stored_oid or not current_oid or str(stored_oid) != str(current_oid):
                return False
        stored_generation = stored.get('recovery_generation')
        current_generation = current.get('recovery_generation')
        if stored_generation is not None or current_generation is not None:
            if not stored_generation or stored_generation != current_generation:
                return False
        if 'timeline_id' in stored or 'timeline_id' in current:
            if stored.get('timeline_id') != current.get('timeline_id'):
                return False
        return True
    if current.get('vendor') == 'sqlite':
        if stored.get('memory') or current.get('memory'):
            return bool(
                stored.get('memory')
                and current.get('memory')
                and stored.get('connection_token')
                and stored.get('connection_token') == current.get('connection_token')
            )
        if not stored.get('file_id') or not current.get('file_id'):
            return False
        return stored.get('file_id') == current.get('file_id')
    return False


def root_owner_path(root_path):
    return Path(root_path) / ROOT_OWNER_FILENAME


def read_root_owner(root_path):
    path = root_owner_path(root_path)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise CommandError(f'Gap-fill delivery-root owner marker {path} is unreadable: {exc}.') from exc
    if not isinstance(data, dict) or not isinstance(data.get('database_instance'), dict):
        raise CommandError(f'Gap-fill delivery-root owner marker {path} is malformed.')
    return data


def write_root_owner(root_path, *, identity, generation, state='prepared'):
    if state not in ('prepared', 'committed', 'rolled_back'):
        raise ValueError(f'Invalid delivery-root owner state: {state!r}')
    path = root_owner_path(root_path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.stat().st_mode & 0o077:
        raise ValueError('Gap-fill delivery root must be owner-only.')
    _atomic_write(
        path,
        {
            'schema_version': 1,
            'database_instance': identity,
            'root_generation': generation,
            'transaction_state': state,
            'created_at': datetime.now(timezone.utc).isoformat(),
        },
    )


def remove_root_owner(root_path):
    try:
        root_owner_path(root_path).unlink()
    except FileNotFoundError:
        pass


def mark_root_owner_prepared(root_path):
    path = root_owner_path(root_path)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (FileNotFoundError, OSError, ValueError):
        return
    if not isinstance(data, dict) or data.get('transaction_state') == 'prepared':
        return
    data['transaction_state'] = 'prepared'
    _atomic_write(path, data)


def restore_root_owner(root_path, data):
    path = root_owner_path(root_path)
    if data is None:
        remove_root_owner(root_path)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _atomic_write(path, data)


def mark_root_owner_rolled_back(root_path):
    path = root_owner_path(root_path)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (FileNotFoundError, OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    data['transaction_state'] = 'rolled_back'
    _atomic_write(path, data)


def mark_root_owner_committed(root_path):
    path = root_owner_path(root_path)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (FileNotFoundError, OSError, ValueError):
        return
    if not isinstance(data, dict) or data.get('transaction_state') == 'committed':
        return
    data['transaction_state'] = 'committed'
    _atomic_write(path, data)


def ensure_root_owner_committed(root_path, *, identity, generation, organization_id=None):
    """Atomically restore/commit the disk owner marker after commit proof.

    A missing disk marker is only recreated when the same DB connection can see
    a matching database owner marker for the same generation.  This prevents a
    committed run whose receipt was lost from losing its disk protection, while
    refusing to invent ownership for an unrelated or restored database.
    """
    if not generation:
        raise CommandError('Cannot restore delivery-root owner marker without a root generation.')
    marker = read_root_owner(root_path)
    db_marker = load_db_root_owner(organization_id) if organization_id is not None else None
    if marker is not None:
        if not instance_identity_matches(marker.get('database_instance'), identity):
            raise CommandError(
                'Cannot restore delivery-root owner marker: marker belongs to another database instance.'
            )
        if marker.get('root_generation') != generation:
            raise CommandError(
                'Cannot restore delivery-root owner marker: root generation mismatch.'
            )
        if db_marker is not None:
            if db_marker.get('root_generation') != generation:
                raise CommandError(
                    'Cannot restore delivery-root owner marker: database marker generation mismatch.'
                )
            if not instance_identity_matches(db_marker.get('database_instance'), identity):
                raise CommandError(
                    'Cannot restore delivery-root owner marker: database marker belongs to another instance.'
                )
        mark_root_owner_committed(root_path)
        return
    if organization_id is None or db_marker is None:
        raise CommandError(
            'Cannot restore delivery-root owner marker: no database owner proof for this generation.'
        )
    if db_marker.get('root_generation') != generation:
        raise CommandError(
            'Cannot restore delivery-root owner marker: database marker generation mismatch.'
        )
    if not instance_identity_matches(db_marker.get('database_instance'), identity):
        raise CommandError(
            'Cannot restore delivery-root owner marker: database marker belongs to another instance.'
        )
    write_root_owner(root_path, identity=identity, generation=generation, state='committed')


def load_db_root_owner(organization_id):
    from mzs.access.models import AccessAudit

    row = (
        AccessAudit.objects.filter(
            organization_id=organization_id, action=ROOT_OWNER_ACTION, object_id=0
        )
        .order_by('pk')
        .first()
    )
    if row is None or not isinstance(row.after, dict):
        return None
    return row.after


def ensure_db_root_owner(organization_id, identity, generation):
    from mzs.access.models import AccessAudit

    row = (
        AccessAudit.objects.select_for_update()
        .filter(organization_id=organization_id, action=ROOT_OWNER_ACTION, object_id=0)
        .first()
    )
    if row is not None:
        after = row.after if isinstance(row.after, dict) else {}
        if after.get('root_generation') != generation:
            raise CommandError(
                'Gap-fill refused: database delivery-root owner marker conflicts with the '
                'delivery root marker; refusing to write into a possibly restored or '
                'replaced database/root pair.'
            )
        stored_identity = after.get('database_instance')
        if stored_identity is not None and not instance_identity_matches(stored_identity, identity):
            raise CommandError(
                'Gap-fill refused: database delivery-root owner marker belongs to another '
                'database instance; refusing to write into a possibly restored or replaced '
                'database/root pair.'
            )
        return row
    return AccessAudit.objects.create(
        organization_id=organization_id,
        actor=None,
        action=ROOT_OWNER_ACTION,
        object_id=0,
        before=None,
        after={
            'root_generation': generation,
            'database_instance': identity,
        },
        access_version=0,
    )


def _legacy_pg_owner_identity_matches(stored, current):
    """Match an R5 PG owner identity to the current independently verified one.

    R5 recorded system_id/timeline/recovery_generation without database_oid.  It
    is safe to upgrade only when every field it did record agrees with the
    current writer identity; this never treats a same-name rebuild as equal.
    """
    if not isinstance(stored, dict) or not isinstance(current, dict):
        return False
    if stored.get('vendor') != 'postgresql' or current.get('vendor') != 'postgresql':
        return False
    if stored.get('database_oid') is not None:
        return False
    if not stored.get('system_id') or stored.get('system_id') != current.get('system_id'):
        return False
    if not current.get('database_oid') or not current.get('recovery_generation'):
        return False
    if stored.get('database') != current.get('database'):
        return False
    if (stored.get('host') or '') != (current.get('host') or ''):
        return False
    try:
        if int(stored.get('port') or 0) != int(current.get('port') or 0):
            return False
    except (TypeError, ValueError):
        return False
    if stored.get('in_recovery') is True or current.get('in_recovery') is True:
        return False
    current_timeline = current.get('timeline_id')
    stored_timeline = stored.get('timeline_id')
    if stored_timeline is not None:
        try:
            if int(stored_timeline) != int(current_timeline or 0):
                return False
        except (TypeError, ValueError):
            return False
    stored_generation = stored.get('recovery_generation')
    if stored_generation:
        parts = str(stored_generation).split(':')
        if len(parts) != 2:
            return False
        if parts[0] != str(current.get('system_id')) or parts[1] != str(current_timeline):
            return False
    elif stored_timeline is None:
        return False
    return True


def _migrate_legacy_pg_root_owner(
    organization_id,
    root_path,
    identity,
    *,
    approved_legacy_database_oid=None,
    approval_reference=None,
):
    from mzs.access.models import AccessAudit

    if not instance_reconcile_ready(identity) or identity.get('vendor') != 'postgresql':
        return False
    try:
        root_marker = read_root_owner(root_path)
    except CommandError:
        return False
    db_marker = load_db_root_owner(organization_id)
    if not isinstance(root_marker, dict) or not isinstance(db_marker, dict):
        return False
    generation = root_marker.get('root_generation')
    if not generation or db_marker.get('root_generation') != generation:
        return False
    root_identity = root_marker.get('database_instance')
    db_identity = db_marker.get('database_instance')
    root_legacy = _legacy_pg_owner_identity_matches(root_identity, identity)
    db_legacy = _legacy_pg_owner_identity_matches(db_identity, identity)
    root_current = instance_identity_matches(root_identity, identity)
    db_current = instance_identity_matches(db_identity, identity)
    if not ((root_legacy and db_legacy) or (root_current and db_legacy) or (root_legacy and db_current)):
        return False
    row = (
        AccessAudit.objects.select_for_update()
        .filter(organization_id=organization_id, action=ROOT_OWNER_ACTION, object_id=0)
        .order_by('pk')
        .first()
    )
    if row is None or not isinstance(row.after, dict):
        return False
    if row.after.get('root_generation') != generation:
        return False
    row_identity = row.after.get('database_instance')
    row_legacy = _legacy_pg_owner_identity_matches(row_identity, identity)
    row_current = instance_identity_matches(row_identity, identity)
    if not (row_legacy or row_current):
        return False
    old_root = dict(root_marker)
    new_root = dict(root_marker)
    new_root['database_instance'] = dict(identity)
    new_root['legacy_owner_adoption'] = {
        'approved_legacy_database_oid': int(approved_legacy_database_oid),
        'approval_reference': str(approval_reference),
    }
    new_after = dict(row.after)
    new_after['database_instance'] = dict(identity)
    new_after['root_generation'] = generation
    new_after['legacy_owner_adoption'] = {
        'approved_legacy_database_oid': int(approved_legacy_database_oid),
        'approval_reference': str(approval_reference),
    }
    root_changed = not root_current
    db_changed = not row_current
    try:
        if root_changed:
            _atomic_write(root_owner_path(root_path), new_root)
        if db_changed:
            row.after = new_after
            row.save(update_fields=['after'])
    except Exception:
        try:
            if root_changed:
                _atomic_write(root_owner_path(root_path), old_root)
        except Exception:
            pass
        raise
    if root_changed or db_changed:
        logger.warning(
            'Adopted legacy R5 PostgreSQL delivery-root owner pair under approved '
            'evidence %r (old database OID %s) for organization %s generation %s.',
            approval_reference,
            approved_legacy_database_oid,
            organization_id,
            generation,
        )
    return True


def migrate_legacy_pg_root_owner(
    organization_id,
    root_path,
    identity,
    *,
    approved_legacy_database_oid=None,
    approval_reference=None,
):
    """Explicitly adopt a legacy R5 PG owner pair with independent approval evidence.

    This is never an automatic migration path.  The caller must supply an
    independently verified old database OID and an approval reference from a
    separately approved takeover plan that checked the original instance,
    history, and artifacts.  Without both, no marker is changed.
    """
    if approved_legacy_database_oid is None or not approval_reference:
        logger.warning(
            'Refusing automatic legacy PostgreSQL delivery-root owner adoption for '
            'organization %s: independent approved old database OID/evidence is required.',
            organization_id,
        )
        return False
    try:
        approved_oid = int(approved_legacy_database_oid)
    except (TypeError, ValueError):
        return False
    if approved_oid <= 0:
        return False
    if connection.in_atomic_block:
        return _migrate_legacy_pg_root_owner(
            organization_id,
            root_path,
            identity,
            approved_legacy_database_oid=approved_oid,
            approval_reference=approval_reference,
        )
    with transaction.atomic():
        return _migrate_legacy_pg_root_owner(
            organization_id,
            root_path,
            identity,
            approved_legacy_database_oid=approved_oid,
            approval_reference=approval_reference,
        )

def _manifest_statuses(root_path):
    directory = Path(root_path) / MANIFEST_DIR_NAME
    if not directory.exists():
        return []
    statuses = []
    for path in sorted(directory.glob('*.json')):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            statuses.append('unreadable')
            continue
        statuses.append(data.get('status') or 'prepared')
    return statuses


def validate_root_ownership(organization_id, root_path, identity, *, for_write):
    """Prove that this writer database owns the delivery root and its generation."""
    try:
        root_marker = read_root_owner(root_path)
    except CommandError as exc:
        return {'ok': False, 'reason': str(exc), 'generation': None, 'write_root_marker': False}
    db_marker = load_db_root_owner(organization_id)
    if root_marker is None and db_marker is None:
        if for_write:
            if not instance_reconcile_ready(identity):
                return {
                    'ok': False,
                    'reason': (
                        'Cannot verify the database instance identity from this connection; '
                        'refusing to write gap-fill artifacts.'
                    ),
                    'generation': None,
                    'write_root_marker': False,
                }
            return {
                'ok': True,
                'reason': None,
                'generation': uuid.uuid4().hex,
                'write_root_marker': True,
            }
        return {'ok': True, 'reason': None, 'generation': None, 'write_root_marker': False}
    if root_marker is None:
        db_identity = db_marker.get('database_instance') if isinstance(db_marker, dict) else None
        if not instance_identity_matches(db_identity, identity):
            return {
                'ok': False,
                'reason': (
                    'Delivery root has a database owner marker that does not match the '
                    'verified database instance; refusing to use this root.'
                ),
                'generation': None,
                'write_root_marker': False,
            }
        generation = db_marker.get('root_generation')
        if not generation:
            return {
                'ok': False,
                'reason': 'Database delivery-root owner marker has no generation evidence.',
                'generation': None,
                'write_root_marker': False,
            }
        if for_write:
            return {
                'ok': False,
                'reason': (
                    'Delivery-root owner marker is missing while the database owner '
                    'marker exists; refusing to write without both ownership proofs.'
                ),
                'generation': generation,
                'write_root_marker': False,
            }
        return {
            'ok': True,
            'reason': None,
            'generation': generation,
            'write_root_marker': False,
        }
    root_identity = root_marker.get('database_instance')
    root_generation = root_marker.get('root_generation')
    if not root_generation or not instance_identity_matches(root_identity, identity):
        return {
            'ok': False,
            'reason': (
                'Delivery root owner marker does not match the verified database instance '
                'or generation; refusing to clean or write gap-fill artifacts.'
            ),
            'generation': None,
            'write_root_marker': False,
        }
    if not instance_reconcile_ready(identity):
        return {
            'ok': False,
            'reason': (
                'Database instance identity is incomplete, unavailable, or is a recovery '
                'replica; keeping gap-fill artifacts.'
            ),
            'generation': None,
            'write_root_marker': False,
        }
    if db_marker is None:
        if for_write:
            if root_marker.get('transaction_state') == 'committed':
                return {
                    'ok': False,
                    'reason': (
                        'Delivery root has a committed owner marker but the database owner '
                        'marker is missing; refusing to automatically rebuild ownership for '
                        'a committed root.'
                    ),
                    'generation': None,
                    'write_root_marker': False,
                }
            if _manifest_statuses(root_path):
                return {
                    'ok': False,
                    'reason': (
                        'Delivery root has a gap-fill owner marker but the database has no '
                        'owner marker while manifests exist; refusing to write. Reconcile '
                        'or restore the matching database/root pair first.'
                    ),
                    'generation': None,
                    'write_root_marker': False,
                }
            return {
                'ok': True,
                'reason': None,
                'generation': root_generation,
                'write_root_marker': False,
            }
        statuses = _manifest_statuses(root_path)
        if any(status in ('committed', 'commit_unknown', 'unreadable') for status in statuses):
            return {
                'ok': False,
                'reason': (
                    'Delivery root has committed/unknown gap-fill manifests but the database '
                    'has no matching owner marker; keeping all artifacts.'
                ),
                'generation': None,
                'write_root_marker': False,
            }
        if root_marker.get('transaction_state') != 'rolled_back':
            return {
                'ok': False,
                'reason': (
                    'Delivery root has a prepared gap-fill marker without a database owner '
                    'marker and no recorded rollback; keeping all artifacts.'
                ),
                'generation': None,
                'write_root_marker': False,
            }
        return {
            'ok': True,
            'reason': None,
            'generation': root_generation,
            'write_root_marker': False,
        }
    db_identity = db_marker.get('database_instance') if isinstance(db_marker, dict) else None
    db_generation = db_marker.get('root_generation')
    if (
        not instance_identity_matches(db_identity, identity)
        or not db_generation
        or db_generation != root_generation
    ):
        return {
            'ok': False,
            'reason': (
                'Database delivery-root owner marker does not match the delivery root '
                'marker; refusing to clean or write gap-fill artifacts.'
            ),
            'generation': None,
            'write_root_marker': False,
        }
    return {
        'ok': True,
        'reason': None,
        'generation': root_generation,
        'write_root_marker': False,
    }


def find_db_root_owner_for_root_marker(root_marker, identity):
    """Find a DB owner marker visible on this connection for the disk marker."""
    from mzs.access.models import AccessAudit

    generation = root_marker.get('root_generation') if isinstance(root_marker, dict) else None
    if not generation:
        return None
    rows = AccessAudit.objects.filter(action=ROOT_OWNER_ACTION, object_id=0).values_list(
        'after', flat=True
    )
    for after in rows:
        if not isinstance(after, dict):
            continue
        if after.get('root_generation') != generation:
            continue
        if instance_identity_matches(after.get('database_instance'), identity):
            return after
    return None


def _collector_manifest_guards(root_path, identity, root_generation):
    """Read all active gap-fill manifests while the root lock is held.

    Ordinary collection must never treat file age as transaction finality.  A
    valid manifest protects every planned/artifact key from collection; an
    unreadable, identity-unknown, generation-mismatched, or pending manifest
    rejects the whole collection.
    """
    directory = Path(root_path) / MANIFEST_DIR_NAME
    if not directory.exists():
        return set(), False
    protected_keys = set()
    has_active = False
    allowed_statuses = {
        'running', 'committed', 'commit_unknown', 'cleanup_failed',
        'interrupted', 'rolled_back',
    }
    allowed_phases = {
        'building', 'commit_prepared', 'committed', 'commit_unknown',
        'cleanup_failed', 'rolled_back', 'interrupted',
    }
    for path in sorted(directory.glob('*.json')):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise CommandError(
                f'Cannot collect deliveries: gap-fill manifest {path.name} is unreadable; '
                'refusing collection.'
            ) from exc
        if not isinstance(data, dict):
            raise CommandError(
                f'Cannot collect deliveries: gap-fill manifest {path.name} is malformed; '
                'refusing collection.'
            )
        manifest_identity = _manifest_instance(data)
        if not isinstance(manifest_identity, dict) or not instance_identity_matches(
            manifest_identity, identity
        ):
            raise CommandError(
                f'Cannot collect deliveries: gap-fill manifest {path.name} has unknown or '
                'mismatched database identity; refusing collection.'
            )
        if not root_generation or data.get('root_generation') != root_generation:
            raise CommandError(
                f'Cannot collect deliveries: gap-fill manifest {path.name} has missing or '
                'mismatched root generation; refusing collection.'
            )
        status = str(data.get('status') or '').strip().lower()
        phase = str(data.get('phase') or '').strip().lower()
        if (
            not status
            or not phase
            or status in {'pending', 'prepared'}
            or phase == 'pending'
            or status not in allowed_statuses
            or phase not in allowed_phases
        ):
            raise CommandError(
                f'Cannot collect deliveries: gap-fill manifest {path.name} is in pending or '
                'unknown state; refusing collection.'
            )
        if status not in {'rolled_back', 'interrupted'} or phase not in {
            'rolled_back', 'interrupted'
        }:
            has_active = True
        for field in ('planned_keys', 'artifact_keys'):
            values = data.get(field) or {}
            if not isinstance(values, dict):
                raise CommandError(
                    f'Cannot collect deliveries: gap-fill manifest {path.name} has malformed '
                    f'{field}; refusing collection.'
                )
            for key in values:
                if not isinstance(key, str) or not key:
                    raise CommandError(
                        f'Cannot collect deliveries: gap-fill manifest {path.name} has an '
                        'invalid artifact key; refusing collection.'
                    )
                protected_keys.add(key)
    return protected_keys, has_active


@contextmanager
def verified_delivery_root(organization_id, root_path, *, timeout=None):
    """Hold the shared root lock while a destructive collector verifies ownership.

    The connection is reopened under the lock so an old SQLite handle cannot
    query a different database than the disk owner marker.  For a gap-managed
    root, both the disk owner and the DB owner visible on this same connection
    must match the current physical instance, generation, and committed state.
    """
    from django.conf import settings

    timeout = timeout if timeout is not None else getattr(settings, 'MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS', 5)
    root_path = Path(root_path)
    with gap_fill_lock(root_path, timeout=timeout):
        identity, refresh_error = refresh_connection_identity(connection)
        if identity is None:
            raise CommandError(
                f'Cannot verify delivery root ownership with a fresh connection: {refresh_error}'
            )
        if not instance_reconcile_ready(identity):
            raise CommandError(
                'Cannot verify a writable database instance identity for ordinary collection.'
            )
        root_marker = read_root_owner(root_path)
        directory = root_path / MANIFEST_DIR_NAME
        has_manifests = directory.exists() and any(directory.glob('*.json'))
        if root_marker is None:
            db_marker = (
                load_db_root_owner(organization_id) if organization_id is not None else None
            )
            if db_marker is not None:
                raise CommandError(
                    'Delivery-root owner marker is missing while the database owner marker '
                    'exists; refusing ordinary collection.'
                )
            if has_manifests:
                raise CommandError(
                    'Gap-fill manifests exist without delivery-root ownership markers; '
                    'refusing ordinary collection.'
                )
            yield {
                'managed': False,
                'identity': identity,
                'generation': None,
                'protected_keys': set(),
                'has_active_manifests': False,
            }
            return
        db_marker = (
            load_db_root_owner(organization_id)
            if organization_id is not None
            else find_db_root_owner_for_root_marker(root_marker, identity)
        )
        if db_marker is None:
            raise CommandError(
                'Delivery-root owner marker exists but the database owner marker is missing '
                'on this connection; refusing ordinary collection.'
            )
        if not instance_identity_matches(root_marker.get('database_instance'), identity):
            raise CommandError(
                'Delivery-root owner marker does not match the freshly opened database connection.'
            )
        if not instance_identity_matches(db_marker.get('database_instance'), identity):
            raise CommandError(
                'Database delivery-root owner marker does not match the freshly opened connection.'
            )
        root_generation = root_marker.get('root_generation')
        db_generation = db_marker.get('root_generation')
        if not root_generation or not db_generation or root_generation != db_generation:
            raise CommandError(
                'Delivery-root and database owner markers do not share the same generation.'
            )
        if root_marker.get('transaction_state') != 'committed':
            raise CommandError(
                'Delivery-root owner marker is not committed; refusing ordinary collection.'
            )
        protected_keys, has_active_manifests = _collector_manifest_guards(
            root_path, identity, root_generation
        )
        yield {
            'managed': True,
            'identity': identity,
            'generation': root_generation,
            'root_marker': root_marker,
            'db_marker': db_marker,
            'protected_keys': protected_keys,
            'has_active_manifests': has_active_manifests,
        }


def cleanup_root_owner_if_unowned(root_path, organization_id, *, identity=None, generation=None):
    """Remove root ownership only when this database provably owns a non-committed root.

    A root marker belonging to another database instance is never removed here,
    even when there are no manifests.  A committed root marker is also kept when
    its DB marker is missing; only a matching prepared/rolled-back first run may
    be cleaned after the DB owner is gone.
    """
    directory = Path(root_path) / MANIFEST_DIR_NAME
    if any(directory.glob('*.json')):
        return
    if load_db_root_owner(organization_id) is not None:
        return
    try:
        marker = read_root_owner(root_path)
    except CommandError:
        return
    if marker is None:
        _remove_dir_if_empty(directory)
        return
    if identity is None:
        try:
            identity = database_instance_identity(connection)
        except Exception:
            return
    if not instance_identity_matches(marker.get('database_instance'), identity):
        # Wrong database (for example B reconciling A's root with no manifests):
        # do not touch the marker or even remove the manifest directory.
        return
    if generation is not None and marker.get('root_generation') != generation:
        return
    if marker.get('transaction_state') == 'committed':
        return
    remove_root_owner(root_path)
    _remove_dir_if_empty(directory)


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


def record_run_marker(organization_id, run_id, *, manifest_path=None, root_generation=None):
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
            'root_generation': root_generation,
        },
        access_version=1,
    )


def load_run_marker(organization_id, run_id):
    from mzs.access.models import AccessAudit

    rows = AccessAudit.objects.filter(
        organization_id=organization_id, action=RUN_MARKER_ACTION
    ).values_list('after', flat=True)
    for after in rows:
        if isinstance(after, dict) and after.get('run_id') == run_id:
            return after
    return None


def run_marker_exists(organization_id, run_id):
    return load_run_marker(organization_id, run_id) is not None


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
        root_generation=None,
    ):
        directory = _manifest_root()
        run_id = uuid.uuid4().hex
        path = directory / f'{run_id}.json'
        if root_generation is None:
            try:
                marker = read_root_owner(root())
            except Exception:
                marker = None
            root_generation = marker.get('root_generation') if isinstance(marker, dict) else None
        if not root_generation:
            # Test/helper manifests still need a generation for cleanup proof;
            # real fills always pass the verified root generation explicitly.
            root_generation = uuid.uuid4().hex
        data = {
            'schema_version': 4,
            'run_id': run_id,
            'organization_id': organization_id,
            'database_name': database_name,
            'database_vendor': database_vendor,
            'database_host': database_host or '',
            'database_port': database_port,
            'database_instance': database_instance,
            'root_generation': root_generation,
            'pid': os.getpid(),
            'started_at': datetime.now(timezone.utc).isoformat(),
            'status': 'running',
            'phase': 'building',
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

    def mark_commit_prepared(self):
        self.data['phase'] = 'commit_prepared'
        self.data['commit_prepared_at'] = datetime.now(timezone.utc).isoformat()
        self._write()

    def mark_committed(self):
        self.data['status'] = 'committed'
        self.data['phase'] = 'committed'
        self.data['committed_at'] = datetime.now(timezone.utc).isoformat()
        self._write()

    def mark_commit_unknown(self, error):
        self.data['status'] = 'commit_unknown'
        self.data['phase'] = 'commit_unknown'
        self.data['commit_error'] = str(error)
        self.data['commit_unknown_at'] = datetime.now(timezone.utc).isoformat()
        self._write()

    def mark_cleanup_failed(self, error):
        self.data['status'] = 'cleanup_failed'
        self.data['phase'] = 'cleanup_failed'
        self.data['cleanup_error'] = str(error)
        self._write()

    def _write(self):
        _atomic_write(self.path, self.data)

    def remove(self):
        try:
            self.path.unlink(missing_ok=True)
        finally:
            cleanup_root_owner_if_unowned(
                root(),
                self.data.get('organization_id'),
                identity=self.data.get('database_instance'),
                generation=self.data.get('root_generation'),
            )

    def cleanup(self, *, keep_manifest=False):
        try:
            remove_artifacts(self.all_keys())
        except Exception as exc:
            self.mark_cleanup_failed(exc)
            raise
        if keep_manifest:
            self.data['status'] = 'interrupted'
            self.data['phase'] = 'rolled_back'
            self._write()
        else:
            self.remove()
            cleanup_root_owner_if_unowned(
                root(),
                self.data.get('organization_id'),
                identity=self.data.get('database_instance'),
                generation=self.data.get('root_generation'),
            )


def probe_manifest_commit(manifest, expected_instance, *, timeout=None):
    """Reconnect under the shared lock and determine whether the run committed.

    Returns ``committed``, ``rolled_back`` or ``unknown``.  A missing/unreachable
    connection, lock timeout, incomplete identity, recovery replica, or identity/
    generation mismatch is always ``unknown`` so callers keep files and manifest.
    """
    from django.conf import settings

    timeout = timeout if timeout is not None else getattr(settings, 'MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS', 5)
    organization_id = manifest.data.get('organization_id')
    run_id = manifest.data.get('run_id')
    root_path = root()
    try:
        with gap_fill_lock(root_path, timeout=timeout):
            try:
                actual, refresh_error = refresh_connection_identity(connection)
                if refresh_error:
                    logger.warning('Gap-fill commit probe kept artifacts: %s', refresh_error)
                    return 'unknown'
                if not instance_identity_matches(expected_instance, actual):
                    logger.warning(
                        'Gap-fill commit probe kept artifacts: database instance identity mismatch.'
                    )
                    return 'unknown'
                if not instance_reconcile_ready(actual):
                    logger.warning(
                        'Gap-fill commit probe kept artifacts: database instance identity '
                        'is incomplete or points at a recovery replica.'
                    )
                    return 'unknown'
                manifest_instance = _manifest_instance(manifest.data)
                if not instance_identity_matches(manifest_instance, actual):
                    logger.warning(
                        'Gap-fill commit probe kept artifacts: manifest database identity mismatch.'
                    )
                    return 'unknown'
                manifest_generation = manifest.data.get('root_generation')
                root_marker = read_root_owner(root_path)
                db_marker = load_db_root_owner(organization_id)
                if root_marker is not None:
                    if not instance_identity_matches(root_marker.get('database_instance'), actual):
                        logger.warning(
                            'Gap-fill commit probe kept artifacts: root owner marker identity mismatch.'
                        )
                        return 'unknown'
                    if (
                        manifest_generation
                        and root_marker.get('root_generation')
                        and root_marker.get('root_generation') != manifest_generation
                    ):
                        logger.warning(
                            'Gap-fill commit probe kept artifacts: root owner generation mismatch.'
                        )
                        return 'unknown'
                if db_marker is not None:
                    if not instance_identity_matches(db_marker.get('database_instance'), actual):
                        logger.warning(
                            'Gap-fill commit probe kept artifacts: database owner marker identity mismatch.'
                        )
                        return 'unknown'
                    if (
                        manifest_generation
                        and db_marker.get('root_generation')
                        and db_marker.get('root_generation') != manifest_generation
                    ):
                        logger.warning(
                            'Gap-fill commit probe kept artifacts: database owner generation mismatch.'
                        )
                        return 'unknown'
                if root_marker is None and db_marker is None and not manifest_generation:
                    logger.warning(
                        'Gap-fill commit probe kept artifacts: no generation evidence for a legacy manifest.'
                    )
                    return 'unknown'
                key = gap_advisory_key(actual, organization_id)
                locked = False
                if connection.vendor == 'postgresql':
                    acquire_pg_session_lock(connection, key, timeout=timeout)
                    locked = True
                try:
                    marker = load_run_marker(organization_id, run_id)
                    proof_generation = manifest_generation or (
                        db_marker.get('root_generation') if isinstance(db_marker, dict) else None
                    )
                    if marker is not None:
                        if (
                            manifest_generation
                            and marker.get('root_generation')
                            and marker.get('root_generation') != manifest_generation
                        ):
                            logger.warning(
                                'Gap-fill commit probe kept artifacts: run marker root '
                                'generation does not match the manifest.'
                            )
                            return 'unknown'
                        try:
                            ensure_root_owner_committed(
                                root_path,
                                identity=actual,
                                generation=proof_generation,
                                organization_id=organization_id,
                            )
                        except Exception as exc:
                            logger.warning(
                                'Gap-fill commit probe kept artifacts: could not restore '
                                'committed delivery-root owner marker: %s', exc
                            )
                            return 'unknown'
                        return 'committed'
                    if _keys_referenced(manifest.all_keys()):
                        try:
                            ensure_root_owner_committed(
                                root_path,
                                identity=actual,
                                generation=proof_generation,
                                organization_id=organization_id,
                            )
                        except Exception as exc:
                            logger.warning(
                                'Gap-fill commit probe kept artifacts: could not restore '
                                'committed delivery-root owner marker: %s', exc
                            )
                            return 'unknown'
                        return 'committed'
                    # No persistent commit proof exists on this verified writer.
                    # A prior DB owner marker may belong to an earlier committed
                    # run sharing this root generation; the run marker and delivery
                    # references for *this* run are absent, so this run rolled back.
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


def archive_legacy_manifests(organization_id, database_instance, *, timeout=None):
    """Archive verified legacy PG manifests without deleting any artifacts.

    R4-era PG manifests did not record recovery generation or database OID, so
    they cannot satisfy the current physical-identity proof.  Keep their files
    untouched, move only the manifest journal into the archive subdirectory, and
    report exactly what was archived or remains unverified.
    """
    from django.conf import settings

    timeout = timeout if timeout is not None else getattr(settings, 'MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS', 5)
    root_path = root()
    archived = []
    kept = []
    warnings = []
    if not instance_reconcile_ready(database_instance):
        directory = root_path / MANIFEST_DIR_NAME
        if directory.exists():
            for path in sorted(directory.glob('*.json')):
                try:
                    data = json.loads(path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    continue
                if data.get('organization_id') == organization_id:
                    kept.append(data.get('run_id', path.stem))
        warnings.append(
            'Cannot archive legacy manifests: current database instance identity is not a '
            'verified writable primary.'
        )
        return {'archived': archived, 'kept': kept, 'warnings': warnings}
    with gap_fill_lock(root_path, timeout=timeout):
        try:
            root_marker = read_root_owner(root_path)
        except CommandError:
            root_marker = None
        db_marker = load_db_root_owner(organization_id)
        owner_unverified = (
            (root_marker is not None and not instance_identity_matches(
                root_marker.get('database_instance'), database_instance
            ))
            or (
                db_marker is not None
                and not instance_identity_matches(
                    db_marker.get('database_instance'), database_instance
                )
            )
        )
        if owner_unverified:
            directory = root_path / MANIFEST_DIR_NAME
            if directory.exists():
                for path in sorted(directory.glob('*.json')):
                    try:
                        data = json.loads(path.read_text(encoding='utf-8'))
                    except (OSError, ValueError):
                        continue
                    if data.get('organization_id') == organization_id:
                        kept.append(data.get('run_id', path.stem))
            warnings.append(
                'Cannot archive legacy manifests: delivery-root ownership is not verifiable '
                'for the current database instance; read-only report only. A separately '
                'approved takeover/verification plan is required.'
            )
            return {'archived': archived, 'kept': kept, 'warnings': warnings}
        directory = root_path / MANIFEST_DIR_NAME
        paths = sorted(directory.glob('*.json')) if directory.exists() else []
        for path in paths:
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as exc:
                warnings.append(f'Cannot read manifest {path.name}: {exc}.')
                continue
            if data.get('organization_id') != organization_id:
                continue
            run_id = data.get('run_id', path.stem)
            stored = _manifest_instance(data)
            if not _is_legacy_pg_manifest(stored, database_instance, data):
                kept.append(run_id)
                continue
            if not _legacy_pg_manifest_identity_matches(stored, database_instance):
                kept.append(run_id)
                warnings.append(
                    f'Keeping legacy PG manifest {run_id}: its recorded database identity '
                    'does not match the current verified primary.'
                )
                continue
            _archive_manifest_file(
                path,
                data,
                reason='legacy_pg_manifest_missing_recovery_identity',
            )
            archived.append(run_id)
    return {'archived': archived, 'kept': kept, 'warnings': warnings}


def _lock_pg_organization_and_advisory(organization_id, identity, timeout):
    """Take the same PG row/advisory locks as fill, bounded by ``timeout``."""
    from django.db import DatabaseError
    from organizations.models import Organization

    deadline = time.monotonic() + timeout
    remaining = max(0.001, deadline - time.monotonic())
    with connection.cursor() as cursor:
        cursor.execute('SET LOCAL lock_timeout = %s', [f'{max(1, int(remaining * 1000))}ms'])
    try:
        Organization.objects.select_for_update().get(pk=organization_id)
    except Organization.DoesNotExist as exc:
        raise CommandError('The demo organization does not exist.') from exc
    except DatabaseError as exc:
        message = str(exc).lower()
        if 'lock timeout' in message or 'canceling statement due to lock timeout' in message:
            raise GapLockTimeout(
                'Could not acquire gap-fill organization row lock within the configured timeout.'
            ) from exc
        raise
    remaining = max(0.001, deadline - time.monotonic())
    acquire_pg_transaction_lock(
        connection, gap_advisory_key(identity, organization_id), timeout=remaining
    )


def _remove_db_root_owner(organization_id, identity, generation):
    from mzs.access.models import AccessAudit

    rows = (
        AccessAudit.objects.select_for_update()
        .filter(organization_id=organization_id, action=ROOT_OWNER_ACTION, object_id=0)
        .order_by('pk')
    )
    removed = 0
    for row in rows:
        after = row.after if isinstance(row.after, dict) else {}
        if after.get('root_generation') != generation:
            continue
        if not instance_identity_matches(after.get('database_instance'), identity):
            continue
        row.delete()
        removed += 1
    return removed


def discard_manifest(organization_id, run_id, *, database_instance=None, timeout=None):
    """Controlled operator disposal for a manifest proven not to have committed.

    This never deletes artifacts when a persistent run marker or delivery
    reference proves a commit.  On PostgreSQL it first waits for any in-flight
    fill transaction holding the organization row/advisory lock to settle, then
    re-reads owner/run/artifact evidence on the same connection before deciding.
    """
    from django.conf import settings

    timeout = timeout if timeout is not None else getattr(settings, 'MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS', 5)
    deadline = time.monotonic() + timeout
    root_path = root()
    remaining = max(0.001, deadline - time.monotonic())
    with gap_fill_lock(root_path, timeout=remaining):
        remaining = max(0.001, deadline - time.monotonic())
        identity = database_instance
        if identity is None:
            identity, refresh_error = refresh_connection_identity(connection)
            if identity is None:
                return {'discarded': None, 'warnings': [refresh_error]}
        if not instance_reconcile_ready(identity):
            return {
                'discarded': None,
                'warnings': ['Cannot discard manifest: current database identity is not a verified writer.'],
            }
        directory = root_path / MANIFEST_DIR_NAME
        path = directory / f'{run_id}.json'

        def _discard_locked():
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except FileNotFoundError:
                return {'discarded': None, 'warnings': [f'Manifest {run_id} was not found.']}
            except (OSError, ValueError) as exc:
                return {'discarded': None, 'warnings': [f'Manifest {run_id} is unreadable: {exc}.']}
            if data.get('organization_id') != organization_id:
                return {'discarded': None, 'warnings': ['Manifest belongs to another organization.']}
            if not data.get('root_generation'):
                return {
                    'discarded': None,
                    'warnings': [
                        'Refusing to discard manifest: root generation is missing; automatic artifact '
                        'deletion is not allowed for legacy manifests.'
                    ],
                }
            status = data.get('status')
            phase = data.get('phase')
            stored = _manifest_instance(data)
            if not instance_identity_matches(stored, identity):
                return {
                    'discarded': None,
                    'warnings': ['Manifest database identity does not match the verified writer.'],
                }
            keys = _manifest_keys(data)
            root_marker = read_root_owner(root_path)
            db_marker = load_db_root_owner(organization_id)
            if root_marker is None and db_marker is None:
                return {
                    'discarded': None,
                    'warnings': [
                        'Refusing to discard manifest: no delivery-root ownership evidence exists.'
                    ],
                }
            if db_marker is not None:
                if not instance_identity_matches(db_marker.get('database_instance'), identity):
                    return {
                        'discarded': None,
                        'warnings': ['Database delivery-root owner marker does not match the verified writer.'],
                    }
                if db_marker.get('root_generation') != data.get('root_generation'):
                    return {
                        'discarded': None,
                        'warnings': ['Database delivery-root owner generation does not match the manifest.'],
                    }
            if root_marker is not None:
                if not instance_identity_matches(root_marker.get('database_instance'), identity):
                    return {
                        'discarded': None,
                        'warnings': ['Delivery-root owner marker does not match the verified writer.'],
                    }
                if root_marker.get('root_generation') != data.get('root_generation'):
                    return {
                        'discarded': None,
                        'warnings': ['Delivery-root owner generation does not match the manifest.'],
                    }
                if root_marker.get('transaction_state') == 'committed' and db_marker is None:
                    return {
                        'discarded': None,
                        'warnings': [
                            'Delivery-root owner marker is committed but the database owner marker is missing; '
                            'refusing to discard artifacts without both ownership proofs.'
                        ],
                    }
            elif db_marker is not None:
                return {
                    'discarded': None,
                    'warnings': [
                        'Delivery-root owner marker is missing while the database owner marker exists.'
                    ],
                }

            commit_proven = (
                status == 'committed'
                or phase == 'committed'
                or run_marker_exists(organization_id, run_id)
                or _keys_referenced(keys)
            )
            if commit_proven:
                warning = (
                    'Refusing to discard manifest: persistent commit evidence exists; '
                    'run reconcile to retire the manifest while keeping artifacts.'
                )
                if (
                    root_marker is not None
                    and root_marker.get('transaction_state') == 'prepared'
                    and db_marker is not None
                ):
                    try:
                        mark_root_owner_committed(root_path)
                        root_marker['transaction_state'] = 'committed'
                        warning += ' Repaired the delivery-root owner marker to committed from persistent commit evidence.'
                    except Exception as exc:
                        warning += f' Could not repair the prepared delivery-root owner marker: {exc}.'
                return {'discarded': None, 'warnings': [warning]}
            if status == 'commit_unknown' or phase == 'commit_unknown':
                return {
                    'discarded': None,
                    'warnings': ['Refusing to discard a committed or commit-unknown manifest.'],
                }

            prepared_manifest = status == 'prepared' or phase in ('prepared', 'commit_prepared')
            if db_marker is not None and (
                root_marker is None
                or root_marker.get('transaction_state') != 'committed'
                or prepared_manifest
            ):
                return {
                    'discarded': None,
                    'warnings': [
                        'Refusing to discard manifest: prepared/historical ownership does not prove '
                        'the run never committed; keeping artifacts and both owner markers.'
                    ],
                }
            try:
                remove_artifacts(keys)
            except (OSError, ValueError) as exc:
                return {
                    'discarded': None,
                    'warnings': [f'Could not remove manifest artifacts: {exc}.'],
                }
            path.unlink(missing_ok=True)
            if root_marker is not None and root_marker.get('transaction_state') == 'committed':
                # A new run on an already committed root must not downgrade the
                # root ownership marker; only this run's manifest/artifacts go.
                return {'discarded': run_id, 'warnings': []}
            # First-run/prepared root disposal without a persistent DB owner:
            # remove both halves of the owner pair so ordinary collection is not
            # left permanently blocked.  Historical/persistent owners are kept
            # by the guard above.
            _remove_db_root_owner(organization_id, identity, data.get('root_generation'))
            remove_root_owner(root_path)
            _remove_dir_if_empty(directory)
            return {'discarded': run_id, 'warnings': []}

        if connection.vendor == 'postgresql':
            if connection.in_atomic_block:
                return {
                    'discarded': None,
                    'warnings': [
                        'Cannot discard manifest inside an existing database transaction; '
                        'a fresh locked connection is required.'
                    ],
                }
            try:
                with transaction.atomic():
                    _lock_pg_organization_and_advisory(organization_id, identity, remaining)
                    return _discard_locked()
            except GapLockTimeout as exc:
                return {'discarded': None, 'warnings': [str(exc)]}
            except DatabaseError as exc:
                message = str(exc).lower()
                if 'lock timeout' in message or 'canceling statement due to lock timeout' in message:
                    return {
                        'discarded': None,
                        'warnings': [
                            'Could not acquire gap-fill locks to discard manifest within the configured timeout; '
                            'artifacts were kept.'
                        ],
                    }
                raise
        return _discard_locked()

def reconcile_manifests(
    *, organization_id, database_name=None, database_vendor=None, database_instance=None,
    timeout=None, connection_refreshed=False, extra_warnings=None, read_only=False
):
    """Clean uncommitted journals left by an interrupted process.

    A journal is only eligible for cleanup when its recorded physical database
    instance identity matches the verified current instance and no persistent
    run marker or delivery reference proves a commit.  Missing or mismatched
    identity is kept and reported instead of guessed.
    """
    from django.conf import settings

    timeout = timeout if timeout is not None else getattr(settings, 'MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS', 5)
    with gap_fill_lock(root(), timeout=timeout):
        refresh_error = None
        if not connection_refreshed:
            if database_instance is None:
                database_instance, refresh_error = refresh_connection_identity(connection)
            elif connection.vendor == database_instance.get('vendor'):
                fresh, refresh_error = refresh_connection_identity(connection)
                if fresh is not None:
                    database_instance = fresh
        return _reconcile_manifests(
            organization_id=organization_id,
            database_name=database_name,
            database_vendor=database_vendor,
            database_instance=database_instance,
            refresh_error=refresh_error,
            extra_warnings=extra_warnings,
            read_only=read_only,
        )


def _reconcile_manifests(
    *, organization_id, database_name=None, database_vendor=None, database_instance=None,
    refresh_error=None, extra_warnings=None, read_only=False
):
    warnings = list(extra_warnings or [])

    def _kept_runs():
        directory = root() / MANIFEST_DIR_NAME
        kept = []
        if directory.exists():
            for path in sorted(directory.glob('*.json')):
                try:
                    data = json.loads(path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    continue
                if data.get('organization_id') == organization_id:
                    kept.append(data.get('run_id', path.stem))
        return kept

    if refresh_error:
        warnings.append(refresh_error)
        kept = _kept_runs()
        return {'cleaned': [], 'kept': kept, 'archived': [], 'scanned': len(kept), 'warnings': warnings}
    if database_instance is None:
        try:
            database_instance = database_instance_identity(connection)
        except Exception as exc:
            database_instance = None
            warnings.append(f'Could not verify database instance identity: {exc}.')
    directory = root() / MANIFEST_DIR_NAME
    paths = sorted(directory.glob('*.json')) if directory.exists() else []
    if database_instance is None or not instance_reconcile_ready(database_instance):
        reason = (
            'Database instance identity is incomplete or unavailable; keeping all '
            'gap-fill manifests and artifacts.'
        )
        if database_instance and database_instance.get('identity_error'):
            reason += f" Evidence: {database_instance['identity_error']}."
        warnings.append(reason)
        kept = _kept_runs()
        return {'cleaned': [], 'kept': kept, 'archived': [], 'scanned': len(paths), 'warnings': warnings}
    ownership = validate_root_ownership(
        organization_id, root(), database_instance, for_write=False
    )
    ownership_reason = None if ownership['ok'] else (
        ownership.get('reason') or 'Delivery root ownership could not be verified.'
    )
    if not directory.exists():
        if ownership_reason and ownership_reason not in warnings:
            warnings.append(ownership_reason)
        return {'cleaned': [], 'kept': [], 'archived': [], 'scanned': 0, 'warnings': warnings}
    cleaned = []
    kept = []
    archived = []
    scanned = 0
    for path in paths:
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
            if (
                _is_legacy_pg_manifest(stored_instance, database_instance, data)
                and _legacy_pg_manifest_identity_matches(stored_instance, database_instance)
            ):
                if not ownership.get('ok'):
                    warning = (
                        f'Keeping legacy PG manifest {run_id}: delivery-root ownership is not '
                        'verified for the current database instance; read-only report only.'
                    )
                    logger.warning(warning)
                    warnings.append(warning)
                    kept.append(run_id)
                    continue
                if not read_only:
                    _archive_manifest_file(
                        path,
                        data,
                        reason='legacy_pg_manifest_missing_recovery_identity',
                    )
                    archived.append(run_id)
                else:
                    archived.append(run_id)
                continue
            warning = (
                f'Keeping gap-fill manifest {run_id}: database instance identity '
                f'{stored_instance!r} does not match verified current instance '
                f'{database_instance!r}.'
            )
            logger.warning(warning)
            warnings.append(warning)
            kept.append(run_id)
            continue
        manifest_generation = data.get('root_generation')
        status = data.get('status')
        phase = data.get('phase')
        if not phase:
            if status == 'committed':
                phase = 'committed'
            elif status == 'commit_unknown':
                phase = 'commit_unknown'
            elif status == 'cleanup_failed':
                phase = 'cleanup_failed'
            else:
                phase = 'building'
        keys = _manifest_keys(data)
        committed_evidence = (
            status == 'committed' or run_marker_exists(organization_id, run_id) or _keys_referenced(keys)
        )
        if committed_evidence:
            if read_only:
                warning = (
                    f'Read-only reconciliation keeps committed manifest {run_id}; '
                    'no ownership marker or manifest changes were made.'
                )
                warnings.append(warning)
                kept.append(run_id)
                continue
            # Committed manifests are retired without deleting artifacts.  If
            # the disk owner marker was lost after a receipt failure, restore it
            # first from the same connection's DB owner marker and generation.
            db_marker = load_db_root_owner(organization_id)
            if not manifest_generation:
                # Legacy manifests without root_generation may only have their
                # journal retired when independent commit evidence exists.  Files
                # and ownership markers are left untouched; no ownership is inferred.
                warning = (
                    f'Retiring committed legacy manifest {run_id} without a root generation; '
                    'artifacts were kept and no delivery-root owner marker was inferred.'
                )
                logger.warning(warning)
                warnings.append(warning)
                if not read_only:
                    path.unlink(missing_ok=True)
                kept.append(run_id)
                continue
            if db_marker is None:
                warning = (
                    f'Keeping committed gap-fill manifest {run_id}: the database delivery-root '
                    'owner marker is missing; refusing to rebuild ownership for a committed root.'
                )
                logger.warning(warning)
                warnings.append(warning)
                kept.append(run_id)
                continue
            if not instance_identity_matches(db_marker.get('database_instance'), database_instance):
                warning = (
                    f'Keeping committed gap-fill manifest {run_id}: the database delivery-root '
                    'owner marker belongs to another database instance.'
                )
                logger.warning(warning)
                warnings.append(warning)
                kept.append(run_id)
                continue
            if db_marker.get('root_generation') != manifest_generation:
                warning = (
                    f'Keeping committed gap-fill manifest {run_id}: database owner generation '
                    'does not match the manifest generation.'
                )
                logger.warning(warning)
                warnings.append(warning)
                kept.append(run_id)
                continue
            try:
                ensure_root_owner_committed(
                    root(),
                    identity=database_instance,
                    generation=manifest_generation,
                    organization_id=organization_id,
                )
            except Exception as exc:
                warning = (
                    f'Keeping committed gap-fill manifest {run_id}: could not restore '
                    f'the committed delivery-root owner marker: {exc}.'
                )
                logger.warning(warning)
                warnings.append(warning)
                kept.append(run_id)
                continue
            if not read_only:
                path.unlink(missing_ok=True)
            kept.append(run_id)
            continue
        if status == 'commit_unknown' or phase == 'commit_unknown':
            warning = (
                f'Keeping gap-fill manifest {run_id}: commit result is unknown and no '
                'persistent run marker proves a rollback; keeping artifacts.'
            )
            logger.warning(warning)
            warnings.append(warning)
            kept.append(run_id)
            continue
        if phase == 'commit_prepared' or status == 'prepared':
            warning = (
                f'Keeping gap-fill manifest {run_id}: phase {phase!r}/status {status!r} '
                'cannot prove the run never entered COMMIT. Use --discard-manifest only '
                'after independently confirming no commit occurred.'
            )
            logger.warning(warning)
            warnings.append(warning)
            kept.append(run_id)
            continue
        if not manifest_generation:
            warning = (
                f'Keeping gap-fill manifest {run_id}: root generation is missing; refusing '
                'automatic artifact deletion. A separately approved recovery plan is required.'
            )
            logger.warning(warning)
            warnings.append(warning)
            kept.append(run_id)
            continue
        if ownership.get('generation') and manifest_generation != ownership.get('generation'):
            warning = (
                f'Keeping gap-fill manifest {run_id}: root generation does not match '
                'the verified delivery-root owner generation.'
            )
            logger.warning(warning)
            warnings.append(warning)
            kept.append(run_id)
            continue
        if status in ('running', 'interrupted') or phase in (
            'building', 'rolled_back', 'interrupted'
        ):
            try:
                root_marker = read_root_owner(root())
            except CommandError:
                root_marker = None
            db_marker = load_db_root_owner(organization_id)
            if root_marker is None and db_marker is None:
                if phase not in ('rolled_back', 'interrupted') and status != 'interrupted':
                    warning = (
                        f'Keeping gap-fill manifest {run_id}: delivery-root ownership evidence is '
                        'missing; refusing automatic artifact deletion.'
                    )
                    logger.warning(warning)
                    warnings.append(warning)
                    kept.append(run_id)
                    continue
            if root_marker is not None:
                if root_marker.get('transaction_state') == 'committed' and db_marker is None:
                    warning = (
                        f'Keeping gap-fill manifest {run_id}: delivery root is committed but '
                        'the database owner marker is missing; refusing automatic cleanup.'
                    )
                    logger.warning(warning)
                    warnings.append(warning)
                    kept.append(run_id)
                    continue
                if not instance_identity_matches(root_marker.get('database_instance'), database_instance):
                    warning = (
                        f'Keeping gap-fill manifest {run_id}: delivery-root owner marker '
                        'does not match the verified database instance.'
                    )
                    logger.warning(warning)
                    warnings.append(warning)
                    kept.append(run_id)
                    continue
                root_generation = root_marker.get('root_generation')
                if root_generation and root_generation != manifest_generation:
                    warning = (
                        f'Keeping gap-fill manifest {run_id}: delivery-root owner generation '
                        'does not match the manifest generation.'
                    )
                    logger.warning(warning)
                    warnings.append(warning)
                    kept.append(run_id)
                    continue
            if root_marker is None:
                if db_marker is not None:
                    warning = (
                        f'Keeping gap-fill manifest {run_id}: delivery-root owner marker is '
                        'missing while the database owner marker exists; rollback cannot be proven.'
                    )
                    logger.warning(warning)
                    warnings.append(warning)
                    kept.append(run_id)
                    continue
                # Both markers are absent, but the journal explicitly recorded a
                # rollback/interruption before any commit attempt; remaining files
                # can be cleaned without inventing ownership evidence.
            if phase not in ('building', 'rolled_back', 'interrupted'):
                warning = (
                    f'Keeping gap-fill manifest {run_id}: phase {phase!r} does not prove '
                    'the run stayed outside the commit path.'
                )
                logger.warning(warning)
                warnings.append(warning)
                kept.append(run_id)
                continue
            if read_only:
                kept.append(run_id)
                continue
            try:
                remove_artifacts(keys)
            except (OSError, ValueError) as exc:
                raise CommandError(
                    f'Gap-fill manifest {run_id} could not be reconciled automatically: {exc}.'
                ) from exc
            path.unlink(missing_ok=True)
            cleaned.append(run_id)
            if db_marker is not None:
                try:
                    if root_marker is None or root_marker.get('transaction_state') != 'committed':
                        ensure_root_owner_committed(
                            root(),
                            identity=database_instance,
                            generation=manifest_generation,
                            organization_id=organization_id,
                        )
                except Exception as exc:
                    warnings.append(
                        f'Cleaned gap-fill manifest {run_id} but could not restore the '
                        f'committed delivery-root owner marker: {exc}.'
                    )
            else:
                cleanup_root_owner_if_unowned(
                    root(),
                    organization_id,
                    identity=database_instance,
                    generation=manifest_generation,
                )
            continue
        warning = (
            f'Keeping gap-fill manifest {run_id}: unrecognized status/phase '
            f'{status!r}/{phase!r}; manual inspection is required.'
        )
        logger.warning(warning)
        warnings.append(warning)
        kept.append(run_id)
    if ownership_reason and (kept or (not cleaned and not archived)):
        if ownership_reason not in warnings:
            warnings.append(ownership_reason)
    return {
        'cleaned': cleaned,
        'kept': kept,
        'archived': archived,
        'scanned': scanned,
        'warnings': warnings,
    }
