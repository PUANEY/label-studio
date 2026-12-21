"""Check the resolved O1 Compose model without starting containers."""

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def external_path(value):
    path = Path(value)
    root = Path(__file__).resolve().parents[2]
    require(path.is_absolute(), 'Use absolute host paths for private storage and secrets')
    require(not path.resolve().is_relative_to(root), 'Keep private storage and secrets outside the checkout')
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--files', action='store_true')
    args = parser.parse_args()
    model = json.load(sys.stdin)
    services = model['services']
    for name, service in services.items():
        require(re.fullmatch(r'[^@\s]+@sha256:[0-9a-f]{64}', service['image']), f'{name}: supply a pinned image digest')
        require(service['pull_policy'] == 'never', f'{name}: offline policy must be never')
        require(not service.get('ports') or name == 'proxy', f'{name}: must not publish host ports')
    ports = services['proxy']['ports']
    require(len(ports) == 1 and ports[0].get('host_ip') == '127.0.0.1', 'Proxy must bind loopback only')
    require(model['networks']['backend']['internal'], 'Backend network must be internal')
    env = services['app']['environment']
    origin = urlsplit(env['LABEL_STUDIO_HOST'])
    host = env['LABEL_STUDIO_ALLOWED_HOSTS'].removeprefix('localhost,')
    require(
        origin.scheme == 'https' and origin.hostname == host and origin.netloc == host and not origin.path
        and not origin.query and not origin.fragment and re.fullmatch(r'[a-z0-9][a-z0-9.-]*', host),
        'Set MZS_PUBLIC_ORIGIN to https://<MZS_PUBLIC_HOST> at the standard HTTPS port',
    )
    volumes = services['app']['volumes']
    storage = external_path(next(item['source'] for item in volumes if item['target'] == env['MZS_PRIVATE_STORAGE_ROOT']))
    secrets = {name: external_path(item['file']) for name, item in model['secrets'].items()}
    if args.files:
        require(storage.is_dir(), f'Private storage directory does not exist: {storage}')
        for name, path in secrets.items():
            require(path.is_file(), f'Missing secret file: {path}')
            try:
                value = path.read_bytes().rstrip(b'\n')
            except OSError:
                raise SystemExit(f'Cannot read secret: {name}') from None
            require(re.fullmatch(rb'[0-9a-f]{64,}', value), f'{name}: use at least 64 lowercase hex characters and LF line endings')
        print('Compose configuration and required host paths passed preflight.')
    else:
        print('Compose configuration passed static checks.')


if __name__ == '__main__':
    main()
