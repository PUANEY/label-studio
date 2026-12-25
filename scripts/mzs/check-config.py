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


APP_SERVICES = 'app worker dispatcher model-checks import-sync-dispatcher worker-interactive worker-batch worker-delivery worker-maintenance migrate'.split()
PROXY_SERVICES = ('proxy', 'proxy-tls')


def check_release(model):
    services = model['services']
    image = services['app']['image']
    epoch = services['app']['environment']['MZS_JOB_DEPLOYMENT_EPOCH']
    require(re.fullmatch(r'[1-9][0-9]*', epoch), 'Expected a positive deployment epoch')
    for name in APP_SERVICES:
        env = services[name]['environment']
        require(env.get('MZS_ACCESS_ENFORCED') == 'true', f'{name}: production requires MZS_ACCESS_ENFORCED=true')
        require(not any(prefix + 'MZS_ACCESS_ENFORCED' in env for prefix in ('LABEL_STUDIO_', 'HEARTEX_')),
                f'{name}: unexpected authorization override')
        require(env.get('MZS_JOB_DEPLOYMENT_EPOCH') == epoch, f'{name}: inconsistent deployment epoch')
    for name in [*APP_SERVICES, *[proxy for proxy in PROXY_SERVICES if proxy in services]]:
        require(services[name]['image'] == image, f'{name}: inconsistent app image')
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--files', action='store_true')
    parser.add_argument('--rollback', action='store_true', help='Compare a pair of resolved JSON models')
    args = parser.parse_args()
    if args.rollback:
        current, model = json.load(sys.stdin)
        old_image = check_release(model)
        require(check_release(current).split('@')[-1] != old_image.split('@')[-1], 'Rollback requires a different app digest')
        for name in [*APP_SERVICES, *[proxy for proxy in PROXY_SERVICES if proxy in current['services']]]:
            current['services'][name]['image'] = old_image
        if 'x-label-studio' in current:
            current['x-label-studio']['image'] = old_image
        require(current == model, 'Rollback may only change the app image; keep project, epoch and settings unchanged')
    else:
        model = json.load(sys.stdin)
        check_release(model)
    services = model['services']
    for name, service in services.items():
        require(re.fullmatch(r'[^@\s]+@sha256:[0-9a-f]{64}', service['image']), f'{name}: supply a pinned image digest')
        require(service['pull_policy'] == 'never', f'{name}: offline policy must be never')
        require(not service.get('ports') or name in PROXY_SERVICES, f'{name}: must not publish host ports')
    for name in [proxy for proxy in PROXY_SERVICES if proxy in services]:
        ports = services[name].get('ports') or []
        require(ports and all(port.get('host_ip') == '127.0.0.1' for port in ports), f'{name}: must bind loopback only')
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
    tls_dir = None
    if 'proxy' in services:
        for item in services['proxy'].get('volumes', []):
            if item['target'] == '/etc/nginx/certs':
                tls_dir = external_path(item['source'])
                break
    secrets = {name: external_path(item['file']) for name, item in model['secrets'].items()}
    if args.files:
        require(storage.is_dir(), f'Private storage directory does not exist: {storage}')
        if tls_dir is not None:
            require(tls_dir.is_dir(), f'TLS certificate directory does not exist: {tls_dir}')
            require((tls_dir / env.get('MZS_TLS_CERT_NAME', 'fullchain.pem')).is_file(), 'Missing TLS certificate fullchain.pem')
            require((tls_dir / env.get('MZS_TLS_KEY_NAME', 'privkey.pem')).is_file(), 'Missing TLS private key privkey.pem')
        for name, path in secrets.items():
            require(path.is_file(), f'Missing secret file: {path}')
            try:
                value = path.read_bytes().rstrip(b'\n')
            except OSError:
                raise SystemExit(f'Cannot read secret: {name}') from None
            require(re.fullmatch(rb'[0-9a-f]{64,}', value), f'{name}: use at least 64 lowercase hex characters and LF line endings')
        if args.rollback:
            print(old_image)
            return
        print('Compose configuration and required host paths passed preflight.')
        print('TLS certificate/renewal and the external HTTPS proxy were not validated by this Compose configuration.')
    else:
        print('Compose configuration passed static checks.')


if __name__ == '__main__':
    main()
