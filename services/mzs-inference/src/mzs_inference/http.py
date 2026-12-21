"""Minimal raw-ASGI HTTP layer (no web framework): routing, bounded bodies,
authentication, JSON envelopes, concurrency limits and structured logging.

Routes (architecture §6.3):

* ``GET  /health/live`` — process check, unauthenticated (internal network only).
* ``GET  /health/ready`` — 200 once every configured model is loaded, else 503.
* ``GET  /v1/version``  — authenticated; service/protocol/model versions, *actual* runtime, capabilities, limits.
* ``POST /v1/predict``  — authenticated; the ``native_v1`` prediction protocol.

The service never issues redirects, never makes outbound connections and
never logs credentials or media bytes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from . import __version__
from .auth import authenticate
from .config import Config
from .errors import (
    AUTHENTICATION_REQUIRED,
    INTERNAL_ERROR,
    INVALID_PARAMETER,
    METHOD_NOT_ALLOWED,
    NOT_FOUND,
    NOT_READY,
    PAYLOAD_TOO_LARGE,
    RATE_LIMITED,
    UNSUPPORTED_MEDIA_TYPE,
    UPSTREAM_TIMEOUT,
    ServiceError,
    error_envelope,
)
from .inference import Predictor
from .media import configure_pillow
from .models import ModelRegistry

LOG = logging.getLogger("mzs_inference.http")
MAX_HEADER_REQUEST_ID = 128


class _ClientDisconnected(Exception):
    pass


def _reject_constant(name: str):
    raise ValueError(f"non-finite JSON constant {name} is not allowed")


class App:
    """ASGI application; one instance per process, state is created on lifespan startup."""

    def __init__(self, config: Config):
        self.config = config
        self.registry: ModelRegistry | None = None
        self.predictor: Predictor | None = None
        self.executor: ThreadPoolExecutor | None = None
        self._semaphore: asyncio.Semaphore | None = None
        self.ready = False
        self.started_at: float | None = None

    def _concurrency_gate(self) -> asyncio.Semaphore:
        # asyncio primitives bind to the loop they are first used on; create it inside the running loop.
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self.config.max_concurrency)
        return self._semaphore

    # -- lifecycle -----------------------------------------------------------------------
    def _start(self) -> None:
        configure_pillow(self.config.max_pixels)
        registry = ModelRegistry(
            self.config.models_dir,
            device=self.config.device,
            model_keys=self.config.model_keys,
            default_model_key=self.config.default_model_key,
        )
        registry.load()
        self.registry = registry
        self.executor = ThreadPoolExecutor(max_workers=self.config.max_concurrency, thread_name_prefix="mzs-infer")
        self.predictor = Predictor(registry, self.config, self.executor)
        self.ready = True
        self.started_at = time.time()
        LOG.info(
            "ready service_version=%s models=%s runtime=%s",
            __version__,
            registry.keys(),
            registry.runtime_info(),
        )

    def _stop(self) -> None:
        self.ready = False
        if self.executor is not None:
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.executor = None
        self.registry = None
        self.predictor = None

    async def _lifespan(self, scope, receive, send) -> None:
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                try:
                    await asyncio.get_running_loop().run_in_executor(None, self._start)
                except Exception as exc:  # noqa: BLE001 - reported to the server, which exits
                    LOG.error("startup failed: %s", exc)
                    await send({"type": "lifespan.startup.failed", "message": str(exc)})
                    return
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                self._stop()
                await send({"type": "lifespan.shutdown.complete"})
                return

    # -- ASGI entry -----------------------------------------------------------------------
    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self._lifespan(scope, receive, send)
            return
        if scope["type"] != "http":  # websockets etc. are not supported
            raise RuntimeError(f"unsupported scope type {scope['type']!r}")
        await self._handle_http(scope, receive, send)

    # -- HTTP -----------------------------------------------------------------------------
    async def _handle_http(self, scope, receive, send) -> None:
        started = time.perf_counter()
        method = scope["method"].upper()
        path = scope["path"]
        headers = [(name.decode("latin-1").lower(), value.decode("latin-1")) for name, value in scope.get("headers", [])]
        request_id = next((value[:MAX_HEADER_REQUEST_ID] for name, value in headers if name == "x-request-id"), None) or uuid.uuid4().hex[:16]
        status = 500
        try:
            status, payload, extra = await self._route(method, path, headers, receive)
        except ServiceError as exc:
            status, payload, extra = exc.status, error_envelope(exc.code, exc.message, fields=exc.fields, request_id=request_id), exc.headers
        except _ClientDisconnected:
            LOG.info("client disconnected request_id=%s path=%s", request_id, path)
            return
        except Exception:  # noqa: BLE001 - last resort; details stay in the server log only
            LOG.exception("unhandled error request_id=%s path=%s", request_id, path)
            status, payload, extra = 500, error_envelope(INTERNAL_ERROR, "internal server error", fields=None, request_id=request_id), {}
        await self._send_json(send, status, payload, request_id=request_id, extra=extra)
        LOG.info(
            "%s %s -> %d request_id=%s duration_ms=%d",
            method,
            path,
            status,
            request_id,
            int((time.perf_counter() - started) * 1000),
        )

    async def _route(self, method: str, path: str, headers: list[tuple[str, str]], receive):
        if path in ("/health/live", "/health/ready"):
            self._require_method(method, "GET")
            return self._health(path)
        if path.startswith("/v1/"):
            ok, reason = authenticate(headers, self.config.auth_token)
            if not ok:
                raise ServiceError(
                    401,
                    AUTHENTICATION_REQUIRED,
                    "service credential missing or invalid",
                    headers={"www-authenticate": "Bearer"},
                )
            if not self.ready:
                raise ServiceError(503, NOT_READY, "models are not loaded yet")
            if path == "/v1/version":
                self._require_method(method, "GET")
                return 200, self._version_payload(), {}
            if path == "/v1/predict":
                self._require_method(method, "POST")
                return await self._predict(headers, receive)
            raise ServiceError(404, NOT_FOUND, f"unknown route {path}")
        raise ServiceError(404, NOT_FOUND, f"unknown route {path}")

    @staticmethod
    def _require_method(method: str, allowed: str) -> None:
        if method != allowed:
            raise ServiceError(405, METHOD_NOT_ALLOWED, f"{method} is not allowed here", headers={"allow": allowed})

    def _health(self, path: str):
        if path == "/health/live":
            return 200, {"status": "ok", "service_version": __version__}, {}
        if self.ready and self.registry is not None:
            return 200, {"status": "ready", "models": self.registry.keys(), "runtime": self.registry.runtime_info()}, {}
        return 503, {"status": "starting", "models": []}, {}

    def _limits(self) -> dict:
        cfg = self.config
        return {
            "max_batch_items": cfg.max_batch_items,
            "max_body_bytes": cfg.max_body_bytes,
            "max_image_bytes": cfg.max_image_bytes,
            "max_pixels": cfg.max_pixels,
            "max_results_per_item": cfg.max_results_per_item,
            "item_timeout_ms": cfg.item_timeout_ms,
            "request_timeout_ms": cfg.request_timeout_ms,
            "max_concurrency": cfg.max_concurrency,
            "default_min_score": cfg.default_min_score,
            "media": {"input_kinds": ["inline_base64"], "allowed_content_types": list(cfg.allowed_content_types)},
        }

    def _version_payload(self) -> dict:
        return self.registry.version_payload(__version__, self._limits())

    async def _predict(self, headers: list[tuple[str, str]], receive):
        content_type = next((value for name, value in headers if name == "content-type"), "")
        if content_type.split(";", 1)[0].strip().lower() != "application/json":
            raise ServiceError(415, UNSUPPORTED_MEDIA_TYPE, "Content-Type must be application/json", headers={"accept-post": "application/json"})
        declared = next((value for name, value in headers if name == "content-length"), None)
        if declared is not None:
            try:
                length = int(declared)
            except ValueError as exc:
                raise ServiceError(400, INVALID_PARAMETER, "Content-Length is not an integer", fields={"content-length": "invalid"}) from exc
            if length > self.config.max_body_bytes:
                raise ServiceError(
                    413,
                    PAYLOAD_TOO_LARGE,
                    f"request body of {length} bytes exceeds the limit of {self.config.max_body_bytes} bytes",
                    fields={"max_body_bytes": self.config.max_body_bytes},
                    headers={"connection": "close"},
                )
        body = await self._read_json(receive)
        assert self.predictor is not None
        gate = self._concurrency_gate()
        if gate.locked():
            raise ServiceError(429, RATE_LIMITED, "too many concurrent predict requests", headers={"retry-after": "1"})
        async with gate:
            try:
                return 200, await asyncio.wait_for(self.predictor.predict(body), self.config.request_timeout_ms / 1000.0), {}
            except asyncio.TimeoutError:
                raise ServiceError(
                    503,
                    UPSTREAM_TIMEOUT,
                    f"request exceeded the deadline of {self.config.request_timeout_ms} ms; retry the batch later",
                    fields={"request_timeout_ms": self.config.request_timeout_ms},
                    headers={"retry-after": "1"},
                ) from None

    async def _read_json(self, receive):
        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                raise _ClientDisconnected()
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self.config.max_body_bytes:
                raise ServiceError(
                    413,
                    PAYLOAD_TOO_LARGE,
                    f"request body exceeds the limit of {self.config.max_body_bytes} bytes",
                    fields={"max_body_bytes": self.config.max_body_bytes},
                    headers={"connection": "close"},
                )
            chunks.append(chunk)
            if not message.get("more_body"):
                break
        raw = b"".join(chunks)
        if not raw:
            raise ServiceError(400, INVALID_PARAMETER, "request body is empty", fields={"body": "empty"})
        try:
            parsed = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            raise ServiceError(400, INVALID_PARAMETER, f"request body is not valid JSON: {exc}", fields={"body": "invalid JSON"}) from exc
        if not isinstance(parsed, dict):
            raise ServiceError(400, INVALID_PARAMETER, "request body must be a JSON object", fields={"body": "must be an object"})
        return parsed

    async def _send_json(self, send, status: int, payload: dict, *, request_id: str, extra: dict[str, str]) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        headers = [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"cache-control", b"no-store"),
            (b"x-content-type-options", b"nosniff"),
            (b"x-request-id", request_id.encode("latin-1", "replace")),
        ]
        for name, value in extra.items():
            headers.append((name.encode("latin-1"), value.encode("latin-1")))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    # -- test/introspection helpers -------------------------------------------------------
    def ensure_started(self) -> None:
        """Load models synchronously (used by in-process tests and `mzs-inference check`)."""
        if not self.ready:
            self._start()


def create_app(config: Config) -> App:
    return App(config)
