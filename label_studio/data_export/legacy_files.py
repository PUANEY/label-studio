import json
import ntpath
import os
import stat
from pathlib import Path
from urllib.parse import quote, unquote

from django.conf import settings


def legacy_export_url(name):
    return settings.EXPORT_URL_ROOT + quote(name, safe='')


def legacy_export_name(original_uri):
    if not original_uri.startswith(settings.EXPORT_URL_ROOT):
        return None
    try:
        name = unquote(original_uri[len(settings.EXPORT_URL_ROOT) :], errors='strict')
    except UnicodeError:
        return None
    if _is_result_name(name) and original_uri == legacy_export_url(name):
        return name
    return None


def _is_result_name(name):
    return (
        name.endswith('.json')
        and name != '.json'
        and not name.endswith('-info.json')
        and not any(char in '/\\%?#:' or ord(char) < 32 or ord(char) == 127 for char in name)
        and not any(0xD800 <= ord(char) <= 0xDFFF for char in name)
    )


def legacy_export_project_id(name):
    """Read the historical exporter's project ID for this exact local result."""
    if not _is_result_name(name):
        return None
    directory = Path(settings.EXPORT_DIR)
    result = directory / name
    sidecar = directory / f'{result.stem}-info.json'
    try:
        if not all(stat.S_ISREG(path.lstat().st_mode) for path in (result, sidecar)):
            return None
        with sidecar.open(encoding='utf-8') as handle:
            info = json.load(handle)
        project_id = info['project']['id']
        recorded_result = info['download']['result_filename']
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    # The old writer recorded a path. Match its leaf exactly so data-directory moves are supported.
    if type(project_id) is int and project_id > 0 and isinstance(recorded_result, str):
        if ntpath.basename(recorded_result) == name:
            return project_id
    return None


def legacy_exports_for_project(project_id):
    try:
        names = os.listdir(settings.EXPORT_DIR)
    except FileNotFoundError:
        return []
    return [
        {'name': Path(name).stem, 'url': legacy_export_url(name)}
        for name in sorted(names, reverse=True)
        if legacy_export_project_id(name) == project_id
    ]
