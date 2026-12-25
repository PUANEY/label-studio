"""Validate the certificate/key pair used by the HTTPS termination proxy.

Reads MZS_TLS_* settings from a Compose env file (or explicit --cert/--key paths), verifies the
certificate parses, covers MZS_PUBLIC_HOST, matches the private key and remains valid for at
least MZS_TLS_MIN_DAYS days. Emits a short human summary or machine-readable JSON and exits
non-zero on any failure. It never prints private key material.
"""

import argparse
import hashlib
import json
import os
import ssl
import stat
import subprocess
import sys
import warnings


def read_env_file(path):
    values = {}
    with open(path, encoding='utf-8') as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            if key and key.replace('_', '').isalnum():
                values[key] = value
    return values


def decode_cert(path):
    warnings.simplefilter('ignore')
    decode = getattr(getattr(ssl, '_ssl', None), '_test_decode_cert', None)
    if decode is None:
        raise ValueError('This Python build cannot decode X.509 certificates')
    return decode(path)


def host_matches(cert, host):
    patterns = [value for kind, value in cert.get('subjectAltName', ()) if kind.lower() == 'dns']
    if not patterns:
        for rdn in cert.get('subject', ()):
            for kind, value in rdn:
                if kind == 'commonName':
                    patterns.append(value)
    host = host.lower().rstrip('.')
    for pattern in patterns:
        pattern = pattern.lower().rstrip('.')
        if pattern == host:
            return True
        if pattern.startswith('*.') and host.count('.') >= pattern.count('.') and host.endswith(pattern[1:]):
            prefix = host[: -(len(pattern) - 1)]
            if prefix and '.' not in prefix:
                return True
    return False


def inspect(cert_path, key_path, host, min_days):
    checks = []

    def check(name, ok, detail):
        checks.append({'name': name, 'ok': bool(ok), 'detail': detail})
        return ok

    if not os.path.isfile(cert_path):
        check('tls_cert_file', False, 'missing certificate')
    else:
        check('tls_cert_file', True, 'certificate present')
    if not os.path.isfile(key_path):
        check('tls_key_file', False, 'missing key')
    else:
        try:
            mode = stat.S_IMODE(os.stat(key_path).st_mode)
            check('tls_key_mode', not (mode & stat.S_IROTH), 'key must not be world-readable')
        except OSError as exc:
            check('tls_key_mode', False, str(exc))
    if not all(item['ok'] for item in checks[:2]):
        return checks

    cert = None
    try:
        cert = decode_cert(cert_path)
        check('tls_cert_parse', True, 'certificate parsed')
    except Exception as exc:  # noqa: BLE001 - malformed certificates can fail in many ways
        check('tls_cert_parse', False, f'invalid certificate: {exc}')
    if cert is None:
        return checks

    try:
        check('tls_hostname', host_matches(cert, host), f'certificate must cover {host}')
    except Exception as exc:  # noqa: BLE001
        check('tls_hostname', False, str(exc))

    try:
        cert_pem = subprocess.run(
            ['openssl', 'x509', '-in', cert_path, '-pubkey', '-noout'], check=True, capture_output=True
        ).stdout
        cert_der = subprocess.run(
            ['openssl', 'pkey', '-pubin', '-outform', 'der'], input=cert_pem, check=True, capture_output=True
        ).stdout
        key_der = subprocess.run(
            ['openssl', 'pkey', '-in', key_path, '-pubout', '-outform', 'der'], check=True, capture_output=True
        ).stdout
        check(
            'tls_key_matches_cert',
            hashlib.sha256(cert_der).digest() == hashlib.sha256(key_der).digest(),
            'key must match the certificate public key',
        )
    except (OSError, subprocess.SubprocessError) as exc:
        check('tls_key_matches_cert', False, f'could not compare public keys: {exc}')

    try:
        end = subprocess.run(
            ['openssl', 'x509', '-in', cert_path, '-noout', '-enddate'], check=True, capture_output=True, text=True
        ).stdout.strip()
        expiry = end.split('=', 1)[-1]
        checkend = subprocess.run(
            ['openssl', 'x509', '-in', cert_path, '-noout', '-checkend', str(int(min_days) * 86400)],
            capture_output=True,
        )
        check('tls_not_expired', checkend.returncode == 0, f'notAfter={expiry}; require >= {min_days} days')
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        check('tls_not_expired', False, f'could not read certificate expiry: {exc}')
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file')
    parser.add_argument('--cert')
    parser.add_argument('--key')
    parser.add_argument('--host')
    parser.add_argument('--min-days', type=int)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    env = read_env_file(args.env_file) if args.env_file else {}
    cert_dir = env.get('MZS_TLS_CERT_DIR', '/srv/mzs/tls')
    cert = args.cert or os.path.join(cert_dir, env.get('MZS_TLS_CERT_NAME', 'fullchain.pem'))
    key = args.key or os.path.join(cert_dir, env.get('MZS_TLS_KEY_NAME', 'privkey.pem'))
    host = args.host or env.get('MZS_PUBLIC_HOST', '')
    try:
        min_days = args.min_days if args.min_days is not None else int(env.get('MZS_TLS_MIN_DAYS', '30'))
    except ValueError:
        min_days = 30
    if not host:
        checks = [{'name': 'tls_hostname', 'ok': False, 'detail': 'MZS_PUBLIC_HOST is required'}]
    else:
        checks = inspect(cert, key, host, min_days)
    ok = all(item['ok'] for item in checks)
    if args.json:
        print(json.dumps({'schema_version': 1, 'checks': checks, 'ok': ok}, ensure_ascii=False, separators=(',', ':')))
    else:
        for item in checks:
            print(f"[{'OK' if item['ok'] else 'FAIL'}] {item['name']}: {item['detail']}")
        print('TLS certificate checks passed.' if ok else 'TLS certificate checks failed.')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
