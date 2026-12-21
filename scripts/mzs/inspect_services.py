"""Only emit allowlisted Compose health data, never raw ps output or stderr."""

import json
import subprocess
import sys

PROBED = {'app', 'db', 'redis'}
REQUIRED = PROBED | {'proxy', 'worker', 'dispatcher', 'model-checks', 'import-sync-dispatcher', 'worker-interactive', 'worker-batch',
                     'worker-delivery', 'worker-maintenance'}


def inspect(command):
    result = subprocess.run([*command, 'ps', '--all', '--format', 'json'], capture_output=True,
                            text=True, check=True, timeout=30)
    raw = result.stdout.strip()
    rows = json.loads(raw) if raw.startswith('[') else [json.loads(s) for s in raw.splitlines() if s.strip()]
    checks = []
    seen = set()
    for row in rows:
        name = row['Service']
        if name == 'migrate':
            continue
        if name not in REQUIRED:
            raise ValueError('Unknown service')
        seen.add(name)
        health = row.get('Health', '')
        ok = row['State'] == 'running' and (health == 'healthy' or (name not in PROBED and health == ''))
        checks.append({'name': name, 'ok': ok, 'detail': 'running' if ok else 'not running or unhealthy'})
    checks.extend({'name': name, 'ok': False, 'detail': 'missing'} for name in sorted(REQUIRED - seen))
    return checks


if __name__ == '__main__':
    try:
        checks = inspect(sys.argv[1:])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        checks = [{'name': 'compose_services', 'ok': False, 'detail': 'Compose query failed or invalid response'}]
    ok = all(check['ok'] for check in checks)
    print(json.dumps({'schema_version': 1, 'checks': checks, 'ok': ok}, separators=(',', ':')))
    sys.exit(0 if ok else 1)
