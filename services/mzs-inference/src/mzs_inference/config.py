"""Environment-driven configuration with fail-closed validation.

Every limit that protects the service (request/body/image sizes, batch size,
timeouts, concurrency) is explicit and bounded. The service refuses to start
when configuration is invalid — in particular the service credential must be
provided and strong enough; there is no anonymous or "insecure" mode.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

PREFIX = "MZS_INFERENCE_"
DEFAULT_MODELS_DIR = Path(__file__).resolve().parents[2] / "models"
DEFAULT_PORT = 8090
MIN_TOKEN_LENGTH = 32
MAX_TOKEN_LENGTH = 512
# RFC 6750 b64token charset — keeps the credential header-safe.
_TOKEN_RE = re.compile(r"^[A-Za-z0-9\-._~+/]+=*$")
ALLOWED_CONTENT_TYPES = ("image/png", "image/jpeg")
DEVICES = ("auto", "cpu", "cuda")


class ConfigError(ValueError):
    """Raised when the environment describes an invalid or unsafe configuration."""


def _int(env: dict, name: str, default: int, *, minimum: int, maximum: int, errors: list[str]) -> int:
    raw = env.get(PREFIX + name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        errors.append(f"{PREFIX}{name} must be an integer, got {raw!r}")
        return default
    if not minimum <= value <= maximum:
        errors.append(f"{PREFIX}{name} must be in [{minimum}, {maximum}], got {value}")
        return default
    return value


def _float(env: dict, name: str, default: float, *, minimum: float, maximum: float, errors: list[str]) -> float:
    raw = env.get(PREFIX + name)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        errors.append(f"{PREFIX}{name} must be a number, got {raw!r}")
        return default
    if not minimum <= value <= maximum:
        errors.append(f"{PREFIX}{name} must be in [{minimum}, {maximum}], got {value}")
        return default
    return value


def _choice(env: dict, name: str, default: str, options: tuple[str, ...], errors: list[str]) -> str:
    raw = env.get(PREFIX + name)
    if raw is None or raw == "":
        return default
    if raw not in options:
        errors.append(f"{PREFIX}{name} must be one of {', '.join(options)}, got {raw!r}")
        return default
    return raw


def _load_token(env: dict, errors: list[str]) -> str:
    inline = env.get(PREFIX + "AUTH_TOKEN")
    token_file = env.get(PREFIX + "AUTH_TOKEN_FILE")
    if inline and token_file:
        errors.append(f"set only one of {PREFIX}AUTH_TOKEN or {PREFIX}AUTH_TOKEN_FILE")
        return ""
    if token_file:
        path = Path(token_file)
        try:
            inline = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            errors.append(f"{PREFIX}AUTH_TOKEN_FILE is not readable: {exc.strerror or exc}")
            return ""
    elif inline:
        inline = inline.strip()
    if not inline:
        errors.append(
            f"missing service credential: set {PREFIX}AUTH_TOKEN or {PREFIX}AUTH_TOKEN_FILE "
            f"(generate with `openssl rand -hex 32`)"
        )
        return ""
    if not MIN_TOKEN_LENGTH <= len(inline) <= MAX_TOKEN_LENGTH:
        errors.append(f"service credential must be {MIN_TOKEN_LENGTH}-{MAX_TOKEN_LENGTH} characters long")
        return ""
    if not _TOKEN_RE.match(inline):
        errors.append("service credential contains characters outside the RFC 6750 b64token alphabet")
        return ""
    return inline


@dataclass(frozen=True)
class Config:
    auth_token: str
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    models_dir: Path = DEFAULT_MODELS_DIR
    model_keys: tuple[str, ...] = ()  # empty = every model in the manifest
    default_model_key: str | None = None  # None = first manifest entry
    device: str = "cpu"
    max_body_bytes: int = 16 * 1024 * 1024
    max_image_bytes: int = 2 * 1024 * 1024
    max_pixels: int = 25_000_000
    max_batch_items: int = 16
    max_results_per_item: int = 100
    item_timeout_ms: int = 5_000
    request_timeout_ms: int = 30_000
    max_concurrency: int = 4
    default_min_score: float = 0.35
    allowed_content_types: tuple[str, ...] = ALLOWED_CONTENT_TYPES
    tls_cert_file: Path | None = None
    tls_key_file: Path | None = None
    log_level: str = "info"
    extra_headers: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: dict | None = None) -> "Config":
        env = dict(os.environ if env is None else env)
        errors: list[str] = []
        token = _load_token(env, errors)

        host = env.get(PREFIX + "HOST") or "127.0.0.1"
        if not re.match(r"^[A-Za-z0-9.\-:_\[\]]+$", host):
            errors.append(f"{PREFIX}HOST has an invalid value: {host!r}")
        port = _int(env, "PORT", DEFAULT_PORT, minimum=1, maximum=65535, errors=errors)

        models_dir = Path(env.get(PREFIX + "MODELS_DIR") or DEFAULT_MODELS_DIR)
        if env.get(PREFIX + "MODELS_DIR") and not models_dir.is_dir():
            errors.append(f"{PREFIX}MODELS_DIR is not a directory: {models_dir}")
        keys = tuple(k.strip() for k in env.get(PREFIX + "MODEL_KEYS", "").split(",") if k.strip())
        default_key = env.get(PREFIX + "DEFAULT_MODEL_KEY") or None
        if default_key is not None and keys and default_key not in keys:
            errors.append(f"{PREFIX}DEFAULT_MODEL_KEY {default_key!r} is not listed in {PREFIX}MODEL_KEYS")

        device = _choice(env, "DEVICE", "cpu", DEVICES, errors)
        tls_cert = env.get(PREFIX + "TLS_CERT_FILE") or None
        tls_key = env.get(PREFIX + "TLS_KEY_FILE") or None
        if bool(tls_cert) != bool(tls_key):
            errors.append(f"{PREFIX}TLS_CERT_FILE and {PREFIX}TLS_KEY_FILE must be set together")
        for name, value in (("TLS_CERT_FILE", tls_cert), ("TLS_KEY_FILE", tls_key)):
            if value and not Path(value).is_file():
                errors.append(f"{PREFIX}{name} is not a file: {value}")

        max_body = _int(env, "MAX_BODY_BYTES", 16 * 1024 * 1024, minimum=1024, maximum=1024 * 1024 * 1024, errors=errors)
        max_image = _int(env, "MAX_IMAGE_BYTES", 2 * 1024 * 1024, minimum=1024, maximum=1024 * 1024 * 1024, errors=errors)
        max_items = _int(env, "MAX_BATCH_ITEMS", 16, minimum=1, maximum=256, errors=errors)
        max_results = _int(env, "MAX_RESULTS_PER_ITEM", 100, minimum=1, maximum=10_000, errors=errors)
        item_timeout = _int(env, "ITEM_TIMEOUT_MS", 5_000, minimum=50, maximum=600_000, errors=errors)
        request_timeout = _int(env, "REQUEST_TIMEOUT_MS", 30_000, minimum=100, maximum=3_600_000, errors=errors)
        concurrency = _int(env, "MAX_CONCURRENCY", 4, minimum=1, maximum=256, errors=errors)
        max_pixels = _int(env, "MAX_PIXELS", 25_000_000, minimum=1024, maximum=1_000_000_000, errors=errors)
        min_score = _float(env, "DEFAULT_MIN_SCORE", 0.35, minimum=0.0, maximum=1.0, errors=errors)
        log_level = _choice(env, "LOG_LEVEL", "info", ("critical", "error", "warning", "info", "debug", "trace"), errors=errors)

        if max_image * 2 > max_body:
            errors.append(f"{PREFIX}MAX_IMAGE_BYTES must be at most half of {PREFIX}MAX_BODY_BYTES (base64 expands input)")
        if item_timeout > request_timeout:
            errors.append(f"{PREFIX}ITEM_TIMEOUT_MS must not exceed {PREFIX}REQUEST_TIMEOUT_MS")

        if errors:
            raise ConfigError("invalid mzs-inference configuration:\n  - " + "\n  - ".join(errors))

        return cls(
            auth_token=token,
            host=host,
            port=port,
            models_dir=models_dir,
            model_keys=keys,
            default_model_key=default_key,
            device=device,
            max_body_bytes=max_body,
            max_image_bytes=max_image,
            max_pixels=max_pixels,
            max_batch_items=max_items,
            max_results_per_item=max_results,
            item_timeout_ms=item_timeout,
            request_timeout_ms=request_timeout,
            max_concurrency=concurrency,
            default_min_score=min_score,
            tls_cert_file=Path(tls_cert) if tls_cert else None,
            tls_key_file=Path(tls_key) if tls_key else None,
            log_level=log_level,
        )

    def redacted(self) -> dict:
        """Configuration as shown by `mzs-inference check` — never includes the credential."""
        return {
            "host": self.host,
            "port": self.port,
            "models_dir": str(self.models_dir),
            "model_keys": list(self.model_keys) or "all",
            "default_model_key": self.default_model_key or "first-in-manifest",
            "device": self.device,
            "max_body_bytes": self.max_body_bytes,
            "max_image_bytes": self.max_image_bytes,
            "max_pixels": self.max_pixels,
            "max_batch_items": self.max_batch_items,
            "max_results_per_item": self.max_results_per_item,
            "item_timeout_ms": self.item_timeout_ms,
            "request_timeout_ms": self.request_timeout_ms,
            "max_concurrency": self.max_concurrency,
            "default_min_score": self.default_min_score,
            "allowed_content_types": list(self.allowed_content_types),
            "tls": bool(self.tls_cert_file),
            "auth": "bearer (configured, redacted)",
        }


__all__ = ["Config", "ConfigError", "PREFIX", "ALLOWED_CONTENT_TYPES", "DEFAULT_MODELS_DIR", "MIN_TOKEN_LENGTH"]
