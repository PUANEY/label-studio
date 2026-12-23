"""Cross-process locking for demo gap-fill fill/reconcile/probe operations."""

import fcntl
import hashlib
import json
import os
import struct
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from django.core.management.base import CommandError


class GapLockTimeout(CommandError):
    pass


_PROCESS_LOCKS = {}
_PROCESS_LOCKS_GUARD = threading.Lock()


def gap_advisory_key(instance, organization_id):
    """Build a stable PG advisory-lock key from the verified DB instance identity."""
    payload = {
        'vendor': (instance or {}).get('vendor'),
        'database': (instance or {}).get('database'),
        'system_id': (instance or {}).get('system_id'),
        'database_oid': (instance or {}).get('database_oid'),
        'recovery_generation': (instance or {}).get('recovery_generation'),
        'file_id': (instance or {}).get('file_id'),
        'memory': (instance or {}).get('memory', False),
        'organization_id': organization_id,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).digest()
    return struct.unpack('!ii', digest[:8])


def _lock_entry(key):
    with _PROCESS_LOCKS_GUARD:
        entry = _PROCESS_LOCKS.get(key)
        if entry is None:
            entry = {
                'thread_lock': threading.Lock(),
                'thread_id': None,
                'depth': 0,
                'fd': None,
            }
            _PROCESS_LOCKS[key] = entry
        return entry


def _acquire_file_lock(root_path, timeout):
    key = str(Path(root_path).resolve())
    entry = _lock_entry(key)
    thread_id = threading.get_ident()
    if entry['thread_id'] == thread_id:
        entry['depth'] += 1
        return key
    if not entry['thread_lock'].acquire(timeout=timeout):
        raise GapLockTimeout(f'Could not acquire gap-fill lock for {key} within {timeout}s.')
    deadline = time.monotonic() + timeout
    fd = None
    try:
        while True:
            fd = os.open(key, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                os.close(fd)
                fd = None
                if time.monotonic() >= deadline:
                    raise GapLockTimeout(
                        f'Could not acquire gap-fill lock for {key} within {timeout}s.'
                    ) from exc
                time.sleep(0.05)
                continue
            break
        entry['thread_id'] = thread_id
        entry['depth'] = 1
        entry['fd'] = fd
        return key
    except Exception:
        if fd is not None:
            os.close(fd)
        entry['thread_lock'].release()
        raise


def _release_file_lock(key):
    thread_id = threading.get_ident()
    with _PROCESS_LOCKS_GUARD:
        entry = _PROCESS_LOCKS.get(key)
        if entry is None or entry['thread_id'] != thread_id:
            return
        entry['depth'] -= 1
        if entry['depth'] > 0:
            return
        fd = entry['fd']
        entry['fd'] = None
        entry['thread_id'] = None
    try:
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
    finally:
        entry['thread_lock'].release()


@contextmanager
def gap_fill_lock(root_path, *, timeout=None):
    from django.conf import settings

    timeout = timeout if timeout is not None else getattr(settings, 'MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS', 5)
    key = _acquire_file_lock(root_path, timeout)
    try:
        yield key
    finally:
        _release_file_lock(key)


def acquire_pg_transaction_lock(db_connection, key, *, timeout=5):
    """Acquire a transaction-level advisory lock, waiting for any active holder."""
    if db_connection.vendor != 'postgresql':
        return
    k1, k2 = key
    deadline = time.monotonic() + timeout
    while True:
        with db_connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_xact_lock(%s, %s)', [k1, k2])
            acquired = bool(cursor.fetchone()[0])
        if acquired:
            return
        if time.monotonic() >= deadline:
            raise GapLockTimeout(
                f'Could not acquire gap-fill PostgreSQL transaction lock within {timeout}s.'
            )
        time.sleep(0.05)


def acquire_pg_session_lock(db_connection, key, *, timeout=5):
    """Acquire a session-level advisory lock, waiting for any active holder."""
    if db_connection.vendor != 'postgresql':
        return
    k1, k2 = key
    deadline = time.monotonic() + timeout
    while True:
        with db_connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(%s, %s)', [k1, k2])
            acquired = bool(cursor.fetchone()[0])
        if acquired:
            return
        if time.monotonic() >= deadline:
            raise GapLockTimeout(
                f'Could not acquire gap-fill PostgreSQL session lock within {timeout}s.'
            )
        time.sleep(0.05)


def release_pg_session_lock(db_connection, key):
    if db_connection.vendor != 'postgresql':
        return
    k1, k2 = key
    with db_connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_unlock(%s, %s)', [k1, k2])
