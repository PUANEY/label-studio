"""Defensive outbound HTTP for B4 model endpoints.

Rules enforced here, and nowhere else, so every caller (connectivity checks today, the prelabel
worker tomorrow) inherits them:

* Only **operator-configured exact origins** may be contacted. ``MZS_MODEL_ALLOWED_ORIGINS`` is a
  list of ``scheme://host[:port]`` origins; an empty list denies every outbound call.
* **No redirects.** A 3xx answer is a failure; credentials are never replayed to another host.
* **Bounded time and size.** Connect/read timeouts and a hard response byte cap.
* **No ambient configuration.** Proxies from the environment are ignored and no retries are made.
* **No secret exposure.** A credential is read from an operator-allowed environment variable name
  at call time, is sent only as a bearer header and never appears in a message, log or response.
"""

import json
import os
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from rest_framework import serializers

DEFAULT_CONNECT_TIMEOUT = 2.0
DEFAULT_READ_TIMEOUT = 5.0
DEFAULT_MAX_BYTES = 65536
MAX_URL_LENGTH = 255
MAX_LIST_ITEMS = 256
MAX_TEXT_LENGTH = 150

ORIGIN_PATTERN = re.compile(r'^[a-z][a-z0-9+.-]*://[^/?#]+$')
CREDENTIAL_PATTERN = re.compile(r'^[A-Z][A-Z0-9_]{0,63}$')
MODES = ('batch', 'interactive')


class ProbeError(Exception):
    """A sanitized outbound failure. ``message`` is safe to store and to show to an operator."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Response:
    """Bounded upstream answer. ``status`` is the published name; ``status_code`` is an alias."""

    status: int
    data: object = None

    @property
    def status_code(self):
        return self.status


@dataclass(frozen=True)
class Probe:
    """Outcome of one connectivity check."""

    ok: bool
    code: str = ''
    message: str = ''
    latency_ms: int | None = None
    model_version: str = ''
    runtime: dict | None = None
    capabilities: dict | None = None
    model_classes: tuple = field(default_factory=tuple)


def _configured(name, default):
    value = getattr(settings, name, None)
    if value is None:
        value = os.environ.get(name)
    return default if value is None else value


def _configured_list(name):
    value = _configured(name, ())
    if isinstance(value, str):
        value = [item.strip() for item in value.split(',')]
    return [item for item in value if isinstance(item, str) and item.strip()]


def _configured_float(name, default):
    try:
        value = float(_configured(name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _configured_int(name, default):
    try:
        value = int(_configured(name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def timeouts():
    return (
        _configured_float('MZS_MODEL_CONNECT_TIMEOUT', DEFAULT_CONNECT_TIMEOUT),
        _configured_float('MZS_MODEL_READ_TIMEOUT', DEFAULT_READ_TIMEOUT),
    )


def max_bytes():
    return _configured_int('MZS_MODEL_MAX_RESPONSE_BYTES', DEFAULT_MAX_BYTES)


def allowed_origins():
    """Canonical operator-allowed origins. Anything that is not a bare origin is dropped."""
    origins = set()
    for entry in _configured_list('MZS_MODEL_ALLOWED_ORIGINS'):
        if ORIGIN_PATTERN.match(entry.strip()):
            origin = _origin(entry.strip())
            if origin:
                origins.add(origin)
    return origins


def allowed_credential_names():
    """Names of environment variables that may be referenced by ``credential_ref``."""
    return {name for name in _configured_list('MZS_MODEL_CREDENTIAL_ENV') if CREDENTIAL_PATTERN.match(name)}


def _origin(url):
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in ('http', 'https') or not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    if port is None:
        return f'{scheme}://{parts.hostname.lower()}'
    return f'{scheme}://{parts.hostname.lower()}:{port}'


def split_endpoint(url):
    """Validate a registered endpoint and return ``(origin, base_path)``.

    The endpoint must be an absolute http(s) URL without userinfo, query or fragment, and its
    origin must be one of the operator-allowed origins.
    """
    error = {'endpoint': 'Enter an approved inference service address.'}
    if not isinstance(url, str) or not url.strip() or len(url) > MAX_URL_LENGTH:
        raise serializers.ValidationError(error)
    url = url.strip()
    if any(character.isspace() or ord(character) < 32 for character in url):
        raise serializers.ValidationError(error)
    parts = urlsplit(url)
    if parts.scheme.lower() not in ('http', 'https') or not parts.netloc or parts.query or parts.fragment:
        raise serializers.ValidationError(error)
    if '@' in parts.netloc:
        raise serializers.ValidationError(error)
    origin = _origin(url)
    if origin is None or origin not in allowed_origins():
        raise serializers.ValidationError(error)
    path = parts.path or ''
    if '%' in path or '\\' in path or any(segment in ('.', '..') for segment in path.split('/')):
        raise serializers.ValidationError(error)
    return origin, path.rstrip('/')


def check_endpoint(url):
    """Serializer-level validation helper: returns the stored endpoint form."""
    split_endpoint(url)
    return url.strip().rstrip('/')


def check_credential_ref(value):
    """A credential reference is an allowlisted environment secret name, never a secret."""
    if value in (None, ''):
        return ''
    if not isinstance(value, str) or not CREDENTIAL_PATTERN.match(value):
        raise serializers.ValidationError({'credential_ref': 'Enter an environment secret name.'})
    if value not in allowed_credential_names():
        raise serializers.ValidationError({'credential_ref': 'This environment secret is not approved.'})
    return value


def credential_header(credential_ref):
    """Return the authorization header for a credential reference, or raise a sanitized error."""
    if not credential_ref:
        return {}
    if credential_ref not in allowed_credential_names():
        raise ProbeError('CREDENTIAL_NOT_ALLOWED', 'The configured credential reference is not approved.')
    secret = os.environ.get(credential_ref, '')
    if not secret:
        raise ProbeError('CREDENTIAL_UNAVAILABLE', 'The configured credential is not available.')
    return {'Authorization': f'Bearer {secret}'}


def _session():
    session = requests.Session()
    # Ignore proxy environment variables and never retry: a retry can duplicate an inference call.
    session.trust_env = False
    adapter = HTTPAdapter(max_retries=0)
    session.mount('http://', adapter)
    session.mount('https://', adapter)
    session.headers.update({'User-Agent': 'mzs-model-registry/1', 'Accept': 'application/json'})
    return session


def _read_bounded(response, limit):
    declared = response.headers.get('Content-Length')
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise ProbeError('RESPONSE_TOO_LARGE', 'The response exceeded the accepted size.')
    body = bytearray()
    for chunk in response.iter_content(chunk_size=4096):
        body.extend(chunk)
        if len(body) > limit:
            raise ProbeError('RESPONSE_TOO_LARGE', 'The response exceeded the accepted size.')
    return bytes(body)


def request(base_url, path, *, method='GET', payload=None, credential_ref='', limit=None):
    """Perform one bounded, redirect-free JSON request to an allowed endpoint origin.

    Returns ``Response(status, data)`` (``status_code`` is an alias). A disallowed endpoint raises
    ``rest_framework.exceptions.ValidationError``; every other guard failure raises ``ProbeError``.
    """
    origin, base_path = split_endpoint(base_url)
    url = f'{origin}{base_path}{path}'
    headers = {'Accept': 'application/json'}
    if payload is not None:
        headers['Content-Type'] = 'application/json'
    headers.update(credential_header(credential_ref))
    session = _session()
    try:
        response = session.request(
            method,
            url,
            headers=headers,
            data=None if payload is None else json.dumps(payload, separators=(',', ':')),
            timeout=timeouts(),
            allow_redirects=False,
            stream=True,
        )
        try:
            if 300 <= response.status_code < 400:
                raise ProbeError('REDIRECT_NOT_ALLOWED', 'The service answered with a redirect.')
            body = _read_bounded(response, limit or max_bytes())
        finally:
            response.close()
    except ProbeError:
        raise
    except requests.Timeout as exc:
        raise ProbeError('TIMEOUT', 'The service did not answer in time.') from exc
    except requests.RequestException as exc:
        raise ProbeError('CONNECTION_FAILED', 'The service could not be reached.') from exc
    finally:
        session.close()
    data = None
    if body:
        try:
            data = json.loads(body.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            data = None
    return Response(status=response.status_code, data=data)


def _text(value):
    return value.strip()[:MAX_TEXT_LENGTH] if isinstance(value, str) and value.strip() else ''


def _texts(value):
    if not isinstance(value, (list, tuple)):
        return []
    result = []
    for item in value[:MAX_LIST_ITEMS]:
        text = _text(item)
        if text and text not in result:
            result.append(text)
    return result


def _capabilities(value):
    if not isinstance(value, dict):
        return None
    modes = [mode for mode in _texts(value.get('modes')) if mode in MODES]
    return {
        'modalities': _texts(value.get('modalities')),
        'control_types': _texts(value.get('control_types')),
        'modes': modes,
    }


def _runtime(value):
    if not isinstance(value, dict):
        return None
    runtime = {name: _text(value.get(name)) for name in ('provider', 'device', 'arch')}
    return runtime if all(runtime.values()) else None


def _ok(response):
    return 200 <= response.status_code < 300


def _failure(response):
    return Probe(ok=False, code=f'HTTP_{response.status_code}', message=f'The service answered HTTP {response.status_code}.')


def _version_from(data, model_key):
    """Pick the model description for ``model_key`` out of a ``/v1/version`` payload."""
    models = data.get('models')
    if isinstance(models, list):
        for entry in models:
            if isinstance(entry, dict) and _text(entry.get('model_key')) == model_key:
                return entry
    if _text(data.get('model_key')) in ('', model_key):
        return data
    return None


def _probe_native(base_url, model_key, credential_ref):
    ready = request(base_url, '/health/ready')
    if not _ok(ready):
        return _failure(ready)
    version = request(base_url, '/v1/version', credential_ref=credential_ref)
    if not _ok(version):
        return _failure(version)
    data = version.data if isinstance(version.data, dict) else None
    if data is None:
        return Probe(ok=False, code='INVALID_RESPONSE', message='The version endpoint did not return an object.')
    entry = _version_from(data, model_key)
    if entry is None:
        return Probe(ok=False, code='MODEL_KEY_MISMATCH', message='The service does not serve the registered model.')
    capabilities = _capabilities(entry.get('capabilities') or data.get('capabilities'))
    if capabilities is None or not capabilities['modalities'] or not capabilities['control_types']:
        return Probe(
            ok=False, code='CAPABILITIES_MISSING', message='The service did not report usable capabilities.'
        )
    return Probe(
        ok=True,
        model_version=_text(entry.get('model_version')),
        runtime=_runtime(entry.get('runtime') or data.get('runtime')),
        capabilities=capabilities,
        model_classes=tuple(_texts(entry.get('classes'))),
    )


def _probe_ls_ml(base_url, model_key, credential_ref):
    health = request(base_url, '/health')
    if not _ok(health):
        return _failure(health)
    setup = request(base_url, '/setup', credential_ref=credential_ref)
    if not _ok(setup):
        return _failure(setup)
    data = setup.data if isinstance(setup.data, dict) else {}
    capabilities = _capabilities(data.get('capabilities'))
    model_version = _text(data.get('model_version')) or _text(data.get('version'))
    if capabilities is None:
        label_config = data.get('label_config')
        if isinstance(label_config, str) and label_config.strip():
            from .compatibility import capabilities_from_config

            capabilities = capabilities_from_config(label_config)
    versions = request(base_url, '/versions', credential_ref=credential_ref)
    if _ok(versions) and isinstance(versions.data, dict):
        model_version = _text(versions.data.get(model_key)) or model_version
    if capabilities is None or not capabilities['control_types']:
        # Documented behaviour: an LS-compatible service without a version or setup capability
        # contract is reachable, but its capabilities stay unknown and cannot be bound.
        return Probe(
            ok=True,
            model_version=model_version,
            capabilities={'modalities': [], 'control_types': [], 'modes': []},
            model_classes=(),
        )
    capabilities['modes'] = [mode for mode in capabilities['modes'] if mode == 'batch'] or ['batch']
    return Probe(ok=True, model_version=model_version, capabilities=capabilities, model_classes=())


def probe_endpoint(*, endpoint, adapter, model_key, credential_ref=''):
    """Run one connectivity check. Never raises for transport problems: it returns a failed probe."""
    started = time.monotonic()

    def elapsed():
        return int((time.monotonic() - started) * 1000)

    try:
        split_endpoint(endpoint)
        if adapter == 'native_v1':
            result = _probe_native(endpoint, model_key, credential_ref)
        elif adapter == 'ls_ml':
            result = _probe_ls_ml(endpoint, model_key, credential_ref)
        else:
            result = Probe(ok=False, code='UNSUPPORTED_ADAPTER', message='The adapter is not supported.')
    except ProbeError as exc:
        result = Probe(ok=False, code=exc.code, message=exc.message)
    except serializers.ValidationError:
        result = Probe(ok=False, code='ENDPOINT_NOT_ALLOWED', message='The address is not an approved origin.')
    return Probe(
        ok=result.ok,
        code=result.code,
        message=result.message,
        latency_ms=elapsed(),
        model_version=result.model_version,
        runtime=result.runtime,
        capabilities=result.capabilities,
        model_classes=result.model_classes,
    )
