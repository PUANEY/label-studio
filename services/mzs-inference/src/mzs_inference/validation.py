"""Request validation for ``POST /v1/predict`` (architecture §6.3 contract).

Request shape (snake_case, unknown keys are rejected)::

    {request_id, model_key, model_version?, mode: batch|interactive,
     label_schema: {config_digest, output_controls: [{from_name, to_name, type, labels}]},
     items: [{task_id, inputs: {<to_name>: {kind: inline_base64, content_type, data_base64}}, context?}],
     mapping_version, label_map?: {model_class_or_index: ls_label}, options?: {min_score?, max_results?}}

Validation is request-level (fail fast, nothing is inferred) for everything
that describes the *request*: envelope fields, task-ID alignment, label schema
vs. model capabilities, label map vs. schema labels and media source kinds.
Problems bound to one item's media *content* (size, type, decoding) and to
inference itself are reported per item so the rest of a batch still runs.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, field

from .config import Config
from .errors import (
    INCOMPATIBLE_CONFIG,
    INVALID_PARAMETER,
    MODEL_NOT_FOUND,
    MODEL_REVISION_CHANGED,
    UNSUPPORTED_INPUT,
    ServiceError,
)
from .models import LoadedModel, ModelRegistry

PROTOCOL_VERSION = "1"
REQUEST_KEYS = {"request_id", "model_key", "model_version", "mode", "label_schema", "items", "mapping_version", "label_map", "options"}
ITEM_KEYS = {"task_id", "inputs", "context"}
INPUT_KEYS = {"kind", "content_type", "data_base64"}
CONTROL_KEYS = {"from_name", "to_name", "type", "labels"}
SCHEMA_KEYS = {"config_digest", "output_controls"}
OPTIONS_KEYS = {"min_score", "max_results"}
INLINE_KIND = "inline_base64"
CONTROL_TAGS = {"rectanglelabels": "RectangleLabels", "rectanglelabels": "RectangleLabels", "polygonlabels": "PolygonLabels", "choices": "Choices"}
MAX_TEXT = 128
MAX_LABELS = 1000


@dataclass(frozen=True)
class Control:
    from_name: str
    to_name: str
    type: str  # canonical Label Studio control tag name
    labels: tuple[str, ...]

    @property
    def label_set(self) -> frozenset[str]:
        return frozenset(self.labels)


@dataclass(frozen=True)
class ItemInput:
    to_name: str
    content_type: str
    data: bytes


@dataclass(frozen=True)
class ValidatedItem:
    task_id: int | str
    inputs: dict[str, ItemInput]
    context: dict | None


@dataclass(frozen=True)
class ValidatedRequest:
    request_id: str
    model: LoadedModel
    mode: str
    control: Control
    config_digest: str
    label_map: dict[str, str]  # model class name -> Label Studio label (identity when absent)
    mapping_version: str
    min_score: float
    max_results: int
    items: list[ValidatedItem] = field(default_factory=list)


def _bad(message: str, **fields) -> ServiceError:
    return ServiceError(400, INVALID_PARAMETER, message, fields=fields)


def _text(value, where: str, *, max_length: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise _bad(f"{where} must be a non-empty string of at most {max_length} characters", **{where: "invalid"})
    return value


def _object(value, where: str, allowed: set[str]) -> dict:
    if not isinstance(value, dict):
        raise _bad(f"{where} must be an object", **{where: "must be an object"})
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise _bad(f"{where} has unknown keys: {', '.join(unknown)}", **{where: f"unknown keys {unknown}"})
    if any(not isinstance(key, str) for key in value):
        raise _bad(f"{where} has non-string keys", **{where: "non-string keys"})
    return value


def canonical_control_type(raw: str) -> str:
    key = raw.strip().lower()
    if key in CONTROL_TAGS:
        return CONTROL_TAGS[key]
    return raw.strip()


def _validate_control(raw, where: str) -> Control:
    body = _object(raw, where, CONTROL_KEYS)
    from_name = _text(body.get("from_name"), f"{where}.from_name")
    to_name = _text(body.get("to_name"), f"{where}.to_name")
    control_type = canonical_control_type(_text(body.get("type"), f"{where}.type"))
    labels = body.get("labels")
    if not isinstance(labels, list) or not labels or len(labels) > MAX_LABELS:
        raise _bad(f"{where}.labels must be a non-empty array with at most {MAX_LABELS} labels", **{f"{where}.labels": "invalid"})
    if any(not isinstance(label, str) or not label for label in labels):
        raise _bad(f"{where}.labels must contain non-empty strings", **{f"{where}.labels": "invalid"})
    if len(set(labels)) != len(labels):
        raise _bad(f"{where}.labels contains duplicates", **{f"{where}.labels": "duplicate labels"})
    return Control(from_name=from_name, to_name=to_name, type=control_type, labels=tuple(labels))


def _select_control(schema, model: LoadedModel) -> Control:
    body = _object(schema, "label_schema", SCHEMA_KEYS)
    _text(body.get("config_digest"), "label_schema.config_digest")
    controls_raw = body.get("output_controls")
    if not isinstance(controls_raw, list) or not controls_raw or len(controls_raw) > 64:
        raise _bad("label_schema.output_controls must be a non-empty array with at most 64 controls", **{"label_schema.output_controls": "invalid"})
    controls = [_validate_control(entry, f"label_schema.output_controls[{index}]") for index, entry in enumerate(controls_raw)]
    supported = model.spec.output_control
    matching = [control for control in controls if control.type == supported]
    provided = sorted({control.type for control in controls})
    if len(matching) != 1:
        raise ServiceError(
            422,
            INCOMPATIBLE_CONFIG,
            f"model {model.spec.model_key} produces exactly one {supported} control; the label schema provides {len(matching)} "
            f"(control types present: {', '.join(provided) or 'none'})",
            fields={"label_schema.output_controls": {"supported": [supported], "provided": provided, "matches": len(matching)}},
        )
    return matching[0]


def _validate_label_map(raw, model: LoadedModel, control: Control) -> dict[str, str | None]:
    # Start with the documented identity fallback, then overlay explicit mappings.
    # Validate the merged map: an omitted class must not leak a non-schema label.
    body = _object(raw, "label_map", set(raw) if isinstance(raw, dict) else set()) if raw is not None else {}
    classes = model.spec.classes
    index_of = {str(index): name for index, name in enumerate(classes)}
    resolved: dict[str, str | None] = {name: name for name in classes}
    for key, value in body.items():
        class_name = key if key in classes else index_of.get(key)
        if class_name is None:
            raise ServiceError(
                422,
                INCOMPATIBLE_CONFIG,
                f"label_map key {key!r} is neither a class of model {model.spec.model_key} nor a class index",
                fields={"label_map": {"unknown_keys": [key], "model_classes": list(classes)}},
            )
        # null is an explicit opt-out and is reported as UNMAPPED_LABEL per item.
        resolved[class_name] = None if value is None else _text(value, "label_map.value", max_length=MAX_TEXT * 4)
    unknown = sorted({value for value in resolved.values() if value is not None and value not in control.label_set})
    if unknown:
        raise ServiceError(
            422,
            INCOMPATIBLE_CONFIG,
            f"label_map targets labels that are not in {control.type} '{control.from_name}': {', '.join(unknown)}",
            fields={"label_map": {"unknown_labels": unknown, "schema_labels": list(control.labels)}},
        )
    return resolved


def _validate_input(raw, where: str) -> tuple[str, str, bytes]:
    if not isinstance(raw, dict):
        raise _bad(f"{where} must be an object", **{where: "invalid"})
    kind = raw.get("kind")
    if kind != INLINE_KIND:
        raise ServiceError(
            422,
            UNSUPPORTED_INPUT,
            f"{where}.kind {kind!r} is not supported by this build; only '{INLINE_KIND}' media is accepted "
            "(remote url / storage references are not implemented — see README 'Unsupported flows')",
            fields={f"{where}.kind": {"provided": kind, "supported": [INLINE_KIND]}},
        )
    body = _object(raw, where, INPUT_KEYS)
    content_type = _text(body.get("content_type"), f"{where}.content_type", max_length=64)
    data_b64 = body.get("data_base64")
    if not isinstance(data_b64, str) or not data_b64:
        raise _bad(f"{where}.data_base64 must be a non-empty base64 string", **{f"{where}.data_base64": "invalid"})
    try:
        data = base64.b64decode(data_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise _bad(f"{where}.data_base64 is not valid base64: {exc}", **{f"{where}.data_base64": "invalid base64"}) from exc
    return content_type, data


def _validate_items(raw, control: Control, cfg: Config) -> list[ValidatedItem]:
    if not isinstance(raw, list) or not raw:
        raise _bad("items must be a non-empty array", **{"items": "empty"})
    if len(raw) > cfg.max_batch_items:
        raise _bad(f"items contains {len(raw)} entries; the batch limit is {cfg.max_batch_items}", **{"items": f"limit {cfg.max_batch_items}"})
    items: list[ValidatedItem] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        where = f"items[{index}]"
        body = _object(entry, where, ITEM_KEYS)
        task_id = body.get("task_id")
        if isinstance(task_id, bool) or not isinstance(task_id, (int, str)) or (isinstance(task_id, int) and task_id < 0):
            raise _bad(f"{where}.task_id must be a non-negative integer or a non-empty string", **{f"{where}.task_id": "invalid"})
        if isinstance(task_id, str):
            task_id = _text(task_id, f"{where}.task_id")
        key = f"{type(task_id).__name__}:{task_id}"
        if key in seen:
            raise _bad(f"{where}.task_id {task_id!r} is duplicated in this batch", **{f"{where}.task_id": "duplicate"})
        seen.add(key)
        proposed = body.get("inputs")
        inputs_raw = _object(proposed, f"{where}.inputs", set(proposed) if isinstance(proposed, dict) else set())
        missing = control.to_name not in inputs_raw
        extra = sorted(set(inputs_raw) - {control.to_name})
        if missing or extra:
            detail = {"expected": [control.to_name], "missing": [control.to_name] if missing else [], "unexpected": extra}
            raise _bad(f"{where}.inputs must contain exactly the bound object '{control.to_name}'", **{f"{where}.inputs": detail})
        inputs = {}
        for to_name, input_raw in inputs_raw.items():
            content_type, data = _validate_input(input_raw, f"{where}.inputs.{to_name}")
            inputs[to_name] = ItemInput(to_name=to_name, content_type=content_type, data=data)
        context = body.get("context")
        if context is not None and not isinstance(context, dict):
            raise _bad(f"{where}.context must be an object when present", **{f"{where}.context": "invalid"})
        items.append(ValidatedItem(task_id=task_id, inputs=inputs, context=context))
    return items


def validate_request(body: dict, *, registry: ModelRegistry, cfg: Config) -> ValidatedRequest:
    body = _object(body, "request", REQUEST_KEYS)
    request_id = _text(body.get("request_id"), "request_id")
    model_key = _text(body.get("model_key"), "model_key")
    model = registry.get(model_key)
    if model is None:
        raise ServiceError(
            404, MODEL_NOT_FOUND, f"model_key {model_key!r} is not served by this instance", fields={"model_key": {"loaded": registry.keys()}}
        )
    model_version = body.get("model_version")
    if model_version is not None:
        model_version = _text(model_version, "model_version")
        if model_version != model.spec.model_version:
            raise ServiceError(
                409,
                MODEL_REVISION_CHANGED,
                f"model {model_key} is loaded at version {model.spec.model_version}, the request pins {model_version}",
                fields={"model_version": {"requested": model_version, "loaded": model.spec.model_version}},
            )
    mode = body.get("mode")
    if mode not in ("batch", "interactive"):
        raise _bad("mode must be 'batch' or 'interactive'", **{"mode": "invalid"})
    if mode not in model.spec.capabilities.get("modes", []):
        raise ServiceError(422, INCOMPATIBLE_CONFIG, f"model {model_key} does not support mode '{mode}'", fields={"mode": {"supported": model.spec.capabilities.get("modes", [])}})
    control = _select_control(body.get("label_schema"), model)
    mapping_version = _text(body.get("mapping_version"), "mapping_version")
    label_map = _validate_label_map(body.get("label_map"), model, control)
    items = _validate_items(body.get("items"), control, cfg)
    if mode == "interactive" and len(items) != 1:
        raise _bad("mode 'interactive' accepts exactly one item", **{"items": f"got {len(items)}"})
    options_raw = body.get("options") or {}
    options = _object(options_raw, "options", OPTIONS_KEYS)
    min_score = cfg.default_min_score
    if "min_score" in options:
        min_score = options["min_score"]
        if isinstance(min_score, bool) or not isinstance(min_score, (int, float)) or not 0.0 <= min_score <= 1.0:
            raise _bad("options.min_score must be a number in [0, 1]", **{"options.min_score": "invalid"})
    max_results = cfg.max_results_per_item
    if "max_results" in options:
        max_results = options["max_results"]
        if isinstance(max_results, bool) or not isinstance(max_results, int) or not 1 <= max_results <= cfg.max_results_per_item:
            raise _bad(f"options.max_results must be an integer in [1, {cfg.max_results_per_item}]", **{"options.max_results": "invalid"})
    return ValidatedRequest(
        request_id=request_id,
        model=model,
        mode=mode,
        control=control,
        config_digest=body["label_schema"]["config_digest"],
        label_map=label_map,
        mapping_version=mapping_version,
        min_score=float(min_score),
        max_results=max_results,
        items=items,
    )
