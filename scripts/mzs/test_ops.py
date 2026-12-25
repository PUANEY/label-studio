"""Exercise ops --run with real Compose rendering, never a real daemon mutation."""

import json
import os
import secrets
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / 'scripts/mzs/ops'
SERVICES = 'db redis app proxy worker dispatcher model-checks import-sync-dispatcher worker-interactive worker-batch worker-delivery worker-maintenance'


class OpsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        self.log = d / 'log'
        self.env = dict(PATH=f'{d}:{os.environ["PATH"]}', HOME=os.environ['HOME'], REAL=shutil.which('docker'),
                        LOG=str(self.log), MZS_CONFIRM_MUTATION='YES', MZS_ROLE_MAPPING_VERIFIED='YES',
                        MZS_ADMINS_VERIFIED='YES', MZS_ROLLBACK_AUTHZ_VERIFIED='YES')
        fake = d / 'docker'
        fake.write_text('''#!/bin/sh
case " $* " in
  *" config --format json "*) exec "$REAL" "$@" ;;
  *" ps "*) printf '%s\\n' "$PS_JSON"; exit "${PS_RC:-0}" ;;
esac
echo "${MZS_APP_IMAGE:-} $*" >> "$LOG"
case "$*" in
  *"pg_restore --list -"*) exit 1 ;;
  *check_drift.py*) exit "${DRIFT_RC:-0}" ;;
esac
''')
        fake.chmod(0o700)
        for key in ('db_app_password', 'db_bootstrap_password', 'redis_password', 'django_secret_key'):
            (d / key).write_text(secrets.token_hex(32))
        self.tls = d / 'tls'
        self.tls.mkdir(mode=0o700)
        subprocess.run(
            ['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
             '-keyout', str(self.tls / 'privkey.pem'), '-out', str(self.tls / 'fullchain.pem'),
             '-days', '365', '-subj', '/CN=label.example.invalid',
             '-addext', 'subjectAltName=DNS:label.example.invalid'],
            check=True, capture_output=True,
        )
        (self.tls / 'privkey.pem').chmod(0o600)
        self.current, self.previous = d / 'current', d / 'previous'
        example = (ROOT / 'deploy/mzs/compose.env.example').read_text()
        text = (example.replace('/srv/mzs/private', str(d)).replace('/srv/mzs/secrets', str(d))
                .replace('/srv/mzs/tls', str(self.tls)))
        self.current.write_text(text + '\nCOMPOSE_PROJECT_NAME=o1test\nMZS_JOB_DEPLOYMENT_EPOCH=4\n')
        self.old = self.current.read_text().replace('1' * 64, '4' * 64)
        self.previous.write_text(self.old)

    def ops(self, action, *args, ok=True, **env):
        self.log.write_text('')
        result = subprocess.run([OPS, action, self.current, *args], capture_output=True, text=True,
                                env={**self.env, **env})
        self.assertEqual(result.returncode == 0, ok, result)
        return result.stdout

    def test_bootstrap(self):
        password = Path(self.tls).parent / 'bootstrap.pw'
        password.write_text('StrongPass#2026!xyz\n')
        password.chmod(0o600)
        args = ('--email', 'admin@example.test', '--organization', '迈智数', '--password-file', str(password))
        self.ops('bootstrap', *args)
        self.assertEqual(self.log.read_text(), '')
        self.ops('bootstrap', *args, '--run')
        calls = self.log.read_text()
        self.assertIn('mzs_bootstrap_admin', calls)
        self.assertIn('--email admin@example.test', calls)
        self.assertNotIn('StrongPass', calls)
        password.chmod(0o644)
        self.ops('bootstrap', *args, '--run', ok=False)
        self.assertEqual(self.log.read_text(), '')

    def test_scale(self):
        self.ops('scale', 'app=2', 'worker=3')
        self.assertEqual(self.log.read_text(), '')
        self.ops('scale', 'app=2', 'worker=3', '--run')
        calls = self.log.read_text()
        self.assertIn('--scale app=2', calls)
        self.assertIn('--scale worker=3', calls)
        self.assertIn('--force-recreate proxy', calls)
        for spec in ('db=2', 'redis=2', 'proxy=2', 'app=0', 'app=65', 'nope=1'):
            with self.subTest(spec=spec):
                self.ops('scale', spec, '--run', ok=False)
                self.assertEqual(self.log.read_text(), '')

    def test_https(self):
        self.ops('https', '--check')
        new_dir = Path(self.tls).parent / 'newcerts'
        new_dir.mkdir()
        for name in ('cert.pem', 'key.pem'):
            old = self.tls / ('fullchain.pem' if name == 'cert.pem' else 'privkey.pem')
            shutil.copy(old, new_dir / name)
        (new_dir / 'key.pem').chmod(0o600)
        args = ('--install', str(new_dir / 'cert.pem'), str(new_dir / 'key.pem'))
        self.ops('https', *args)
        self.assertEqual(self.log.read_text(), '')
        self.ops('https', *args, '--run')
        calls = self.log.read_text()
        self.assertIn('nginx -s reload', calls)
        self.assertTrue(list(self.tls.glob('fullchain.pem.bak.*')))
        bad_env = self.current.read_text().replace('MZS_PUBLIC_HOST=label.example.invalid', 'MZS_PUBLIC_HOST=wrong.example.invalid')
        self.current.write_text(bad_env)
        self.ops('https', '--check', ok=False)

    def test_inspect(self):
        rows = [dict(Service=s, State='running', Health='healthy' if s in ('db', 'redis', 'app') else '',
                     Command='private', Labels='private') for s in SERVICES.split()]
        for data, ok in [('[]', False), ('bad', False), (json.dumps(rows[0]), False),
                         (json.dumps(rows), True), ('\n'.join(map(json.dumps, rows)), True),
                         (json.dumps(rows + [dict(rows[0], Health='unhealthy')]), False),
                         (json.dumps(rows + [dict(rows[-1], State='exited')]), False),
                         (json.dumps(rows + [dict(rows[2], Health='')]), False)]:
            with self.subTest(data=data[:60]):
                out = self.ops('inspect', '--json', PS_JSON=data, ok=ok)
                self.assertIs(json.loads(out)['ok'], ok)
                self.assertNotIn('private', out)
        self.assertFalse(json.loads(self.ops('inspect', '--json', PS_JSON='[]', PS_RC='1', ok=False))['ok'])

    def test_deploy(self):
        self.ops('deploy', '--run')
        calls = self.log.read_text()
        self.assertLess(calls.index('--no-deps migrate'), calls.index('check_drift.py --release'))
        self.assertLess(calls.index('check_drift.py --release'), calls.index('up -d --no-deps'))
        self.ops('deploy', '--run', DRIFT_RC='1', ok=False)
        self.assertNotIn('up -d --no-deps', self.log.read_text())

    def test_release_gates(self):
        for args in [('deploy',), ('upgrade', self.current), ('rollback', self.previous)]:
            for key in ('MZS_ROLE_MAPPING_VERIFIED', 'MZS_ADMINS_VERIFIED', 'MZS_ACCESS_ENFORCED'):
                with self.subTest(action=args[0], flag=key):
                    self.ops(*args, '--run', ok=False, **{key: 'false'})
                    self.assertEqual(self.log.read_text(), '')

    def test_upgrade(self):
        self.ops('upgrade', self.current, '--run')
        calls = self.log.read_text()
        self.assertLess(calls.index('pg_restore --list'), calls.index('--no-deps migrate'))
        self.assertLess(calls.index('check_drift.py'), calls.index('up -d --no-deps'))
        self.assertNotRegex(calls, r'up .*\b(db|redis)\b')
        self.ops('upgrade', self.current, '--run', DRIFT_RC='1', ok=False)
        self.assertNotIn('up -d', self.log.read_text())

    def test_rollback(self):
        self.ops('rollback', self.previous, '--run', MZS_ROLLBACK_AUTHZ_VERIFIED='', ok=False)
        self.assertEqual(self.log.read_text(), '')
        self.ops('rollback', self.previous, '--run')
        calls = self.log.read_text()
        self.assertIn('stop worker dispatcher', calls)
        self.assertIn('4' * 64, calls)
        self.assertNotIn(str(self.previous), calls)
        self.assertIn('check_drift.py --release', calls)
        self.assertIn('up -d --no-deps --force-recreate app proxy', calls)
        self.assertNotRegex(calls, r'\b(db|redis|pg_restore|locked_migrate)\b|--no-deps migrate\s*$')
        for before, after in [('o1test', 'other'), ('EPOCH=4', 'EPOCH=3'), ('ENFORCED=true', 'ENFORCED=false'),
                              ('2' * 64, '5' * 64), ('18080', '18081')]:
            with self.subTest(before=before):
                self.previous.write_text(self.old.replace(before, after))
                self.ops('rollback', self.previous, '--run', ok=False)
                self.assertEqual(self.log.read_text(), '')


if __name__ == '__main__':
    unittest.main()
