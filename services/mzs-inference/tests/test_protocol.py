"""HTTP protocol behaviour at the ASGI layer: auth, routing, bounds, envelopes."""

from __future__ import annotations

import asyncio
import json

import pytest

from helpers import BLACK, TOKEN, call, png, predict_body
from mzs_inference import __version__
from mzs_inference.config import Config
from mzs_inference.http import create_app


def derived(config: Config, **overrides) -> Config:
    return Config(**{**config.__dict__, **overrides})


@pytest.fixture(scope="module")
def started(config):
    application = create_app(config)
    application.ensure_started()
    yield application
    application._stop()


def test_health_live_and_ready(started):
    live = call(started, "GET", "/health/live", token=None)
    assert live.status == 200 and live.json == {"status": "ok", "service_version": __version__}
    ready = call(started, "GET", "/health/ready", token=None)
    assert ready.status == 200 and ready.json["status"] == "ready"
    assert ready.json["models"] == ["synth-det", "synth-cls", "synth-seg"]
    assert ready.json["runtime"]["device"] == "cpu"


def test_not_ready_reports_503_before_models_load(config):
    fresh = create_app(config)  # lifespan not run yet
    assert call(fresh, "GET", "/health/ready", token=None).status == 503
    assert call(fresh, "GET", "/health/live", token=None).status == 200
    response = call(fresh, "GET", "/v1/version")
    assert response.status == 503 and response.json["error"]["code"] == "NOT_READY"


def test_version_reports_actual_runtime(started):
    response = call(started, "GET", "/v1/version")
    assert response.status == 200
    body = response.json
    assert body["service_version"] == __version__
    assert body["protocol_version"] == "1"
    assert body["adapter"] == "native_v1"
    assert body["model_key"] == "synth-det" and body["model_version"] == "1.0.0"
    assert body["runtime"]["provider"] == "onnxruntime"
    assert body["runtime"]["device"] == "cpu"
    assert body["runtime"]["providers"] == ["CPUExecutionProvider"]
    assert body["runtime"]["arch"]
    assert body["capabilities"] == {"modalities": ["image"], "control_types": ["RectangleLabels"], "modes": ["batch", "interactive"]}
    assert [m["model_key"] for m in body["models"]] == ["synth-det", "synth-cls", "synth-seg"]
    assert body["models"][1]["classes"] == ["dark", "bright", "colorful"]
    assert body["limits"]["media"] == {"input_kinds": ["inline_base64"], "allowed_content_types": ["image/png", "image/jpeg"]}
    assert TOKEN not in json.dumps(body)


def test_v1_requires_bearer_credential(started):
    missing = call(started, "GET", "/v1/version", token=None)
    assert missing.status == 401
    assert missing.json["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert missing.json["error"]["request_id"]
    assert missing.header("www-authenticate") == "Bearer"
    wrong = call(started, "GET", "/v1/version", token="0" * 64)
    assert wrong.status == 401
    scheme = call(started, "GET", "/v1/version", token=None, headers=[("Authorization", f"Basic {TOKEN}")])
    assert scheme.status == 401
    doubled = call(started, "GET", "/v1/version", token=None, headers=[("Authorization", f"Bearer {TOKEN}"), ("Authorization", f"Bearer {TOKEN}")])
    assert doubled.status == 401
    predict = call(started, "POST", "/v1/predict", body=b"{}", token=None)
    assert predict.status == 401


def test_unknown_route_and_wrong_method(started):
    assert call(started, "GET", "/v1/other").status == 404
    assert call(started, "GET", "/nope", token=None).status == 404
    method = call(started, "POST", "/v1/version", body=b"{}")
    assert method.status == 405 and method.header("allow") == "GET"
    assert call(started, "GET", "/v1/predict").status == 405
    assert call(started, "POST", "/health/live", body=b"{}", token=None).status == 405


def test_predict_requires_json_content_type(started):
    response = call(started, "POST", "/v1/predict", body=b"{}", headers=[("Content-Type", "text/plain")])
    assert response.status == 415 and response.header("accept-post") == "application/json"


def test_predict_rejects_invalid_json(started):
    for payload in (b"", b"{not json", b"[1,2]", b'{"a": NaN}', b"\xff\xfe"):
        response = call(started, "POST", "/v1/predict", body=payload)
        assert response.status == 400, payload
        assert response.json["error"]["code"] == "INVALID_PARAMETER"
        assert set(response.json["error"]) == {"code", "message", "fields", "request_id"}


def test_body_bound_is_enforced_with_and_without_content_length(config):
    small = create_app(derived(config, max_body_bytes=2048))
    small.ensure_started()
    big = b" " * 2049
    declared = call(small, "POST", "/v1/predict", body=big, headers=[("Content-Type", "application/json"), ("Content-Length", str(len(big)))])
    assert declared.status == 413 and declared.json["error"]["code"] == "PAYLOAD_TOO_LARGE"
    assert declared.header("connection") == "close"
    streamed = call(small, "POST", "/v1/predict", chunked=[big[:1000], big[1000:2000], big[2000:]])
    assert streamed.status == 413


def test_rate_limit_on_in_flight_requests(config):
    limited = create_app(derived(config, max_concurrency=1))
    limited.ensure_started()
    body = json.dumps(predict_body("synth-det", [png(BLACK, (64, 64))])).encode()

    async def scenario():
        gate = limited._concurrency_gate()
        await gate.acquire()  # hold the only slot
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/v1/predict",
            "headers": [(b"content-type", b"application/json"), (b"authorization", f"Bearer {TOKEN}".encode())],
        }
        sent = []

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            sent.append(message)

        await limited(scope, receive, send)
        return sent[0]["status"], {k.decode(): v.decode() for k, v in sent[0]["headers"]}

    status, headers = asyncio.run(scenario())
    assert status == 429 and headers["retry-after"] == "1"


def test_response_headers(started):
    response = call(started, "GET", "/v1/version", headers=[("X-Request-Id", "abc-123")])
    assert response.header("x-request-id") == "abc-123"
    assert response.header("cache-control") == "no-store"
    assert response.header("x-content-type-options") == "nosniff"
    assert response.header("content-type").startswith("application/json")
