from __future__ import annotations

import json
from pathlib import Path

import pytest

from helpers import BLUE, png, predict_body, call
from mzs_inference.http import create_app
from mzs_inference.models import CUDA, CPU, ModelLoadError, ModelRegistry


def test_polygon_points_match_real_label_studio_editor_shape(config):
    app = create_app(config)
    app.ensure_started()
    try:
        response = call(app, "POST", "/v1/predict", body=json.dumps(predict_body("synth-seg", [png(BLUE)])).encode())
        assert response.status == 200
        points = response.json["items"][0]["result"][0]["value"]["points"]
        assert points and all(isinstance(point, list) and len(point) == 2 for point in points)
        assert all(isinstance(coordinate, (int, float)) for point in points for coordinate in point)
    finally:
        app._stop()


def test_label_map_partial_mapping_rejects_invalid_implicit_identity_fallback(config):
    app = create_app(config)
    app.ensure_started()
    try:
        body = predict_body("synth-det", [png((220, 30, 30))], label_map={"red": "汽车"})
        response = call(app, "POST", "/v1/predict", body=json.dumps(body).encode())
        assert response.status == 422
        assert response.json["error"]["fields"]["label_map"]["unknown_labels"] == ["blue", "green"]
    finally:
        app._stop()


def test_default_identity_mapping_must_target_control_labels(config):
    app = create_app(config)
    app.ensure_started()
    try:
        body = predict_body("synth-det", [png((220, 30, 30))])
        body.pop("label_map")
        response = call(app, "POST", "/v1/predict", body=json.dumps(body).encode())
        assert response.status == 422
        assert response.json["error"]["fields"]["label_map"]["unknown_labels"] == ["blue", "green", "red"]
    finally:
        app._stop()


def test_valid_partial_mapping_uses_legal_same_name_fallback(config):
    app = create_app(config)
    app.ensure_started()
    try:
        body = predict_body(
            "synth-det",
            [png((220, 30, 30))],
            label_map={"red": "红车"},
            schema={
                "config_digest": "explicit-partial-map",
                "output_controls": [{
                    "from_name": "bboxes",
                    "to_name": "image",
                    "type": "RectangleLabels",
                    "labels": ["red", "green", "blue", "红车"],
                }],
            },
        )
        response = call(app, "POST", "/v1/predict", body=json.dumps(body).encode())
        assert response.status == 200
        assert response.json["items"][0]["result"][0]["value"]["rectanglelabels"] == ["红车"]
    finally:
        app._stop()


def test_model_version_omission_runs_and_echoes_loaded_revision(config):
    app = create_app(config)
    app.ensure_started()
    try:
        body = predict_body("synth-det", [png((220, 30, 30))])
        body.pop("model_version")
        response = call(app, "POST", "/v1/predict", body=json.dumps(body).encode())
        assert response.status == 200
        assert response.json["model_version"] == "1.0.0"
    finally:
        app._stop()


def _cpu_session_factory(original):
    def create(path, **kwargs):
        return original(path, providers=[CPU])
    return create


def test_runtime_reports_actual_provider_after_auto_fallback(config, monkeypatch):
    import mzs_inference.models as models_module

    real_session = models_module.ort.InferenceSession
    monkeypatch.setattr(models_module.ort, "get_available_providers", lambda: [CUDA, CPU])
    monkeypatch.setattr(models_module.ort, "InferenceSession", _cpu_session_factory(real_session))
    registry = ModelRegistry(Path(config.models_dir), device="auto")
    registry.load()
    assert registry.runtime_info()["providers"] == [CPU]
    assert registry.runtime_info()["device"] == "cpu"


def test_explicit_provider_mismatch_fails_closed(config, monkeypatch):
    import mzs_inference.models as models_module

    real_session = models_module.ort.InferenceSession
    monkeypatch.setattr(models_module.ort, "get_available_providers", lambda: [CUDA, CPU])
    monkeypatch.setattr(models_module.ort, "InferenceSession", _cpu_session_factory(real_session))
    registry = ModelRegistry(Path(config.models_dir), device="cuda")
    with pytest.raises(ModelLoadError, match="requested CUDAExecutionProvider but session activated CPUExecutionProvider"):
        registry.load()


def test_valid_merged_mapping_keeps_all_model_classes_in_control(config):
    app = create_app(config)
    app.ensure_started()
    try:
        body = predict_body("synth-det", [png((220, 30, 30))], label_map={"red": "汽车", "green": "行人", "blue": "自行车"})
        response = call(app, "POST", "/v1/predict", body=json.dumps(body).encode())
        assert response.status == 200
        assert response.json["items"][0]["result"][0]["value"]["rectanglelabels"] == ["汽车"]
    finally:
        app._stop()


def test_model_revision_change_is_rejected(config):
    app = create_app(config)
    app.ensure_started()
    try:
        body = predict_body("synth-det", [png((220, 30, 30))], model_version="2.0.0")
        response = call(app, "POST", "/v1/predict", body=json.dumps(body).encode())
        assert response.status == 409
        assert response.json["error"]["code"] == "MODEL_REVISION_CHANGED"
    finally:
        app._stop()
