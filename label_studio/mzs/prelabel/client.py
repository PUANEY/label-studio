"""I1 ``native_v1`` predict client (architecture §6.3).

Every call goes through :func:`mzs.model_registry.outbound.request`, so the operator origin
allowlist, redirect refusal, bounded time/size and credential handling apply here as well. The
client never holds a database transaction or row lock while the model runs.
"""

import hashlib
import json

from django.conf import settings
from mzs.jobs.worker import TemporaryJobError
from mzs.model_registry.outbound import ProbeError, request
from rest_framework.exceptions import ValidationError

DEFAULT_MAX_RESPONSE_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_RESULTS = 100
PERMANENT_PROBES = frozenset(
    {'REDIRECT_NOT_ALLOWED', 'CREDENTIAL_NOT_ALLOWED', 'CREDENTIAL_UNAVAILABLE', 'RESPONSE_TOO_LARGE'}
)


class UpstreamError(Exception):
    """A permanent upstream failure for the current job. ``code`` is a stable W0 error code."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class TemporaryUpstream(TemporaryJobError):
    """A transient failure with no published side effects; B3 retries it with backoff."""


def max_response_bytes():
    return int(getattr(settings, 'MZS_PRELABEL_MAX_RESPONSE_BYTES', DEFAULT_MAX_RESPONSE_BYTES))


def mapping_version(label_map):
    return hashlib.sha256(
        json.dumps(label_map or {}, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).hexdigest()[:16]


def predict(
    bound,
    *,
    request_id,
    mode,
    schema,
    controls,
    items,
    min_score,
    max_results=DEFAULT_MAX_RESULTS,
):
    """Call ``POST /v1/predict`` and return the parsed response object.

    ``items`` is ``[{task_id, inputs, input_revision}]`` in request order.
    """
    if bound.adapter != 'native_v1':
        raise UpstreamError('UNSUPPORTED_ADAPTER')
    payload = {
        'request_id': request_id,
        'model_key': bound.model_key,
        'model_version': bound.model_version,
        'mode': mode,
        'label_schema': {
            'config_digest': schema.config_digest,
            'output_controls': [
                {
                    'from_name': control.from_name,
                    'to_name': control.to_name,
                    'type': control.type,
                    'labels': list(control.labels),
                }
                for control in controls
            ],
        },
        'items': [{'task_id': item['task_id'], 'inputs': item['inputs'], 'context': {}} for item in items],
        'mapping_version': mapping_version(bound.label_map),
        'label_map': dict(bound.label_map or {}),
        'options': {'min_score': min_score, 'max_results': max_results},
    }
    try:
        response = request(
            bound.endpoint,
            '/v1/predict',
            method='POST',
            payload=payload,
            credential_ref=bound.credential_ref,
            limit=max_response_bytes(),
        )
    except ValidationError as exc:
        raise UpstreamError('MODEL_UNAVAILABLE') from exc
    except ProbeError as exc:
        if exc.code in PERMANENT_PROBES:
            raise UpstreamError('MODEL_UNAVAILABLE') from exc
        raise TemporaryUpstream(str(exc.code)) from exc
    status = response.status
    if status == 409:
        raise UpstreamError('MODEL_REVISION_CHANGED')
    if status == 422:
        raise UpstreamError('INCOMPATIBLE_CONFIG')
    if status == 413:
        raise UpstreamError('PAYLOAD_TOO_LARGE')
    if status in (400, 415):
        raise UpstreamError('UPSTREAM_REJECTED')
    if status in (401, 403, 404, 405):
        raise UpstreamError('MODEL_UNAVAILABLE')
    if not 200 <= status < 300:
        raise TemporaryUpstream(f'HTTP_{status}')
    if not isinstance(response.data, dict):
        raise UpstreamError('INVALID_MODEL_OUTPUT')
    return response.data
