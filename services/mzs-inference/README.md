# mzs-inference — I1 standalone ONNX Runtime CPU reference inference service

Implementation of work package **I1** (*独立推理*) from `docs/maizhishu/architecture-and-delivery.md` §6.3 and §7. It is the `native_v1` adapter endpoint the platform (B4 model registry / pre-labeling) talks to. The service is a separate Python package with its **own locked dependencies** (`uv.lock`), runs on **ONNX Runtime CPU**, **never touches the platform database, Redis or object storage**, makes **no outbound network connections**, and can be started, stopped and upgraded independently of Label Studio.

> Scope of this build: the CPU *reference* configuration with fixed synthetic fixtures. CUDA and domestic ("信创") runtime builds are deliberately **not** included; the version endpoint always reports the runtime that is actually in use (a CUDA request on a CPU-only build is a start-up error, never a silent fallback).

## What is implemented

| Area | Status |
|---|---|
| `GET /health/live`, `GET /health/ready` | ✅ unauthenticated process / readiness probes (internal network only) |
| `GET /v1/version` | ✅ authenticated; service/protocol/adapter versions, **actual** runtime (provider, device, arch, OS), capabilities, loaded models, limits |
| `POST /v1/predict` | ✅ authenticated; `native_v1` request/response contract of §6.3, per-item status/errors, Label Studio result structures |
| Models | ✅ three **separate** fixed ONNX graphs: `synth-det` (RectangleLabels), `synth-cls` (Choices), `synth-seg` (PolygonLabels), generated reproducibly by `tools/build_fixtures.py`, SHA-256 pinned in `models/manifest.json` and verified at start-up |
| Media | ✅ inline `image/png` / `image/jpeg` bytes only (allowlisted, format-verified, size- and pixel-bounded, EXIF-aware). See [Unsupported flows](#unsupported-flows-explicitly-rejected) |
| Auth | ✅ `Authorization: Bearer <credential>` (RFC 6750 charset, ≥ 32 chars, constant-time compare); fail-closed start-up without it |
| Bounds | ✅ body / image / batch / results / timeouts / concurrency limits, `413`, `429`, `503` semantics |
| TLS | ⚪ optional termination in-process (`MZS_INFERENCE_TLS_CERT_FILE`/`_KEY_FILE`); normally terminate at the internal proxy |
| URL / storage-reference media | ❌ not implemented (rejected with `422 UNSUPPORTED_INPUT`) — see below |

## Layout

```
services/mzs-inference/
├── pyproject.toml, uv.lock, .python-version   # own locked dependency set (runtime: onnxruntime, numpy, pillow, uvicorn)
├── src/mzs_inference/
│   ├── __main__.py      CLI: mzs-inference serve | check | version
│   ├── config.py        env configuration, fail-closed validation
│   ├── http.py          raw-ASGI app: routing, bounded bodies, auth, envelopes, concurrency gate, logging
│   ├── auth.py          bearer credential check
│   ├── validation.py    POST /v1/predict request validation (request-level)
│   ├── media.py         inline image decoding with bounds
│   ├── models.py        manifest, SHA-256 verification, ONNX Runtime sessions, actual runtime info
│   ├── inference.py     per-item orchestration with timeouts
│   ├── results.py       ONNX outputs -> Label Studio results (percent geometry, label mapping)
│   └── errors.py        error codes / envelopes
├── models/              manifest.json + the three generated .onnx fixtures (committed, tiny)
├── tools/build_fixtures.py   reproducible fixture generator (`--check` verifies the committed bytes)
├── tests/               protocol, validation, real-CPU inference, live uvicorn process
├── Dockerfile           independent image (python:3.12-slim, non-root, read-only friendly)
└── compose.yml, compose.env.example   optional standalone deploy profile (separate Compose project)
```

## Running locally

```bash
cd services/mzs-inference
uv sync --frozen --group dev                      # runtime + test dependencies from uv.lock
export MZS_INFERENCE_AUTH_TOKEN=$(openssl rand -hex 32)   # see below; >= 32 chars required
uv run mzs-inference check                        # validates config, verifies model hashes, prints /v1/version
uv run mzs-inference serve --host 127.0.0.1 --port 8090
```


`mzs-inference check` exits non-zero (`78` = bad config, `70` = model integrity/load failure) and never prints the credential.

## Protocol

All JSON is UTF-8 `snake_case`. Success responses are plain objects; every non-2xx response is the W0 error envelope

```json
{"error": {"code": "INVALID_PARAMETER", "message": "...", "fields": {"items[1].task_id": "duplicate"}, "request_id": "..."}}
```

`fields` points at the offending request location. Responses carry `X-Request-Id` (echoes a client `X-Request-Id`, else the body `request_id`, else generated), `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`. The service never redirects (no 3xx); clients must still be configured to never follow redirects or forward the credential to another host.

### Authentication

`/v1/*` requires `Authorization: Bearer <MZS_INFERENCE_AUTH_TOKEN>`; missing, malformed or wrong credentials → `401 AUTHENTICATION_REQUIRED` + `WWW-Authenticate: Bearer` (the credential is never logged). `/health/*` is unauthenticated by design and must only be reachable from the internal network. Rotation = restart with a new token/file.

### `GET /health/live` → `200 {"status":"ok","service_version":"0.1.0"}`
### `GET /health/ready` → `200 {"status":"ready","models":[...],"runtime":{...}}` once every configured model is loaded, else `503 {"status":"starting"}`

### `GET /v1/version`

```json
{
  "service_version": "0.1.0",
  "protocol_version": "1",
  "adapter": "native_v1",
  "model_key": "synth-det",
  "model_version": "1.0.0",
  "runtime": {"provider": "onnxruntime", "provider_version": "...", "device": "cpu", "arch": "...", "os": "...", "providers": ["CPUExecutionProvider"]},
  "capabilities": {"modalities": ["image"], "control_types": ["RectangleLabels"], "modes": ["batch", "interactive"]},
  "models": [{"model_key": "...", "model_version": "...", "task": "...", "capabilities": {...}, "classes": ["red", "green", "blue"], "sha256": "..."}],
  "limits": {"max_batch_items": 16, "max_body_bytes": 16777216, "max_image_bytes": 2097152, "max_pixels": 25000000,
             "max_results_per_item": 100, "item_timeout_ms": 5000, "request_timeout_ms": 30000, "max_concurrency": 4,
             "default_min_score": 0.35, "media": {"input_kinds": ["inline_base64"], "allowed_content_types": ["image/png", "image/jpeg"]}}
}
```

`runtime` is read from the live ONNX Runtime session (`device` is `cuda` only when `CUDAExecutionProvider` is first in the session's provider list). `model_key`/`model_version`/`capabilities` describe the default model; `models[]` lists every loaded model with its output classes so the platform can compile `label_map`.

### `POST /v1/predict` (`Content-Type: application/json`)

Request (unknown keys are rejected):

```json
{
  "request_id": "pl-011-3f9a",
  "model_key": "synth-det",
  "model_version": "1.0.0",
  "mode": "batch",
  "label_schema": {
    "config_digest": "<digest of the project label config>",
    "output_controls": [{"from_name": "bboxes", "to_name": "image", "type": "RectangleLabels", "labels": ["汽车", "行人", "自行车"]}]
  },
  "items": [
    {"task_id": 1001, "inputs": {"image": {"kind": "inline_base64", "content_type": "image/png", "data_base64": "iVBORw0K..."}}, "context": {}}
  ],
  "mapping_version": "map-1",
  "label_map": {"red": "汽车", "green": "行人", "blue": "自行车"},
  "options": {"min_score": 0.35, "max_results": 100}
}
```

* `model_version` is optional for compatibility with clients that cannot yet pin a version. When omitted, inference runs the currently loaded revision and the response always echoes that exact `model_version`; the service never hot-swaps models during process lifetime. Production callers should send the version discovered from `/v1/version` and treat `409 MODEL_REVISION_CHANGED` as a refresh/revalidation boundary before retrying. A supplied version that differs from the loaded version is rejected.
* `label_schema.output_controls[].type` accepts the Label Studio control tag name or the result type (`RectangleLabels` / `rectanglelabels`). Exactly one control must match the model's output control, otherwise `422 INCOMPATIBLE_CONFIG`.
* `items[].inputs` must contain exactly one entry keyed by the control's `to_name`. Only `kind: "inline_base64"` is supported.
* `label_map` (optional) maps **model class name or class index** → Label Studio label. Explicit mappings overlay same-name fallback mappings, and the merged mapping is validated for every model class: every non-null target must exist in the matched control's `labels` list (`422 INCOMPATIBLE_CONFIG` otherwise). A `null` value explicitly drops that model class (results are skipped with an `UNMAPPED_LABEL` warning). Omitting the map uses identity mapping only when each model class is also a configured Label Studio label; otherwise reject and require an explicit mapping or null opt-out.
* `options.min_score` (default `MZS_INFERENCE_DEFAULT_MIN_SCORE` = 0.35) filters results; `options.max_results` caps results per item.
* `mode: interactive` accepts exactly one item. `context` is accepted but ignored (`CONTEXT_IGNORED` warning) — the synthetic models have no interactive prompt input.

Response `200`:

```json
{
  "request_id": "pl-011-3f9a",
  "model_version": "1.0.0",
  "mapping_version": "map-1",
  "items": [
    {"task_id": 1001, "status": "ok", "score": 1.0,
     "result": [{"id": "1a2b3c4d5e", "from_name": "bboxes", "to_name": "image", "type": "rectanglelabels",
                 "original_width": 320, "original_height": 240, "image_rotation": 0,
                 "value": {"x": 0.0, "y": 0.0, "width": 100.0, "height": 100.0, "rotation": 0, "rectanglelabels": ["汽车"]},
                 "score": 1.0}],
     "warnings": ["BELOW_THRESHOLD", "BELOW_THRESHOLD"]}
  ],
  "timings_ms": {"preprocess_ms": 1, "inference_ms": 1, "postprocess_ms": 0}
}
```

* Items are returned **in request order with the same `task_id`s**; the batch never contains extra items and an item never contains results for another task.
* `status` is `ok` (≥ 1 result), `no_result` (nothing passed the threshold / all classes unmapped) or `error` (per-item failure, `error_code` set, `result: []`). Other items in the batch are unaffected.
* `result[]` uses the Label Studio structure for the control type: `rectanglelabels` (`value.x/y/width/height/rotation` in **percent** of `original_width/height`, EXIF orientation applied), `polygonlabels` (`value.points` as `[[x_percent, y_percent], ...]` coordinate pairs, matching `PolygonRegion.serialize()`), `choices` (`value.choices[]`). Each result carries `score`; the item `score` is the minimum result score for region models (architecture §6.2) and the top probability for classifiers. Coordinates are rounded to 0.01 % and scores to 4 decimals, so identical inputs give byte-identical results. Result `id`s are deterministic (10 hex chars derived from model, task, control and row index).
* `timings_ms` are summed over the batch (`preprocess` = decode/resize, `inference` = ONNX Runtime, `postprocess` = geometry/label mapping).

### Request-level errors

| HTTP | `error.code` | When |
|---|---|---|
| 400 | `INVALID_PARAMETER` | malformed JSON (NaN/Infinity rejected), non-object body, schema violations, unknown keys, duplicate `task_id`s, empty/oversized `items`, invalid base64, bad `options`, interactive with ≠ 1 item |
| 401 | `AUTHENTICATION_REQUIRED` | missing / invalid bearer credential on `/v1/*` |
| 404 | `NOT_FOUND`, `MODEL_NOT_FOUND` | unknown route; `model_key` not loaded by this instance |
| 405 | `METHOD_NOT_ALLOWED` | wrong verb (`Allow` header set) |
| 409 | `MODEL_REVISION_CHANGED` | request `model_version` ≠ loaded version |
| 413 | `PAYLOAD_TOO_LARGE` | body exceeds `MZS_INFERENCE_MAX_BODY_BYTES` (declared or streamed) |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | `Content-Type` is not `application/json` |
| 422 | `INCOMPATIBLE_CONFIG` | label schema has no/ambiguous matching control; `label_map` key is not a model class; `label_map` value is not a schema label; `mode` unsupported by the model |
| 422 | `UNSUPPORTED_INPUT` | media `kind` other than `inline_base64` (e.g. `url`, `storage_ref`) |
| 429 | `RATE_LIMITED` | more than `MZS_INFERENCE_MAX_CONCURRENCY` predict requests in flight (`Retry-After: 1`) |
| 500 | `INTERNAL_ERROR` | unexpected failure (details only in the server log) |
| 503 | `NOT_READY` | models not loaded yet |
| 503 | `UPSTREAM_TIMEOUT` | request exceeded `MZS_INFERENCE_REQUEST_TIMEOUT_MS` (transient; retry the batch) |

### Item-level errors (`status: "error"`)

`INPUT_TOO_LARGE` (bytes or pixels over the limit), `UNSUPPORTED_MEDIA` (content type not allowlisted, animated/multi-frame), `INVALID_MEDIA` (undecodable, truncated, or declared type ≠ actual format), `TIMEOUT` (item exceeded `MZS_INFERENCE_ITEM_TIMEOUT_MS`), `INFERENCE_FAILED` (runtime error / non-finite output), `UNKNOWN_LABEL` (model emitted a class outside its manifest).

### Item-level warnings

`BELOW_THRESHOLD` (a model row was filtered by `min_score`), `UNMAPPED_LABEL:<class>` (class mapped to `null`), `RESULTS_TRUNCATED`, `CONTEXT_IGNORED`, `CLIPPED_GEOMETRY`, `DEGENERATE_GEOMETRY`.

## Models (fixed synthetic fixtures)

The fixtures are **not trained networks**. Each is a small deterministic ONNX graph (opset 17) over a 64×64 RGB tensor in [0, 1] — enough to exercise the full protocol with real ONNX Runtime CPU execution and stable, explainable outputs:

| `model_key` | Task / control | Classes | Rule |
|---|---|---|---|
| `synth-det` | detection / `RectangleLabels` | `red, green, blue` | for each colour channel, the pixels where that channel exceeds the other two by ≥ 0.15 form a region; the region's score is `min(1, coverage × 4)` and its box is centroid ± √3·σ (the exact extent of a uniform region), clipped to the image |
| `synth-cls` | classification / `Choices` | `dark, bright, colorful` | softmax over `6·(1 − mean brightness)`, `6·mean brightness`, `6·mean saturation` |
| `synth-seg` | segmentation / `PolygonLabels` | `red, green, blue` | same regions as `synth-det`, emitted as 16-vertex ellipses with semi-axes √3·σ |

Hence a pure red image yields one `汽车` box covering the whole image, a half-red/half-green image yields two boxes, a grey image yields `no_result`, a black image classifies as `夜间` with score ≈ 0.995, and so on (the test-suite asserts these values). Rebuild and verify:

```bash
uv run --group dev python tools/build_fixtures.py          # rewrites models/*.onnx + manifest.json
uv run --group dev python tools/build_fixtures.py --check  # committed bytes reproducible? prints sha256 per model
```

Byte-identical output requires the locked `onnx` version (recorded as `generator.onnx_version` in the manifest); `tests/test_fixtures.py` enforces both reproducibility and manifest integrity, and the service refuses to start if a model's size or SHA-256 differs from the manifest.

## Media handling and allowlist

* Only `kind: "inline_base64"` with `content_type` ∈ {`image/png`, `image/jpeg`} (configurable allowlist is **not** exposed on purpose — extend `config.ALLOWED_CONTENT_TYPES` in code). The declared type must match the decoded format.
* Bounds: encoded bytes ≤ `MZS_INFERENCE_MAX_IMAGE_BYTES` (2 MiB), decoded pixels ≤ `MZS_INFERENCE_MAX_PIXELS` (25 MP; Pillow's decompression-bomb guard is turned into a hard error), request body ≤ `MZS_INFERENCE_MAX_BODY_BYTES` (16 MiB), ≤ 16 items per batch.
* Decoding applies EXIF orientation (browsers show EXIF-rotated images, so `original_width/height` must match what the annotator sees) and resizes to the model input; the full file is decoded so truncated files fail as `INVALID_MEDIA`.

### Unsupported flows (explicitly rejected)

| Flow | Behaviour |
|---|---|
| Remote media `url`, pre-signed URLs, platform storage references (`storage_ref`), "one-time short-lived media tickets" from §3/§6.3 | **not implemented** — `422 UNSUPPORTED_INPUT` for the whole request. The service has no HTTP client and no outbound network access; wiring a media gateway needs an audited egress allow-list (see README of `deploy/mzs`). Until then the platform inlines bytes. |
| Video, audio, text, PDF, SVG, GIF, TIFF, WebP, BMP, animated PNG/APNG | `UNSUPPORTED_MEDIA` per item (not allowlisted) |
| Interactive prompts / `context` (e.g. SAM-style boxes) | accepted but ignored (`CONTEXT_IGNORED`); the fixtures have no prompt input |
| `ls_ml` adapter (`/health`, `/setup`, `/predict`, `/versions`) | out of scope for I1 — the platform side (B4) adapts existing Label Studio ML backends itself |
| CUDA / domestic accelerators | not in this build; `MZS_INFERENCE_DEVICE=cuda` on a CPU build fails at start-up with a clear message. `device` is always reported truthfully. |

## Configuration (`MZS_INFERENCE_*`)

| Variable | Default | Notes |
|---|---|---|
| `AUTH_TOKEN` / `AUTH_TOKEN_FILE` | — (required) | service credential; ≥ 32 chars, `b64token` charset; exactly one source |
| `HOST`, `PORT` | `127.0.0.1`, `8090` | bind inside the trusted network only |
| `MODELS_DIR` | `services/mzs-inference/models` | directory holding `manifest.json` + `.onnx` files |
| `MODEL_KEYS`, `DEFAULT_MODEL_KEY` | all / first | restrict the models an instance serves (e.g. one instance per model) |
| `DEVICE` | `cpu` | `cpu` \| `cuda` \| `auto` (auto prefers CUDA when the provider exists); reported value is always the actual provider |
| `MAX_BODY_BYTES`, `MAX_IMAGE_BYTES`, `MAX_PIXELS` | 16 MiB, 2 MiB, 25 MP | media bounds (image ≤ ½ body) |
| `MAX_BATCH_ITEMS`, `MAX_RESULTS_PER_ITEM` | 16, 100 | batch / result bounds |
| `ITEM_TIMEOUT_MS`, `REQUEST_TIMEOUT_MS` | 5000, 30000 | per-item and request-level deadlines |
| `MAX_CONCURRENCY` | 4 | in-flight predict requests; also the worker-pool size |
| `DEFAULT_MIN_SCORE` | 0.35 | default `options.min_score` (architecture §4 suggests 0.35) |
| `TLS_CERT_FILE`, `TLS_KEY_FILE` | — | optional in-process TLS; set both |
| `LOG_LEVEL` | `info` | structured one-line logs; no credentials, no media bytes |

Invalid configuration stops the process with every problem listed (exit code 78).

## Deployment

* **Image**: `docker build -t mzs-inference:0.1.0 services/mzs-inference` — multi-stage `python:3.12-slim`, `uv sync --frozen --no-dev`, non-root UID 10001, `HEALTHCHECK` on `/health/ready`. The build needs the package index (or a pre-loaded wheel cache for offline bundles); the runtime does not.
* **Standalone profile** (`compose.yml`, optional): a *separate* Compose project (`name: mzs-inference`) with no relation to `deploy/mzs/compose.yml` — it does not define or touch PostgreSQL/Redis containers. It runs one read-only, capability-dropped container, reads the credential from `MZS_SECRETS_DIR/inference_token`, and publishes the port on `127.0.0.1` only.
* **O1 integration** (to be wired by `deploy/mzs` owners, not done here): attach the service to the internal `backend` network without published ports, let the worker reach it by the fixed service name, keep `/health/*` on the internal network, terminate TLS at the trusted proxy, and record `model_key`/`model_version`/`endpoint_revision` from `/v1/version` in the model registry. Clients must not follow redirects or send the credential to another host.
* **Isolation**: the service opens no outbound connections (verified by `tests/test_predict_cpu.py::test_service_never_imports_platform_or_network_modules`), so an egress-deny policy for its container is safe.

## Tests

```bash
uv sync --frozen --group dev
uv run --group dev python tools/build_fixtures.py --check
uv run pytest -v            # includes real ONNX Runtime CPU inference and a live uvicorn process
```

`tests/test_live_server.py` starts `python -m mzs_inference serve` as a real process (random loopback port), exercises health/auth/version/predict/413 over TCP and asserts a clean `SIGTERM` exit. `tests/test_predict_cpu.py` runs the three fixtures on real CPU sessions and checks geometry, label mapping (Chinese and identity), thresholds, per-item errors, batch alignment, determinism and request-level rejections.
