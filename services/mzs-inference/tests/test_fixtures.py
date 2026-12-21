"""Fixture integrity and reproducibility (the three separate ONNX graphs)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import onnxruntime as ort
import pytest

import build_fixtures

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
MANIFEST = json.loads((MODELS_DIR / "manifest.json").read_text(encoding="utf-8"))


def test_manifest_lists_three_distinct_graphs():
    keys = [entry["model_key"] for entry in MANIFEST["models"]]
    assert keys == ["synth-det", "synth-cls", "synth-seg"]
    controls = {entry["output_control"] for entry in MANIFEST["models"]}
    assert controls == {"RectangleLabels", "Choices", "PolygonLabels"}
    files = [entry["file"] for entry in MANIFEST["models"]]
    assert len(set(files)) == 3, "each task type must be a separate ONNX graph"


def test_committed_files_match_manifest_hashes():
    import hashlib

    for entry in MANIFEST["models"]:
        data = (MODELS_DIR / entry["file"]).read_bytes()
        assert len(data) == entry["bytes"]
        assert hashlib.sha256(data).hexdigest() == entry["sha256"]


def test_generation_is_reproducible():
    built = build_fixtures.build_all()
    for entry in MANIFEST["models"]:
        data, fresh = built[entry["model_key"]]
        assert data == (MODELS_DIR / entry["file"]).read_bytes(), f"{entry['file']} is not byte-reproducible"
        assert fresh["sha256"] == entry["sha256"]


@pytest.mark.parametrize("entry", MANIFEST["models"], ids=lambda e: e["model_key"])
def test_graph_runs_on_onnxruntime_cpu(entry):
    session = ort.InferenceSession(str(MODELS_DIR / entry["file"]), providers=["CPUExecutionProvider"])
    image = np.zeros((1, 3, 64, 64), dtype=np.float32)
    image[:, 0] = 1.0  # pure red
    outputs = dict(zip(entry["outputs"], session.run(entry["outputs"], {"image": image})))
    assert set(outputs) == set(entry["outputs"])
    for value in outputs.values():
        assert np.all(np.isfinite(value.astype(np.float64)))
