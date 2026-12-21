"""Shared helpers for the mzs-inference test-suite (no third-party test HTTP client)."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import secrets
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

TOKEN = secrets.token_hex(32)


def png(color: tuple[int, int, int] | Image.Image, size: tuple[int, int] = (320, 240)) -> bytes:
    if isinstance(color, Image.Image):
        image = color
    else:
        image = Image.new("RGB", size, color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def jpeg(color: tuple[int, int, int], size: tuple[int, int] = (320, 240), quality: int = 95) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def split_image(left: tuple[int, int, int], right: tuple[int, int, int], size: tuple[int, int] = (320, 240)) -> Image.Image:
    image = Image.new("RGB", size, left)
    for x in range(size[0] // 2, size[0]):
        for y in range(size[1]):
            image.putpixel((x, y), right)
    return image


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def inline(data: bytes, content_type: str = "image/png", kind: str = "inline_base64") -> dict:
    return {"kind": kind, "content_type": content_type, "data_base64": b64(data)}


RED = (220, 30, 30)
GREEN = (30, 200, 60)
BLUE = (30, 60, 220)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
GRAY = (128, 128, 128)

SCHEMAS = {
    "synth-det": {
        "config_digest": "fixture-det-xml-v1",
        "output_controls": [{"from_name": "bboxes", "to_name": "image", "type": "RectangleLabels", "labels": ["汽车", "行人", "自行车"]}],
    },
    "synth-cls": {
        "config_digest": "fixture-cls-xml-v1",
        "output_controls": [{"from_name": "choice", "to_name": "image", "type": "Choices", "labels": ["夜间", "白天", "彩色"]}],
    },
    "synth-seg": {
        "config_digest": "fixture-seg-xml-v1",
        "output_controls": [{"from_name": "region", "to_name": "image", "type": "PolygonLabels", "labels": ["水体", "植被", "车辆"]}],
    },
}
LABEL_MAPS = {
    "synth-det": {"red": "汽车", "green": "行人", "blue": "自行车"},
    "synth-cls": {"dark": "夜间", "bright": "白天", "colorful": "彩色"},
    "synth-seg": {"blue": "水体", "green": "植被", "red": "车辆"},
}


def predict_body(
    model_key: str,
    images: list[bytes | dict],
    *,
    label_map: dict | None = None,
    mode: str = "batch",
    model_version: str | None = "1.0.0",
    request_id: str = "req-test-1",
    schema: dict | None = None,
    options: dict | None = None,
    task_ids: list[Any] | None = None,
    content_type: str = "image/png",
    to_name: str = "image",
    extra: dict | None = None,
) -> dict:
    items = []
    for index, image in enumerate(images):
        media = image if isinstance(image, dict) else inline(image, content_type)
        items.append({"task_id": (task_ids[index] if task_ids else index + 1), "inputs": {to_name: media}})
    body = {
        "request_id": request_id,
        "model_key": model_key,
        "mode": mode,
        "label_schema": schema or SCHEMAS[model_key],
        "items": items,
        "mapping_version": "map-1",
    }
    if model_version is not None:
        body["model_version"] = model_version
    if label_map is None:
        body["label_map"] = LABEL_MAPS[model_key]
    elif label_map != {}:
        body["label_map"] = label_map
    if options:
        body["options"] = options
    if extra:
        body.update(extra)
    return body


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes
    json: Any = field(default=None)

    def header(self, name: str) -> str | None:
        return self.headers.get(name.lower())


def call(app, method: str, path: str, *, body: bytes | None = None, headers: list[tuple[str, str]] | None = None, token: str | None = TOKEN, chunked: list[bytes] | None = None) -> Response:
    """Drive the ASGI app in-process on a fresh event loop (as uvicorn would, minus the socket)."""
    if headers is None and (body is not None or chunked is not None):
        headers = [("content-type", "application/json")]
    raw_headers = [(name.lower().encode("latin-1"), value.encode("latin-1")) for name, value in (headers or [])]
    if token is not None:
        raw_headers.append((b"authorization", f"Bearer {token}".encode("latin-1")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("latin-1"),
        "query_string": b"",
        "root_path": "",
        "headers": raw_headers,
        "client": ("127.0.0.1", 40000),
        "server": ("testserver", 80),
    }
    if chunked is not None:
        messages = [{"type": "http.request", "body": chunk, "more_body": index < len(chunked) - 1} for index, chunk in enumerate(chunked)]
    else:
        payload = body or b""
        messages = [{"type": "http.request", "body": payload, "more_body": False}]
    sent: list[dict] = []

    async def receive():
        return messages.pop(0) if messages else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(message for message in sent if message["type"] == "http.response.start")
    payload = b"".join(message.get("body", b"") for message in sent if message["type"] == "http.response.body")
    response_headers = {name.decode("latin-1").lower(): value.decode("latin-1") for name, value in start["headers"]}
    parsed = None
    if payload:
        parsed = json.loads(payload.decode("utf-8"))
    return Response(status=start["status"], headers=response_headers, body=payload, json=parsed)
