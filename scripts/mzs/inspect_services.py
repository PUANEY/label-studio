"""Only emit allowlisted Compose health data and host checks, never raw ps output or stderr."""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBED = {'app', 'db', 'redis'}
REQUIRED = PROBED | {
    'proxy', 'worker', 'dispatcher', 'model-checks', 'import-sync-dispatcher',
    'worker-interactive', 'worker-batch', 'worker-delivery', 'worker-maintenance',
}
OPTIONAL = {'proxy-tls'}
DISK_WARN_PERCENT = 10.0


def read_env_file(path):
    values = {}
    if not path:
        return values
    try:
        with open(path, encoding='utf-8') as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, value = line.split('=', 1)
                key, value = key.strip(), value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                values[key] = value
    except OSError:
        return {'__unreadable__': path}
    return values


def host_checks(env_file):
    checks = []
    env = read_env_file(env_file)
    if '__unreadable__' in env:
        return [{'name': 'env_file', 'ok': False, 'detail': 'Compose env file is unreadable'}]
    storage = env.get('MZS_PRIVATE_STORAGE_DIR', '/srv/mzs/private')
    try:
        usage = shutil.disk_usage(storage)
        free_percent = usage.free / usage.total * 100 if usage.total else 0
        checks.append(
            {
                'name': 'host_disk',
                'ok': free_percent >= DISK_WARN_PERCENT,
                'detail': f'{free_percent:.1f}% free (minimum {DISK_WARN_PERCENT:.0f}%)',
            }
        )
    except OSError:
        checks.append({'name': 'host_disk', 'ok': False, 'detail': 'storage path unavailable'})
    if env.get('MZS_TLS_CERT_DIR'):
        try:
            result = subprocess.run(
                [sys.executable, str(ROOT / 'scripts/mzs/check_tls.py'), '--env-file', env_file, '--json'],
                capture_output=True,
                text=True,
                timeout=20,
            )
            payload = json.loads(result.stdout)
            checks.extend(payload.get('checks', []))
            if result.returncode not in (0, 1):
                checks.append({'name': 'tls_check', 'ok': False, 'detail': 'TLS check failed to run'})
        except (OSError, subprocess.SubprocessError, ValueError):
            checks.append({'name': 'tls_check', 'ok': False, 'detail': 'TLS check failed to run'})
    return checks


def inspect(command, env_file=None):
    result = subprocess.run(
        [*command, 'ps', '--all', '--format', 'json'], capture_output=True, text=True, check=True, timeout=30
    )
    raw = result.stdout.strip()
    rows = json.loads(raw) if raw.startswith('[') else [json.loads(s) for s in raw.splitlines() if s.strip()]
    checks = []
    seen = {}
    for row in rows:
        name = row['Service']
        if name == 'migrate':
            continue
        if name not in REQUIRED and name not in OPTIONAL:
            raise ValueError('Unknown service')
        seen[name] = seen.get(name, 0) + 1
        health = row.get('Health', '')
        ok = row['State'] == 'running' and (health == 'healthy' or (name not in PROBED and health == ''))
        checks.append({'name': name if seen[name] == 1 else f'{name}#{seen[name]}', 'ok': ok,
                       'detail': 'running' if ok else 'not running or unhealthy'})
    checks.extend({'name': name, 'ok': False, 'detail': 'missing'} for name in sorted(REQUIRED - seen.keys()))
    checks.extend(host_checks(env_file))
    return checks


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file')
    parser.add_argument('compose', nargs=argparse.REMAINDER)
    try:
        args = parser.parse_args()
        checks = inspect(args.compose, args.env_file)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        checks = [{'name': 'compose_services', 'ok': False, 'detail': 'Compose query failed or invalid response'}]
    ok = all(check['ok'] for check in checks)
    print(json.dumps({'schema_version': 1, 'checks': checks, 'ok': ok}, separators=(',', ':')))
    sys.exit(0 if ok else 1)
