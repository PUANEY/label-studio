"""End-to-end over a real TCP socket: the actual CLI + uvicorn + ONNX Runtime CPU process.

This is the "real CPU" check used for acceptance evidence: the service is started
exactly as deployed (``python -m mzs_inference serve``), probed with the stdlib
HTTP client and stopped with SIGTERM.
"""

from __future__ import annotations

import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from helpers import RED, TOKEN, png, predict_body

SERVICE_ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def request(port: int, method: str, path: str, *, body: bytes | None = None, headers: dict | None = None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, data
    finally:
        connection.close()


@pytest.fixture(scope="module")
def server():
    port = _free_port()
    env = {
        **os.environ,
        "MZS_INFERENCE_AUTH_TOKEN": TOKEN,
        "MZS_INFERENCE_DEVICE": "cpu",
        "MZS_INFERENCE_HOST": "127.0.0.1",
        "MZS_INFERENCE_PORT": str(port),
        "MZS_INFERENCE_LOG_LEVEL": "info",
        "MZS_INFERENCE_MAX_BODY_BYTES": "8192",
        "MZS_INFERENCE_MAX_IMAGE_BYTES": "4096",
    }
    process = subprocess.Popen([sys.executable, "-m", "mzs_inference", "serve"], env=env, cwd=SERVICE_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    deadline = time.time() + 60
    last = None
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"server exited early: {process.stdout.read().decode()}")
        try:
            status, _headers, data = request(port, "GET", "/health/ready")
            last = (status, data)
            if status == 200:
                break
        except OSError as exc:
            last = exc
        time.sleep(0.2)
    else:
        process.kill()
        raise RuntimeError(f"server did not become ready: {last}")
    yield port, process
    process.send_signal(signal.SIGTERM)
    exit_code = process.wait(timeout=20)
    assert exit_code in (0, -signal.SIGTERM), f"unexpected shutdown exit {exit_code}: {process.stdout.read().decode()}"


def test_live_process_health_auth_version_and_predict(server):
    port, process = server
    status, _headers, data = request(port, "GET", "/health/live")
    assert status == 200 and json.loads(data)["status"] == "ok"
    status, _headers, data = request(port, "GET", "/health/ready")
    assert status == 200 and json.loads(data)["runtime"]["device"] == "cpu"

    status, _headers, _ = request(port, "GET", "/v1/version")
    assert status == 401
    status, headers, data = request(port, "GET", "/v1/version", headers={"Authorization": f"Bearer {TOKEN}"})
    version = json.loads(data)
    assert status == 200 and version["runtime"]["providers"] == ["CPUExecutionProvider"] and version["runtime"]["device"] == "cpu"
    assert headers["x-content-type-options"] == "nosniff" and headers.get("server") is None

    body = json.dumps(predict_body("synth-det", [png(RED, (64, 64))])).encode()
    status, _headers, data = request(port, "POST", "/v1/predict", body=body, headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    assert status == 200
    item = json.loads(data)["items"][0]
    assert item["status"] == "ok" and item["result"][0]["value"]["rectanglelabels"] == ["汽车"]

    status, _headers, data = request(port, "POST", "/v1/predict", body=b"{bad", headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    assert status == 400 and json.loads(data)["error"]["code"] == "INVALID_PARAMETER"

    oversized = b"x" * 8193
    status, headers, data = request(port, "POST", "/v1/predict", body=oversized, headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json", "Content-Length": str(len(oversized))})
    assert status == 413 and json.loads(data)["error"]["code"] == "PAYLOAD_TOO_LARGE"
    assert headers["connection"].lower() == "close"


def test_live_process_rejects_empty_and_incomplete_predict_requests(server):
    """Request-level schema errors must stay errors over real HTTP."""
    port, _process = server
    headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}

    for body in (b'{"items": []}', b"{}"):
        status, _response_headers, data = request(port, "POST", "/v1/predict", body=body, headers=headers)
        assert status == 400, data
        error = json.loads(data)["error"]
        assert error["code"] == "INVALID_PARAMETER", data
        assert error["message"] and error["request_id"]
