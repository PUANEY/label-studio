"""Real ONNX Runtime CPU inference through the predict protocol (the three fixtures)."""

from __future__ import annotations

import io
import json
import sys

import pytest
from PIL import Image

from helpers import BLACK, BLUE, GRAY, GREEN, RED, SCHEMAS, WHITE, call, inline, jpeg, png, predict_body, split_image
from mzs_inference.http import create_app

pytestmark = pytest.mark.usefixtures("started")


@pytest.fixture(scope="module")
def started(config):
    application = create_app(config)
    application.ensure_started()
    yield application
    application._stop()


def predict(started, body: dict):
    return call(started, "POST", "/v1/predict", body=json.dumps(body).encode("utf-8"))


# -- detection ------------------------------------------------------------------------


def test_detection_red_image_yields_one_labelled_box(started):
    response = predict(started, predict_body("synth-det", [png(RED)]))
    assert response.status == 200, response.json
    body = response.json
    assert set(body) == {"request_id", "model_version", "mapping_version", "items", "timings_ms"}
    assert body["request_id"] == "req-test-1" and body["model_version"] == "1.0.0" and body["mapping_version"] == "map-1"
    assert set(body["timings_ms"]) == {"preprocess_ms", "inference_ms", "postprocess_ms"}
    (item,) = body["items"]
    assert item["task_id"] == 1 and item["status"] == "ok" and item["score"] == 1.0
    assert item["warnings"] == ["BELOW_THRESHOLD"]
    (result,) = item["result"]
    assert result["type"] == "rectanglelabels" and result["from_name"] == "bboxes" and result["to_name"] == "image"
    assert result["original_width"] == 320 and result["original_height"] == 240 and result["image_rotation"] == 0
    assert result["value"] == {"x": 0.0, "y": 0.0, "width": 100.0, "height": 100.0, "rotation": 0, "rectanglelabels": ["汽车"]}
    assert result["score"] == 1.0 and len(result["id"]) == 10


def test_detection_two_colour_image_yields_two_boxes(started):
    response = predict(started, predict_body("synth-det", [png(split_image(RED, GREEN))], label_map={"0": "汽车", "1": "行人", "blue": None}))
    assert response.status == 200, response.json
    (item,) = response.json["items"]
    labels = sorted(r["value"]["rectanglelabels"][0] for r in item["result"])
    assert labels == ["汽车", "行人"]
    red = next(r for r in item["result"] if r["value"]["rectanglelabels"] == ["汽车"])
    assert red["value"]["x"] == 0.0 and red["value"]["y"] == 0.0
    assert red["value"]["width"] == pytest.approx(50.0, abs=1.0)
    assert red["value"]["height"] == pytest.approx(100.0, abs=1.0)
    assert item["score"] == 1.0
    assert "UNMAPPED_LABEL:blue" not in item["warnings"]  # blue row was below threshold, so it was never mapped


def test_detection_gray_image_has_no_result(started):
    response = predict(started, predict_body("synth-det", [png(GRAY)]))
    (item,) = response.json["items"]
    assert item["status"] == "no_result" and item["result"] == [] and "score" not in item
    assert item["warnings"] == ["BELOW_THRESHOLD"]


def test_detection_results_can_be_capped(started):
    response = predict(started, predict_body("synth-det", [png(split_image(RED, GREEN))], options={"max_results": 1}))
    (item,) = response.json["items"]
    assert len(item["result"]) == 1 and "RESULTS_TRUNCATED" in item["warnings"]


def test_min_score_option_filters_results(started):
    response = predict(started, predict_body("synth-det", [png(RED)], options={"min_score": 1.0 + 1e-9}))
    assert response.status == 400 and response.json["error"]["fields"] == {"options.min_score": "invalid"}
    response = predict(started, predict_body("synth-cls", [png(RED)], options={"min_score": 0.99}))
    (item,) = response.json["items"]
    assert item["status"] == "no_result" and item["warnings"] == ["BELOW_THRESHOLD"]


# -- classification -------------------------------------------------------------------


@pytest.mark.parametrize(
    "image, label",
    [(png(BLACK), "夜间"), (jpeg(WHITE), "白天"), (png(RED), "彩色"), (jpeg(BLUE), "彩色")],
)
def test_classification_maps_top_class(started, image, label):
    response = predict(started, predict_body("synth-cls", [image], content_type="image/png" if image.startswith(b"\x89PNG") else "image/jpeg"))
    assert response.status == 200, response.json
    (item,) = response.json["items"]
    assert item["status"] == "ok"
    (result,) = item["result"]
    assert result["type"] == "choices" and result["from_name"] == "choice" and result["to_name"] == "image"
    assert result["value"] == {"choices": [label]}
    assert item["score"] == result["score"] and 0.0 <= item["score"] <= 1.0
    assert "original_width" not in result


def test_classification_without_label_map_uses_model_class_names(started):
    response = predict(started, predict_body("synth-cls", [png(BLACK)], label_map={}, schema={"config_digest": "d", "output_controls": [{"from_name": "c", "to_name": "image", "type": "choices", "labels": ["dark", "bright", "colorful"]}]}))
    (item,) = response.json["items"]
    assert item["result"][0]["value"] == {"choices": ["dark"]}


# -- segmentation ---------------------------------------------------------------------


def test_segmentation_blue_image_yields_labelled_polygon(started):
    response = predict(started, predict_body("synth-seg", [png(BLUE)]))
    assert response.status == 200, response.json
    (item,) = response.json["items"]
    assert item["status"] == "ok" and item["score"] == 1.0
    (result,) = item["result"]
    assert result["type"] == "polygonlabels" and result["original_width"] == 320 and result["original_height"] == 240
    points = result["value"]["points"]
    assert len(points) == 16 and result["value"]["polygonlabels"] == ["水体"]
    assert all(isinstance(point, list) and len(point) == 2 for point in points)
    assert all(0.0 <= x <= 100.0 and 0.0 <= y <= 100.0 for x, y in points)
    assert max(x for x, _y in points) == 100.0 and min(x for x, _y in points) == 0.0
    assert "CLIPPED_GEOMETRY" not in item["warnings"]


# -- batches, alignment, determinism --------------------------------------------------


def test_batch_keeps_task_alignment_and_isolates_item_errors(started):
    images = [png(RED), {"kind": "inline_base64", "content_type": "image/png", "data_base64": "aGVsbG8="}, png(GREEN), png(BLUE)]
    response = predict(started, predict_body("synth-det", images, task_ids=[41, 42, 43, 44]))
    assert response.status == 200
    items = response.json["items"]
    assert [i["task_id"] for i in items] == [41, 42, 43, 44]
    assert [i["status"] for i in items] == ["ok", "error", "ok", "ok"]
    assert items[1]["error_code"] == "INVALID_MEDIA" and items[1]["result"] == []
    assert items[0]["result"][0]["value"]["rectanglelabels"] == ["汽车"]
    assert items[3]["result"][0]["value"]["rectanglelabels"] == ["自行车"]
    assert len({items[0]["result"][0]["id"], items[2]["result"][0]["id"], items[3]["result"][0]["id"]}) == 3


def test_repeated_requests_are_deterministic(started):
    body = predict_body("synth-seg", [png(split_image(BLUE, GREEN))])
    first = predict(started, body).json["items"]
    second = predict(started, body).json["items"]
    assert first == second


def test_interactive_mode_accepts_exactly_one_item(started):
    one = predict(started, predict_body("synth-cls", [png(WHITE)], mode="interactive"))
    assert one.status == 200 and one.json["items"][0]["result"][0]["value"] == {"choices": ["白天"]}
    two = predict(started, predict_body("synth-cls", [png(WHITE), png(BLACK)], mode="interactive"))
    assert two.status == 400 and two.json["error"]["fields"] == {"items": "got 2"}


def test_context_is_ignored_with_warning(started):
    body = predict_body("synth-cls", [png(WHITE)])
    body["items"][0]["context"] = {"key": "smoothing", "value": 0.5}
    (item,) = predict(started, body).json["items"]
    assert item["status"] == "ok" and item["warnings"] == ["CONTEXT_IGNORED"]


def test_string_task_ids_are_preserved(started):
    response = predict(started, predict_body("synth-cls", [png(WHITE)], task_ids=["task-a"]))
    assert response.json["items"][0]["task_id"] == "task-a"


# -- media bounds (per item) ----------------------------------------------------------


def test_item_level_media_errors(config):
    app = create_app(type(config)(**{**config.__dict__, "max_image_bytes": 4096}))
    app.ensure_started()
    try:
        cases = {
            "INPUT_TOO_LARGE": inline(b"x" * 4097),
            "UNSUPPORTED_MEDIA": inline(png(RED), content_type="video/mp4"),
            "UNSUPPORTED_MEDIA-animated": inline(_apng()),
            "INVALID_MEDIA-corrupt": inline(b"definitely not an image"),
            "INVALID_MEDIA-mismatch": inline(png(RED), content_type="image/jpeg"),
            "INVALID_MEDIA-truncated": inline(jpeg(GREEN)[:-40], content_type="image/jpeg"),
        }
        images = list(cases.values())
        response = call(app, "POST", "/v1/predict", body=json.dumps(predict_body("synth-cls", images, task_ids=list(range(len(images))))).encode())
        assert response.status == 200
        assert [i["error_code"] for i in response.json["items"]] == [
            "INPUT_TOO_LARGE",
            "UNSUPPORTED_MEDIA",
            "UNSUPPORTED_MEDIA",
            "INVALID_MEDIA",
            "INVALID_MEDIA",
            "INVALID_MEDIA",
        ]
        assert all(i["status"] == "error" for i in response.json["items"])
    finally:
        app._stop()


def test_exif_orientation_is_applied_to_original_dimensions(started):
    image = Image.new("RGB", (320, 240), GREEN)
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90° CW for display
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif.tobytes())
    response = predict(started, predict_body("synth-det", [buffer.getvalue()], content_type="image/jpeg"))
    (item,) = response.json["items"]
    assert item["result"][0]["original_width"] == 240 and item["result"][0]["original_height"] == 320


def _apng() -> bytes:
    buffer = io.BytesIO()
    frames = [Image.new("RGB", (32, 32), RED), Image.new("RGB", (32, 32), BLUE)]
    frames[0].save(buffer, format="PNG", save_all=True, append_images=frames[1:], duration=100)
    return buffer.getvalue()


# -- request-level validation ---------------------------------------------------------


def test_request_level_rejections(started):
    def expect(body, status, code, fields=None):
        response = predict(started, body)
        assert response.status == status, response.json
        assert response.json["error"]["code"] == code, response.json
        if fields is not None:
            assert response.json["error"]["fields"] == fields, response.json
        return response.json["error"]

    base = lambda **kw: predict_body("synth-det", [png(RED, (64, 64))], **kw)  # noqa: E731
    expect(predict_body("synth-det", [png(RED)], schema=SCHEMAS["synth-cls"]), 422, "INCOMPATIBLE_CONFIG")
    expect(predict_body("synth-det", [png(RED)], label_map={"red": "不存在的标签", "green": "行人", "blue": "自行车"}), 422, "INCOMPATIBLE_CONFIG", {"label_map": {"unknown_labels": ["不存在的标签"], "schema_labels": ["汽车", "行人", "自行车"]}})
    expect(predict_body("synth-det", [png(RED)], label_map={"crimson": "汽车"}), 422, "INCOMPATIBLE_CONFIG", {"label_map": {"unknown_keys": ["crimson"], "model_classes": ["red", "green", "blue"]}})
    # class indices are accepted as label_map keys
    response = predict(started, predict_body("synth-det", [png(RED)], label_map={"0": "汽车", "1": "行人", "2": "自行车"}))
    assert response.status == 200 and response.json["items"][0]["result"][0]["value"]["rectanglelabels"] == ["汽车"]
    error = expect(predict_body("synth-det", [png(RED)], model_version="9.9.9"), 409, "MODEL_REVISION_CHANGED")
    assert error["fields"] == {"model_version": {"requested": "9.9.9", "loaded": "1.0.0"}}
    expect(predict_body("synth-det", [png(RED)], model_version=None) | {"model_key": "nope"}, 404, "MODEL_NOT_FOUND")
    expect(predict_body("synth-det", [png(RED), png(GREEN)], task_ids=[5, 5]), 400, "INVALID_PARAMETER", {"items[1].task_id": "duplicate"})
    expect(predict_body("synth-det", [inline(png(RED), kind="url") | {"url": "https://example.invalid/a.png"}]), 422, "UNSUPPORTED_INPUT")
    expect(predict_body("synth-det", []), 400, "INVALID_PARAMETER", {"items": "empty"})
    expect(predict_body("synth-det", [png(RED)] * 17), 400, "INVALID_PARAMETER", {"items": "limit 16"})
    expect(predict_body("synth-det", [png(RED)], extra={"typo": 1}), 400, "INVALID_PARAMETER")
    expect(predict_body("synth-det", [{"kind": "inline_base64", "content_type": "image/png", "data_base64": "%%%"}]), 400, "INVALID_PARAMETER", {"items[0].inputs.image.data_base64": "invalid base64"})
    body = predict_body("synth-det", [png(RED)])
    body["items"][0]["inputs"]["other"] = inline(png(RED))
    expect(body, 400, "INVALID_PARAMETER", {"items[0].inputs": {"expected": ["image"], "missing": [], "unexpected": ["other"]}})
    body = predict_body("synth-det", [png(RED)])
    del body["items"][0]["inputs"]["image"]
    expect(body, 400, "INVALID_PARAMETER", {"items[0].inputs": {"expected": ["image"], "missing": ["image"], "unexpected": []}})
    expect(predict_body("synth-det", [png(RED)], options={"min_score": 1.5}), 400, "INVALID_PARAMETER")
    expect(predict_body("synth-det", [png(RED)], options={"max_results": 0}), 400, "INVALID_PARAMETER")
    expect(predict_body("synth-det", [png(RED)], options={"surprise": True}), 400, "INVALID_PARAMETER")
    expect(predict_body("synth-det", [png(RED)], extra={"mode": "streaming"}), 400, "INVALID_PARAMETER")
    expect(predict_body("synth-det", [png(RED)], extra={"mapping_version": ""}), 400, "INVALID_PARAMETER")


def test_model_version_is_optional_and_omission_uses_loaded_version(started):
    """Omission is backward-compatible: run the loaded revision and echo it in response."""
    response = predict(started, predict_body("synth-det", [png(RED)], model_version=None))
    assert response.status == 200 and response.json["model_version"] == "1.0.0"


def test_model_version_pin_rejects_revision_change(started):
    response = predict(started, predict_body("synth-det", [png(RED)], model_version="2.0.0"))
    assert response.status == 409
    assert response.json["error"]["code"] == "MODEL_REVISION_CHANGED"


def test_label_map_null_drops_a_class(started):
    response = predict(started, predict_body("synth-det", [png(RED)], label_map={"red": None, "green": "行人", "blue": "自行车"}))
    (item,) = response.json["items"]
    assert item["status"] == "no_result" and "UNMAPPED_LABEL:red" in item["warnings"]


# -- isolation -------------------------------------------------------------------------


def test_service_never_imports_platform_or_network_modules(started):
    predict(started, predict_body("synth-det", [png(RED)]))
    forbidden = [name for name in sys.modules if name.split(".")[0] in {"django", "psycopg", "psycopg2", "redis", "rq", "requests", "urllib3", "httpx", "aiohttp", "boto3", "tensorflow", "torch"}]
    assert forbidden == []
