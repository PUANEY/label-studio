"""Convert raw ONNX outputs into Label Studio result structures.

Geometry is emitted in Label Studio's percent convention (relative to
``original_width`` / ``original_height`` of the decoded image), rounded to two
decimals so repeated runs on different hosts produce identical JSON. Every
model row is a candidate result; rows below ``min_score`` are dropped with a
``BELOW_THRESHOLD`` warning, rows whose class maps to ``null`` are dropped with
``UNMAPPED_LABEL``, and geometrically empty shapes are never emitted.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field

import numpy as np

from .errors import (
    ITEM_INFERENCE_FAILED,
    ITEM_UNKNOWN_LABEL,
    WARN_BELOW_THRESHOLD,
    WARN_CLIPPED_GEOMETRY,
    WARN_DEGENERATE_GEOMETRY,
    WARN_RESULTS_TRUNCATED,
    WARN_UNMAPPED_LABEL,
    ItemError,
)
from .media import DecodedImage
from .models import LoadedModel
from .validation import Control

MIN_SIDE = 0.001  # normalised; smaller boxes are considered empty
CLIP_TOLERANCE = 0.001  # normalised; smaller excursions outside the image are rounding, not clipping
MIN_POLYGON_AREA = 0.0005  # normalised; ~0.05% of the image


@dataclass
class ItemOutcome:
    results: list[dict] = field(default_factory=list)
    score: float | None = None
    warnings: list[str] = field(default_factory=list)


def _result_id(model_key: str, task_id, from_name: str, index: int) -> str:
    digest = hashlib.sha1(f"{model_key}|{task_id}|{from_name}|{index}".encode("utf-8")).hexdigest()
    return digest[:10]


def _percent(value: float) -> float:
    return round(float(value) * 100.0, 2)


def _round_score(value: float) -> float:
    return round(float(value), 4)


def _vector(outputs: dict, name: str, model: LoadedModel) -> np.ndarray:
    if name not in outputs:
        raise ItemError(ITEM_INFERENCE_FAILED, f"model did not produce output {name!r}")
    array = np.asarray(outputs[name])
    if not np.all(np.isfinite(array.astype(np.float64))):
        raise ItemError(ITEM_INFERENCE_FAILED, f"model output {name!r} contains non-finite values")
    return array


def _map_class(model: LoadedModel, class_index: int, label_map: dict, warnings: list[str]) -> str | None:
    classes = model.spec.classes
    if not 0 <= class_index < len(classes):
        raise ItemError(ITEM_UNKNOWN_LABEL, f"model emitted class index {class_index} outside its declared {len(classes)} classes")
    class_name = classes[class_index]
    label = label_map.get(class_name)
    if label is None:
        warnings.append(f"{WARN_UNMAPPED_LABEL}:{class_name}")
    return label


def _base(model: LoadedModel, task_id, control: Control, index: int) -> dict:
    return {
        "id": _result_id(model.spec.model_key, task_id, control.from_name, index),
        "from_name": control.from_name,
        "to_name": control.to_name,
        "type": control.type.lower(),
    }


def _geometry_envelope(image: DecodedImage) -> dict:
    return {"original_width": image.width, "original_height": image.height, "image_rotation": 0}


def _detections(model, outputs, image, task_id, control, label_map, *, min_score, outcome) -> list[tuple[float, dict]]:
    boxes = _vector(outputs, "boxes", model).reshape(-1, 4)
    scores = _vector(outputs, "scores", model).reshape(-1)
    labels = np.asarray(outputs.get("labels")).reshape(-1)
    if not (len(boxes) == len(scores) == len(labels)):
        raise ItemError(ITEM_INFERENCE_FAILED, "model outputs are misaligned")
    candidates: list[tuple[float, dict]] = []
    for index in range(len(boxes)):
        score = float(scores[index])
        if score < min_score:
            outcome.warnings.append(WARN_BELOW_THRESHOLD)
            continue
        label = _map_class(model, int(labels[index]), label_map, outcome.warnings)
        if label is None:
            continue
        x, y, w, h = (float(v) for v in boxes[index])
        nx, ny = min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)
        nw, nh = min(max(w, 0.0), 1.0 - nx), min(max(h, 0.0), 1.0 - ny)
        if max(abs(nx - x), abs(ny - y), abs(nw - w), abs(nh - h)) > CLIP_TOLERANCE:
            outcome.warnings.append(WARN_CLIPPED_GEOMETRY)
        if nw < MIN_SIDE or nh < MIN_SIDE:
            outcome.warnings.append(WARN_DEGENERATE_GEOMETRY)
            continue
        result = _base(model, task_id, control, index)
        result.update(_geometry_envelope(image))
        result["value"] = {
            "x": _percent(nx),
            "y": _percent(ny),
            "width": max(_percent(nw), 0.01),
            "height": max(_percent(nh), 0.01),
            "rotation": 0,
            control.type.lower(): [label],
        }
        result["score"] = _round_score(score)
        candidates.append((score, result))
    return candidates


def _polygon_area(points: np.ndarray) -> float:
    x, y = points[:, 0], points[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _polygons(model, outputs, image, task_id, control, label_map, *, min_score, outcome) -> list[tuple[float, dict]]:
    polys = np.asarray(outputs.get("polys"), dtype=np.float64)
    scores = _vector(outputs, "scores", model).reshape(-1)
    labels = np.asarray(outputs.get("labels")).reshape(-1)
    if polys.ndim != 3 or len(polys) != len(scores) or len(polys) != len(labels) or not np.all(np.isfinite(polys)):
        raise ItemError(ITEM_INFERENCE_FAILED, "model outputs are misaligned or not finite")
    candidates: list[tuple[float, dict]] = []
    for index in range(len(polys)):
        score = float(scores[index])
        if score < min_score:
            outcome.warnings.append(WARN_BELOW_THRESHOLD)
            continue
        label = _map_class(model, int(labels[index]), label_map, outcome.warnings)
        if label is None:
            continue
        points = polys[index]
        clipped = np.clip(points, 0.0, 1.0)
        if float(np.max(np.abs(clipped - points))) > CLIP_TOLERANCE:
            outcome.warnings.append(WARN_CLIPPED_GEOMETRY)
        unique = {(round(float(px), 4), round(float(py), 4)) for px, py in clipped}
        if len(unique) < 3 or _polygon_area(clipped) < MIN_POLYGON_AREA:
            outcome.warnings.append(WARN_DEGENERATE_GEOMETRY)
            continue
        result = _base(model, task_id, control, index)
        result.update(_geometry_envelope(image))
        result["value"] = {"points": [{"x": _percent(px), "y": _percent(py)} for px, py in clipped], control.type.lower(): [label]}
        result["score"] = _round_score(score)
        candidates.append((score, result))
    return candidates


def _classification(model, outputs, image, task_id, control, label_map, *, min_score, outcome) -> list[tuple[float, dict]]:
    scores = _vector(outputs, "scores", model).reshape(-1)
    labels = np.asarray(outputs.get("labels")).reshape(-1)
    if len(scores) != len(labels) or not len(scores):
        raise ItemError(ITEM_INFERENCE_FAILED, "model outputs are misaligned")
    best = int(np.argmax(scores))
    score = float(scores[best])
    if score < min_score:
        outcome.warnings.append(WARN_BELOW_THRESHOLD)
        return []
    label = _map_class(model, int(labels[best]), label_map, outcome.warnings)
    if label is None:
        return []
    result = _base(model, task_id, control, 0)
    result["value"] = {control.type.lower(): [label]}
    result["score"] = _round_score(score)
    return [(score, result)]


def postprocess(
    model: LoadedModel,
    outputs: dict,
    image: DecodedImage,
    task_id,
    control: Control,
    label_map: dict,
    *,
    min_score: float,
    max_results: int,
) -> ItemOutcome:
    outcome = ItemOutcome()
    if model.spec.task == "detection":
        candidates = _detections(model, outputs, image, task_id, control, label_map, min_score=min_score, outcome=outcome)
    elif model.spec.task == "segmentation":
        candidates = _polygons(model, outputs, image, task_id, control, label_map, min_score=min_score, outcome=outcome)
    elif model.spec.task == "classification":
        candidates = _classification(model, outputs, image, task_id, control, label_map, min_score=min_score, outcome=outcome)
    else:
        raise ItemError(ITEM_INFERENCE_FAILED, f"unsupported model task {model.spec.task!r}")
    candidates.sort(key=lambda item: (-item[0], item[1]["id"]))
    if len(candidates) > max_results:
        candidates = candidates[:max_results]
        outcome.warnings.append(WARN_RESULTS_TRUNCATED)
    outcome.results = [result for _score, result in candidates]
    if outcome.results:
        scores = [result["score"] for result in outcome.results]
        # Region-producing models: task score = min region score (architecture §6.2); classifier: top probability.
        outcome.score = _round_score(min(scores) if model.spec.task != "classification" else scores[0])
    return outcome
