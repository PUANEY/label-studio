import json
from pathlib import Path

from django.conf import settings

# Manifest is reloaded when the file changes on disk so a frontend rebuild does not
# leave the running server pointing at deleted hashed assets.
_MANIFEST_CACHE = (None, None, {})


def _manifest_path() -> Path | None:
    candidates = []
    if not settings.FRONTEND_HMR:
        candidates.append(Path(settings.STATIC_ROOT) / 'js/manifest.json')
        # Dev builds emit manifest.json next to the Vite bundle without collectstatic.
        candidates.append(Path(settings.REACT_APP_ROOT) / 'static/js/manifest.json')
    existing = [candidate for candidate in candidates if candidate.exists()]
    if not existing:
        return None
    # Prefer the newest manifest so a Vite rebuild is not masked by an older collectstatic copy.
    return max(existing, key=lambda candidate: candidate.stat().st_mtime_ns)


def _load_manifest() -> dict[str, str]:
    global _MANIFEST_CACHE
    try:
        path = _manifest_path()
        if path is None:
            _MANIFEST_CACHE = (None, None, {})
            return _MANIFEST_CACHE[2]
        mtime = path.stat().st_mtime_ns
        source, cached_mtime, _ = _MANIFEST_CACHE
        if path != source or mtime != cached_mtime:
            with path.open(encoding='utf-8') as f:
                manifest = json.load(f)
            if isinstance(manifest, dict) and all(isinstance(url, str) for url in manifest.values()):
                # Publish the mapping and its source metadata together.
                _MANIFEST_CACHE = (path, mtime, manifest)
    except Exception:
        # If there's any error reading the manifest, keep using the last good mapping
        # (or the default fallback below).
        pass
    return _MANIFEST_CACHE[2]


def get_manifest_asset(path: str, *, optional: bool = False) -> str:
    """Maps a path to its hashed filename, with a fallback for required assets.

    Usage in template:
    {% manifest_asset 'main.js' %}
    """
    manifest = _load_manifest()
    if path in manifest:
        return f'{settings.FRONTEND_HOSTNAME}{manifest[path]}'
    # HMR: load modules from the Vite dev origin. Paths must match each edition's Vite root + index.html,
    # not Django's dist tree (same-origin would 404).
    # LSO: root = apps/labelstudio/src, script /main.tsx → /react-app/main.tsx.
    # LSE: root = apps/labelstudio, script ./src/main.tsx → /react-app/src/main.tsx.
    if settings.FRONTEND_HMR:
        if path == 'mzs-auth.js':
            return f'{settings.FRONTEND_HOSTNAME}/react-app/auth/mzs-auth.tsx'
        if path == 'main.js':
            if getattr(settings, 'VERSION_EDITION', 'Community') == 'Enterprise':
                return f'{settings.FRONTEND_HOSTNAME}/react-app/src/main.tsx'
            return f'{settings.FRONTEND_HOSTNAME}/react-app/main.tsx'
        if path == 'embed.js':
            return f'{settings.FRONTEND_HOSTNAME}/react-app/src/embed.tsx'
        if path == 'embed-v2.js':
            return f'{settings.FRONTEND_HOSTNAME}/react-app/src/embed-v2.tsx'
    if optional:
        return ''
    return f'{settings.FRONTEND_HOSTNAME}/react-app/{path}'
