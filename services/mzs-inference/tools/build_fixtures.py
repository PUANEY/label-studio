"""Reproducibly build the fixed synthetic ONNX model fixtures for mzs-inference.

Three *separate* graphs are generated (one per task type), each a deterministic
function of the input image — no trained weights, no randomness:

* ``synth-det``  -> detection     (``RectangleLabels``): one box per colour channel,
  derived from the spatial extent of the pixels where that channel dominates.
* ``synth-cls``  -> classification (``Choices``): softmax over ``dark / bright /
  colourful`` computed from mean brightness and mean saturation.
* ``synth-seg``  -> segmentation  (``PolygonLabels``): one 16-vertex ellipse per
  colour channel fitted to the same dominance statistics.

All models take ``image`` float32 ``[1, 3, 64, 64]`` RGB in ``[0, 1]`` and emit
normalised (``[0, 1]``) coordinates that the service converts to Label Studio
percent geometry. Generation is byte-for-byte reproducible with the locked ``onnx``
version; the SHA-256 of every file is recorded in ``models/manifest.json`` and
verified by the service at start-up and by the test-suite.

Run: ``uv run --group dev python tools/build_fixtures.py [--check]``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

OPSET = 17
IR_VERSION = 8
SIZE = 64
MASK_MARGIN = 0.15  # a channel "dominates" where it exceeds max(other channels) by this margin
SCORE_GAIN = 4.0  # mask coverage >= 25% of the image => score 1.0
LOGIT_GAIN = 6.0
UNIFORM_HALF_WIDTH = 1.7320508  # sqrt(3): half-width of a uniform region equals sqrt(3)*sigma
POLY_VERTICES = 16
CLASSES_RGB = ["red", "green", "blue"]
CLASSES_CLS = ["dark", "bright", "colorful"]
PRODUCER = "mzs-inference-fixtures"

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
MANIFEST = MODELS_DIR / "manifest.json"


class GraphBuilder:
    def __init__(self, name: str):
        self.name = name
        self.nodes: list[onnx.NodeProto] = []
        self.initializers: list[TensorProto] = []
        self._counter = 0

    def const(self, name: str, array: np.ndarray) -> str:
        tensor = numpy_helper.from_array(np.asarray(array, order='C'), name)
        for existing in self.initializers:
            if existing.name == name:
                if existing.raw_data != tensor.raw_data:
                    raise ValueError(f"conflicting definition of constant {name!r}")
                return name
        self.initializers.append(tensor)
        return name

    def node(self, op: str, inputs: list[str], output: str | None = None, **attrs) -> str:
        if output is None:
            self._counter += 1
            output = f"{self.name}_{op.lower()}_{self._counter}"
        self.nodes.append(helper.make_node(op, inputs, [output], name=output, **attrs))
        return output


def _scalar(builder: GraphBuilder, name: str, value: float, dtype=np.float32) -> str:
    return builder.const(name, np.array(value, dtype=dtype))


def _channel_masks(b: GraphBuilder, image: str) -> list[str]:
    """Return the three dominance masks (float 0/1, shape [1,1,S,S]) for R, G, B."""
    b.nodes.append(helper.make_node("Split", [image], ["chan_r", "chan_g", "chan_b"], name="split_channels", axis=1))
    margin = _scalar(b, "mask_margin", MASK_MARGIN)
    masks = []
    for name, own, others in (("r", "chan_r", ("chan_g", "chan_b")), ("g", "chan_g", ("chan_r", "chan_b")), ("b", "chan_b", ("chan_r", "chan_g"))):
        other_max = b.node("Max", list(others))
        threshold = b.node("Add", [other_max, margin])
        is_dom = b.node("Greater", [own, threshold])
        masks.append(b.node("Cast", [is_dom], to=TensorProto.FLOAT))
    return masks


def _dominance_stats(b: GraphBuilder, masks: list[str]) -> dict[str, str]:
    """Per-channel coverage, centroid and spread of each mask -> vectors of shape [3]."""
    half = (SIZE - 1) / 2.0
    xs = (np.arange(SIZE, dtype=np.float32) - half) / (SIZE - 1) + 0.5  # 0..1
    grid_x = np.tile(xs.reshape(1, 1, 1, SIZE), (1, 1, SIZE, 1))
    grid_y = np.tile(xs.reshape(1, 1, SIZE, 1), (1, 1, 1, SIZE))
    xg = b.const("grid_x", grid_x)
    yg = b.const("grid_y", grid_y)
    eps = _scalar(b, "eps", 1e-6)
    variance_floor = _scalar(b, "variance_floor", 1e-6)
    gain = _scalar(b, "score_gain", SCORE_GAIN)
    zero = _scalar(b, "zero", 0.0)
    one = _scalar(b, "one", 1.0)
    reduce_axes = [2, 3]

    def reduce(name: str):
        return b.node('Squeeze', [b.node('ReduceMean', [name], keepdims=0, axes=reduce_axes), b.const('axis0', np.array([0], dtype=np.int64))])

    per_channel = {"area": [], "cx": [], "cy": [], "sx": [], "sy": []}
    for mask in masks:
        mx = b.node("Mul", [mask, xg])
        my = b.node("Mul", [mask, yg])
        mxx = b.node("Mul", [mx, xg])
        myy = b.node("Mul", [my, yg])
        area = reduce(mask)
        area_eps = b.node("Add", [area, eps])
        cx = b.node("Div", [reduce(mx), area_eps])
        cy = b.node("Div", [reduce(my), area_eps])
        var_x = b.node("Sub", [b.node("Div", [reduce(mxx), area_eps]), b.node("Mul", [cx, cx])])
        var_y = b.node("Sub", [b.node("Div", [reduce(myy), area_eps]), b.node("Mul", [cy, cy])])
        var_x = b.node("Clip", [var_x, zero, one])
        var_y = b.node("Clip", [var_y, zero, one])
        per_channel["area"].append(area)
        per_channel["cx"].append(cx)
        per_channel["cy"].append(cy)
        per_channel["sx"].append(b.node("Sqrt", [b.node("Add", [var_x, variance_floor])]))
        per_channel["sy"].append(b.node("Sqrt", [b.node("Add", [var_y, variance_floor])]))

    stats = {key: b.node("Concat", values, axis=0) for key, values in per_channel.items()}
    # score = clip(area * gain, 0, 1)
    stats["score"] = b.node("Clip", [b.node("Mul", [stats["area"], gain]), zero, one], output="scores")
    return stats


def _labels_output(b: GraphBuilder, n: int) -> str:
    b.initializers.append(numpy_helper.from_array(np.arange(n, dtype=np.int64), "labels"))
    return "labels"


def _finalise(b: GraphBuilder, inputs: list[onnx.ValueInfoProto], outputs: list[onnx.ValueInfoProto], doc: str) -> onnx.ModelProto:
    graph = helper.make_graph(b.nodes, b.name, inputs, outputs, initializer=b.initializers, doc_string=doc)
    model = helper.make_model(
        graph,
        opset_imports=[helper.make_opsetid("", OPSET)],
        producer_name=PRODUCER,
        producer_version="1",
        doc_string=doc,
    )
    model.ir_version = IR_VERSION
    onnx.checker.check_model(model, full_check=True)
    return model


def _image_input() -> onnx.ValueInfoProto:
    return helper.make_tensor_value_info("image", TensorProto.FLOAT, [1, 3, SIZE, SIZE])


def build_detector() -> onnx.ModelProto:
    b = GraphBuilder("synth_det")
    masks = _channel_masks(b, "image")
    s = _dominance_stats(b, masks)
    k = _scalar(b, "uniform_half_width", UNIFORM_HALF_WIDTH)
    zero = _scalar(b, "zero", 0.0)
    one = _scalar(b, "one", 1.0)
    half_x = b.node("Mul", [s["sx"], k])
    half_y = b.node("Mul", [s["sy"], k])
    x0 = b.node("Sub", [s["cx"], half_x])
    y0 = b.node("Sub", [s["cy"], half_y])
    w = b.node("Mul", [half_x, _scalar(b, "two", 2.0)])
    h = b.node("Mul", [half_y, _scalar(b, "two", 2.0)])
    coords = [b.node("Unsqueeze", [v, b.const("axis1", np.array([1], dtype=np.int64))]) for v in (x0, y0, w, h)]
    b.node("Clip", [b.node("Concat", coords, axis=1), zero, one], output="boxes")
    _labels_output(b, 3)
    return _finalise(
        b,
        [_image_input()],
        [
            helper.make_tensor_value_info("boxes", TensorProto.FLOAT, [3, 4]),
            helper.make_tensor_value_info("scores", TensorProto.FLOAT, [3]),
            helper.make_tensor_value_info("labels", TensorProto.INT64, [3]),
        ],
        "synth-det: one normalised [x,y,w,h] box per RGB dominance mask; rows: red, green, blue.",
    )


def build_classifier() -> onnx.ModelProto:
    b = GraphBuilder("synth_cls")
    b.nodes.append(helper.make_node("Split", ["image"], ["chan_r", "chan_g", "chan_b"], name="split_channels", axis=1))
    wr = _scalar(b, "weight_r", 0.299)
    wg = _scalar(b, "weight_g", 0.587)
    wb = _scalar(b, "weight_b", 0.114)
    gain = _scalar(b, "logit_gain", LOGIT_GAIN)
    gray = b.node(
        "Add",
        [
            b.node("Add", [b.node("Mul", ["chan_r", wr]), b.node("Mul", ["chan_g", wg])]),
            b.node("Mul", ["chan_b", wb]),
        ],
    )
    mean_gray = b.node("ReduceMean", [gray], keepdims=0, axes=[2, 3])
    chan_max = b.node("Max", ["chan_r", "chan_g", "chan_b"])
    chan_min = b.node("Min", ["chan_r", "chan_g", "chan_b"])
    mean_sat = b.node("ReduceMean", [b.node("Sub", [chan_max, chan_min])], keepdims=0, axes=[2, 3])
    logits = b.node(
        "Concat",
        [
            b.node("Mul", [b.node("Sub", [_scalar(b, "one", 1.0), mean_gray]), gain]),
            b.node("Mul", [mean_gray, gain]),
            b.node("Mul", [mean_sat, gain]),
        ],
        axis=0,
    )
    b.node("Softmax", [b.node("Squeeze", [logits, b.const("axis1", np.array([1], dtype=np.int64))])], output="scores", axis=0)
    _labels_output(b, 3)
    return _finalise(
        b,
        [_image_input()],
        [
            helper.make_tensor_value_info("scores", TensorProto.FLOAT, [3]),
            helper.make_tensor_value_info("labels", TensorProto.INT64, [3]),
        ],
        "synth-cls: softmax over [dark, bright, colorful] from mean brightness and saturation.",
    )


def build_segmenter() -> onnx.ModelProto:
    b = GraphBuilder("synth_seg")
    masks = _channel_masks(b, "image")
    s = _dominance_stats(b, masks)
    k = _scalar(b, "uniform_half_width", UNIFORM_HALF_WIDTH)
    zero = _scalar(b, "zero", 0.0)
    one = _scalar(b, "one", 1.0)
    angles = np.linspace(0.0, 2.0 * np.pi, POLY_VERTICES, endpoint=False, dtype=np.float32)
    cos = b.const("cos", np.cos(angles).reshape(1, POLY_VERTICES))
    sin = b.const("sin", np.sin(angles).reshape(1, POLY_VERTICES))
    axis1 = b.const("axis1", np.array([1], dtype=np.int64))
    rx = b.node("Mul", [s["sx"], k])
    ry = b.node("Mul", [s["sy"], k])
    cx = b.node("Unsqueeze", [s["cx"], axis1])  # [3,1]
    cy = b.node("Unsqueeze", [s["cy"], axis1])
    px = b.node("Add", [cx, b.node("Mul", [b.node("Unsqueeze", [rx, axis1]), cos])])  # [3,V]
    py = b.node("Add", [cy, b.node("Mul", [b.node("Unsqueeze", [ry, axis1]), sin])])
    axis2 = b.const("axis2", np.array([2], dtype=np.int64))
    stacked = b.node("Concat", [b.node("Unsqueeze", [px, axis2]), b.node("Unsqueeze", [py, axis2])], axis=2)
    b.node("Clip", [stacked, zero, one], output="polys")
    _labels_output(b, 3)
    return _finalise(
        b,
        [_image_input()],
        [
            helper.make_tensor_value_info("polys", TensorProto.FLOAT, [3, POLY_VERTICES, 2]),
            helper.make_tensor_value_info("scores", TensorProto.FLOAT, [3]),
            helper.make_tensor_value_info("labels", TensorProto.INT64, [3]),
        ],
        "synth-seg: one normalised 16-vertex ellipse [x,y] per RGB dominance mask; rows: red, green, blue.",
    )


BUILDERS = {
    "synth-det": ("detection", "RectangleLabels", build_detector, CLASSES_RGB),
    "synth-cls": ("classification", "Choices", build_classifier, CLASSES_CLS),
    "synth-seg": ("segmentation", "PolygonLabels", build_segmenter, CLASSES_RGB),
}
MODEL_VERSION = "1.0.0"


def build_all() -> dict[str, tuple[bytes, dict]]:
    results: dict[str, tuple[bytes, dict]] = {}
    for key, (task, control, builder, classes) in BUILDERS.items():
        model = builder()
        data = model.SerializeToString(deterministic=True)
        filename = f"{key}-{MODEL_VERSION}.onnx"
        outputs = [o.name for o in model.graph.output]
        results[key] = (
            data,
            {
                "model_key": key,
                "model_version": MODEL_VERSION,
                "file": filename,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
                "task": task,
                "output_control": control,
                "classes": list(classes),
                "input": {"name": "image", "layout": "NCHW", "size": [SIZE, SIZE], "range": [0.0, 1.0], "color": "RGB"},
                "outputs": outputs,
                "capabilities": {"modalities": ["image"], "control_types": [control], "modes": ["batch", "interactive"]},
                "license": "CC0-1.0 (synthetic, generated in-repo; no trained weights)",
            },
        )
    return results


def write_all() -> dict:
    built = build_all()
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    for _data, entry in built.values():
        (MODELS_DIR / entry["file"]).write_bytes(_data)
    manifest = {
        "manifest_version": 1,
        "generator": {"tool": "tools/build_fixtures.py", "onnx_version": onnx.__version__, "opset": OPSET, "ir_version": IR_VERSION},
        "models": [built[key][1] for key in BUILDERS],
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def check() -> int:
    """Regenerate in memory and compare with the committed files and manifest."""
    built = build_all()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    ok = True
    for entry in manifest["models"]:
        data, fresh = built[entry["model_key"]]
        on_disk = (MODELS_DIR / entry["file"]).read_bytes()
        same_bytes = on_disk == data
        same_meta = all(entry[k] == fresh[k] for k in ("sha256", "bytes", "classes", "outputs"))
        print(f"{entry['model_key']}: bytes_match={same_bytes} manifest_match={same_meta} sha256={entry['sha256']}")
        ok = ok and same_bytes and same_meta
    print("OK" if ok else "MISMATCH")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="verify committed fixtures are reproducible instead of writing")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    manifest = write_all()
    for entry in manifest["models"]:
        print(f"wrote {entry['file']} ({entry['bytes']} bytes) sha256={entry['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
