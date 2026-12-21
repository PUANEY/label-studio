import json
import os

import pytest
from core.utils import manifest_assets
from core.utils.manifest_assets import get_manifest_asset


@pytest.fixture
def manifest_paths(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(manifest_assets, '_MANIFEST_CACHE', (None, None, {}))
    settings.FRONTEND_HMR = False
    settings.FRONTEND_HOSTNAME = 'https://frontend.example'
    settings.STATIC_ROOT = tmp_path / 'collected'
    settings.REACT_APP_ROOT = tmp_path / 'vite'
    return (
        settings.STATIC_ROOT / 'js/manifest.json',
        settings.REACT_APP_ROOT / 'static/js/manifest.json',
    )


def write_manifest(path, content, *, mtime):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')
    os.utime(path, (mtime, mtime))


def write_asset(path, version, *, mtime):
    write_manifest(path, json.dumps({'main.js': f'/react-app/main-{version}.js'}), mtime=mtime)


@pytest.mark.parametrize('source', [0, 1], ids=['collected', 'vite'])
def test_reloads_changed_manifest(manifest_paths, source):
    manifest = manifest_paths[source]
    write_asset(manifest, 'old', mtime=1)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-old.js'

    write_asset(manifest, 'new', mtime=2)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-new.js'
    assert get_manifest_asset('vendor.js') == 'https://frontend.example/react-app/vendor.js'


def test_uses_newest_manifest_even_with_a_collected_copy(manifest_paths):
    collected, vite = manifest_paths
    write_asset(vite, 'vite', mtime=1)
    write_asset(collected, 'collected', mtime=2)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-collected.js'

    write_asset(vite, 'rebuilt', mtime=3)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-rebuilt.js'

    write_asset(collected, 'recollected', mtime=4)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-recollected.js'


def test_switches_manifest_sources_at_the_same_mtime(manifest_paths):
    collected, vite = manifest_paths
    write_asset(vite, 'vite', mtime=1)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-vite.js'

    write_asset(collected, 'collected', mtime=1)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-collected.js'

    collected.unlink()
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-vite.js'

    vite.unlink()
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main.js'


@pytest.mark.parametrize(
    ('edition', 'asset', 'hmr_path'),
    [
        ('Community', 'main.js', 'main.tsx'),
        ('Enterprise', 'main.js', 'src/main.tsx'),
        ('Enterprise', 'embed.js', 'src/embed.tsx'),
        ('Enterprise', 'embed-v2.js', 'src/embed-v2.tsx'),
        ('Community', 'main.css', 'main.css'),
    ],
)
def test_hmr_ignores_manifests(manifest_paths, settings, edition, asset, hmr_path):
    for mtime, manifest in enumerate(manifest_paths, start=1):
        write_manifest(manifest, json.dumps({asset: '/react-app/hashed.asset'}), mtime=mtime)
    assert get_manifest_asset(asset) == 'https://frontend.example/react-app/hashed.asset'

    settings.FRONTEND_HMR = True
    settings.FRONTEND_HOSTNAME = 'http://localhost:8010'
    settings.VERSION_EDITION = edition
    assert get_manifest_asset(asset) == f'http://localhost:8010/react-app/{hmr_path}'


@pytest.mark.parametrize('invalid', ['{"main.js":', 'null', '["main.js"]', '{"main.js": null}'])
def test_keeps_last_good_manifest_and_retries_bad_update(manifest_paths, invalid):
    _, vite = manifest_paths
    write_asset(vite, 'good', mtime=1)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-good.js'

    write_manifest(vite, invalid, mtime=2)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-good.js'

    write_asset(vite, 'recovered', mtime=2)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-recovered.js'


def test_falls_back_without_a_valid_manifest(manifest_paths):
    _, vite = manifest_paths
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main.js'

    write_manifest(vite, '{"main.js":', mtime=1)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main.js'


def test_keeps_last_good_manifest_when_file_cannot_be_read(manifest_paths):
    collected, _ = manifest_paths
    write_asset(collected, 'good', mtime=1)
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-good.js'

    collected.unlink()
    collected.mkdir()
    assert get_manifest_asset('main.js') == 'https://frontend.example/react-app/main-good.js'
