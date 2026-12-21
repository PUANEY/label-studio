"""Service-credential check for ``/v1/*`` (RFC 6750 bearer tokens).

The platform presents ``Authorization: Bearer <credential>``; the comparison
is constant-time and exactly one credential is accepted (rotate by restarting
the service with a new ``MZS_INFERENCE_AUTH_TOKEN[_FILE]``). Health probes are
intentionally unauthenticated and must stay on the internal network.
"""

from __future__ import annotations

import hmac

TOKEN_PREFIX = "bearer "


def authenticate(headers: list[tuple[str, str]], expected_token: str) -> tuple[bool, str]:
    """Return ``(ok, reason)``; ``reason`` is safe to log (never contains the token)."""
    supplied = [value for name, value in headers if name == "authorization"]
    if not supplied:
        return False, "missing Authorization header"
    if len(supplied) > 1:
        return False, "multiple Authorization headers"
    value = supplied[0].strip()
    scheme, _, token = value.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return False, "authorization scheme must be Bearer"
    token = token.strip()
    if len(token) > 512:
        return False, "credential has invalid length"
    if hmac.compare_digest(token.encode("utf-8"), expected_token.encode("utf-8")):
        return True, "ok"
    return False, "invalid credential"
