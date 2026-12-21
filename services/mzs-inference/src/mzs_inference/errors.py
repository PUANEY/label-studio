"""Error codes and the JSON error envelope shared by every endpoint.

The envelope follows the W0 contract (``docs/maizhishu/contracts/jobs-and-errors.md``):
``{"error": {"code": ..., "message": ..., "fields": {...}?, "request_id": ...}}``.
Codes reuse the platform dictionary wherever a code exists there
(``INVALID_PARAMETER``, ``AUTHENTICATION_REQUIRED``, ``NOT_FOUND``,
``MODEL_REVISION_CHANGED``, ``INCOMPATIBLE_CONFIG``, ``RATE_LIMITED``); the
remaining codes are service-specific and documented in the service README.
"""

from __future__ import annotations

from typing import Any

# ---- request-level codes (HTTP status + error.code) ---------------------------------
INVALID_PARAMETER = "INVALID_PARAMETER"  # 400 malformed JSON / schema violation
AUTHENTICATION_REQUIRED = "AUTHENTICATION_REQUIRED"  # 401 missing or invalid service credential
METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"  # 405
NOT_FOUND = "NOT_FOUND"  # 404 unknown route
MODEL_NOT_FOUND = "MODEL_NOT_FOUND"  # 404 model_key is not loaded by this instance
MODEL_REVISION_CHANGED = "MODEL_REVISION_CHANGED"  # 409 model_version differs from the loaded model
PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"  # 413 request body exceeds the configured bound
UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"  # 415 Content-Type is not application/json
INCOMPATIBLE_CONFIG = "INCOMPATIBLE_CONFIG"  # 422 label schema / label map incompatible with the model
UNSUPPORTED_INPUT = "UNSUPPORTED_INPUT"  # 422 media source kind not implemented (e.g. url, storage_ref)
RATE_LIMITED = "RATE_LIMITED"  # 429 too many in-flight predict requests
INTERNAL_ERROR = "INTERNAL_ERROR"  # 500 unexpected failure
NOT_READY = "NOT_READY"  # 503 models are not loaded yet
UPSTREAM_TIMEOUT = "UPSTREAM_TIMEOUT"  # 503 request-level deadline exceeded (transient)

# ---- item-level codes (items[].error_code, status=error) ---------------------------
ITEM_INPUT_TOO_LARGE = "INPUT_TOO_LARGE"
ITEM_UNSUPPORTED_MEDIA = "UNSUPPORTED_MEDIA"
ITEM_INVALID_MEDIA = "INVALID_MEDIA"
ITEM_INFERENCE_FAILED = "INFERENCE_FAILED"
ITEM_TIMEOUT = "TIMEOUT"
ITEM_UNKNOWN_LABEL = "UNKNOWN_LABEL"

# ---- item-level warnings (items[].warnings) ----------------------------------------
WARN_UNMAPPED_LABEL = "UNMAPPED_LABEL"
WARN_BELOW_THRESHOLD = "BELOW_THRESHOLD"
WARN_RESULTS_TRUNCATED = "RESULTS_TRUNCATED"
WARN_CONTEXT_IGNORED = "CONTEXT_IGNORED"
WARN_DEGENERATE_GEOMETRY = "DEGENERATE_GEOMETRY"
WARN_CLIPPED_GEOMETRY = "CLIPPED_GEOMETRY"

REQUEST_LEVEL_CODES = frozenset(
    {
        INVALID_PARAMETER,
        AUTHENTICATION_REQUIRED,
        METHOD_NOT_ALLOWED,
        NOT_FOUND,
        MODEL_NOT_FOUND,
        MODEL_REVISION_CHANGED,
        PAYLOAD_TOO_LARGE,
        UNSUPPORTED_MEDIA_TYPE,
        INCOMPATIBLE_CONFIG,
        UNSUPPORTED_INPUT,
        RATE_LIMITED,
        INTERNAL_ERROR,
        NOT_READY,
        UPSTREAM_TIMEOUT,
    }
)
ITEM_ERROR_CODES = frozenset(
    {
        ITEM_INPUT_TOO_LARGE,
        ITEM_UNSUPPORTED_MEDIA,
        ITEM_INVALID_MEDIA,
        ITEM_INFERENCE_FAILED,
        ITEM_TIMEOUT,
        ITEM_UNKNOWN_LABEL,
    }
)
WARNING_CODES = frozenset(
    {
        WARN_UNMAPPED_LABEL,
        WARN_BELOW_THRESHOLD,
        WARN_RESULTS_TRUNCATED,
        WARN_CONTEXT_IGNORED,
        WARN_DEGENERATE_GEOMETRY,
        WARN_CLIPPED_GEOMETRY,
    }
)


class ServiceError(Exception):
    """An error that maps 1:1 to an HTTP response with a stable ``error.code``."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        fields: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields
        self.headers = headers or {}


class ItemError(Exception):
    """Raised while processing one item; converted into ``status=error`` for that item only."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def error_envelope(code: str, message: str, *, fields: dict[str, Any] | None, request_id: str) -> dict:
    body: dict[str, Any] = {"code": code, "message": message}
    if fields:
        body["fields"] = fields
    body["request_id"] = request_id
    return {"error": body}
