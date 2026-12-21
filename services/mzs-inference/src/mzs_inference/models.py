"""Model manifest, integrity verification and ONNX Runtime session management.

The service never downloads weights: it loads only the files listed in
``models/manifest.json`` next to the package (or ``MZS_INFERENCE_MODELS_DIR``),
verifies their SHA-256 at start-up and fails closed on any mismatch. The
runtime reported by ``/v1/version`` is the *actual* provider in use — a CUDA
request on a build without the CUDA provider is an error, never a silent
fallback to CPU.
"""

from __future__ import annotations

import hashlib
import json
import platform
from dataclasses import dataclass
from pathlib import Path

import onnxruntime as ort

CPU = "CPUExecutionProvider"
CUDA = "CUDAExecutionProvider"


class ModelLoadError(RuntimeError):
    """Raised at start-up when the manifest or a model file cannot be trusted."""


@dataclass(frozen=True)
class ModelSpec:
    model_key: str
    model_version: str
    file: str
    sha256: str
    bytes: int
    task: str
    output_control: str  # Label Studio control tag name, e.g. "RectangleLabels"
    classes: tuple[str, ...]
    input_name: str
    input_size: tuple[int, int]
    outputs: tuple[str, ...]
    capabilities: dict

    @property
    def result_type(self) -> str:
        """Label Studio result ``type`` is the lower-case control tag name."""
        return self.output_control.lower()


@dataclass(frozen=True)
class LoadedModel:
    spec: ModelSpec
    session: ort.InferenceSession
    providers: tuple[str, ...]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(models_dir: Path) -> list[ModelSpec]:
    manifest_path = models_dir / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ModelLoadError(f"cannot read model manifest {manifest_path}: {exc}") from exc
    if manifest.get("manifest_version") != 1:
        raise ModelLoadError(f"unsupported manifest_version {manifest.get('manifest_version')!r}")
    entries = manifest.get("models")
    if not isinstance(entries, list) or not entries:
        raise ModelLoadError("model manifest lists no models")
    specs: list[ModelSpec] = []
    seen: set[str] = set()
    for entry in entries:
        key = entry.get("model_key")
        if not isinstance(key, str) or not key or key in seen:
            raise ModelLoadError(f"invalid or duplicate model_key {key!r} in manifest")
        seen.add(key)
        filename = entry.get("file", "")
        if not filename or "/" in filename or "\\" in filename or filename in (".", ".."):
            raise ModelLoadError(f"model {key}: unsafe file name {filename!r}")
        input_meta = entry.get("input") or {}
        size = input_meta.get("size") or []
        try:
            input_size = (int(size[0]), int(size[1]))
        except (TypeError, ValueError, IndexError) as exc:
            raise ModelLoadError(f"model {key}: input.size must be [height, width]") from exc
        specs.append(
            ModelSpec(
                model_key=key,
                model_version=str(entry.get("model_version", "")),
                file=filename,
                sha256=str(entry.get("sha256", "")),
                bytes=int(entry.get("bytes", -1)),
                task=str(entry.get("task", "")),
                output_control=str(entry.get("output_control", "")),
                classes=tuple(str(c) for c in entry.get("classes", [])),
                input_name=str(input_meta.get("name", "image")),
                input_size=input_size,
                outputs=tuple(entry.get("outputs", [])),
                capabilities=dict(entry.get("capabilities", {})),
            )
        )
    return specs


def resolve_providers(device: str) -> list[str]:
    available = ort.get_available_providers()
    if device == "cuda":
        if CUDA not in available:
            raise ModelLoadError(
                "MZS_INFERENCE_DEVICE=cuda requested but this onnxruntime build has no CUDAExecutionProvider "
                f"(available: {available}); use the CUDA image or set device=cpu"
            )
        return [CUDA, CPU]
    if device == "auto":
        return [CUDA, CPU] if CUDA in available else [CPU]
    return [CPU]


def _session_options() -> ort.SessionOptions:
    options = ort.SessionOptions()
    # Single-threaded, deterministic execution; concurrency comes from request isolation.
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    options.log_severity_level = 3  # errors only
    return options


class ModelRegistry:
    """Loads and owns every model served by this process instance."""

    def __init__(self, models_dir: Path, *, device: str = "cpu", model_keys: tuple[str, ...] = (), default_model_key: str | None = None):
        self.models_dir = Path(models_dir)
        self.device = device
        self.model_keys = tuple(model_keys)
        self.default_model_key = default_model_key
        self._models: dict[str, LoadedModel] = {}
        self._default = ""
        self.providers: tuple[str, ...] = ()

    @property
    def loaded(self) -> bool:
        return bool(self._models)

    def keys(self) -> list[str]:
        return list(self._models)

    def get(self, model_key: str) -> LoadedModel | None:
        return self._models.get(model_key)

    def default(self) -> LoadedModel:
        return self._models[self._default]

    def load(self) -> None:
        specs = load_manifest(self.models_dir)
        by_key = {spec.model_key: spec for spec in specs}
        selected = list(self.model_keys) or [spec.model_key for spec in specs]
        missing = [key for key in selected if key not in by_key]
        if missing:
            raise ModelLoadError(f"configured model keys not present in manifest: {missing}; available: {list(by_key)}")
        providers = resolve_providers(self.device)
        for key in selected:
            spec = by_key[key]
            path = self.models_dir / spec.file
            if not path.is_file():
                raise ModelLoadError(f"model {key}: file missing: {path}")
            if path.stat().st_size != spec.bytes:
                raise ModelLoadError(f"model {key}: size mismatch for {spec.file} (manifest {spec.bytes}, file {path.stat().st_size})")
            digest = _sha256(path)
            if digest != spec.sha256:
                raise ModelLoadError(f"model {key}: sha256 mismatch for {spec.file} (manifest {spec.sha256}, file {digest})")
            try:
                session = ort.InferenceSession(str(path), sess_options=_session_options(), providers=providers)
            except Exception as exc:  # ort raises Fail/InvalidGraph types that differ across versions
                raise ModelLoadError(f"model {key}: onnxruntime failed to load {spec.file}: {exc}") from exc
            inputs = session.get_inputs()
            if len(inputs) != 1 or inputs[0].name != spec.input_name:
                raise ModelLoadError(f"model {key}: expected a single input named {spec.input_name!r}, got {[i.name for i in inputs]}")
            shape = inputs[0].shape
            expected = [1, 3, spec.input_size[0], spec.input_size[1]]
            if any(isinstance(a, int) and a != e for a, e in zip(shape, expected)) or len(shape) != 4:
                raise ModelLoadError(f"model {key}: input shape {shape} does not match manifest {expected}")
            output_names = [o.name for o in session.get_outputs()]
            if set(spec.outputs) - set(output_names):
                raise ModelLoadError(f"model {key}: outputs {spec.outputs} not all produced by the graph ({output_names})")
            active_providers = tuple(session.get_providers())
            if not active_providers:
                raise ModelLoadError(f"model {key}: ONNX Runtime session reported no active execution provider")
            requested_provider = CUDA if self.device == "cuda" else CPU if self.device == "cpu" else None
            if requested_provider is not None and active_providers[0] != requested_provider:
                raise ModelLoadError(
                    f"model {key}: requested {requested_provider} but session activated {active_providers[0]}"
                )
            self._models[key] = LoadedModel(spec=spec, session=session, providers=active_providers)
        self._default = self.default_model_key or selected[0]
        if self._default not in self._models:
            raise ModelLoadError(f"default model {self._default!r} is not loaded")

    def runtime_info(self) -> dict:
        providers = self.default().providers
        device = "cuda" if providers and providers[0] == CUDA else "cpu"
        return {
            "provider": "onnxruntime",
            "provider_version": ort.__version__,
            "device": device,
            "arch": platform.machine(),
            "os": platform.system().lower(),
            "providers": list(providers),
        }

    def _model_summary(self, model: LoadedModel) -> dict:
        spec = model.spec
        return {
            "model_key": spec.model_key,
            "model_version": spec.model_version,
            "task": spec.task,
            "capabilities": dict(spec.capabilities),
            "classes": list(spec.classes),
            "sha256": spec.sha256,
        }

    def version_payload(self, service_version: str, limits: dict) -> dict:
        default = self.default()
        return {
            "service_version": service_version,
            "protocol_version": "1",
            "adapter": "native_v1",
            "model_key": default.spec.model_key,
            "model_version": default.spec.model_version,
            "runtime": self.runtime_info(),
            "capabilities": dict(default.spec.capabilities),
            "models": [self._model_summary(self._models[k]) for k in self._models],
            "limits": limits,
        }
