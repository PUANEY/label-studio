"""Per-request orchestration: validate -> decode -> run -> post-process, per item.

Every item is executed on a bounded thread pool with its own timeout so one
slow or malformed item cannot stall a batch; item failures become
``status=error`` entries while the rest of the batch still completes.
"""

from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import Executor

from .config import Config
from .errors import ITEM_INFERENCE_FAILED, ITEM_TIMEOUT, WARN_CONTEXT_IGNORED, ItemError
from .media import decode_inline_image
from .models import ModelRegistry
from .results import postprocess
from .validation import ValidatedRequest, validate_request

LOG = logging.getLogger("mzs_inference.predict")


class Predictor:
    def __init__(self, registry: ModelRegistry, config: Config, executor: Executor):
        self.registry = registry
        self.config = config
        self.executor = executor

    def _process_item(self, request: ValidatedRequest, item) -> dict:
        warnings: list[str] = []
        if item.context:
            warnings.append(WARN_CONTEXT_IGNORED)
        model = request.model
        spec = model.spec
        media = item.inputs[request.control.to_name]
        t0 = time.perf_counter()
        image = decode_inline_image(
            media.data,
            media.content_type,
            allowed_content_types=self.config.allowed_content_types,
            max_image_bytes=self.config.max_image_bytes,
            input_size=spec.input_size,
        )
        t1 = time.perf_counter()
        outputs = model.session.run(list(spec.outputs), {spec.input_name: image.tensor})
        t2 = time.perf_counter()
        outcome = postprocess(
            model,
            dict(zip(spec.outputs, outputs)),
            image,
            item.task_id,
            request.control,
            request.label_map,
            min_score=request.min_score,
            max_results=request.max_results,
        )
        t3 = time.perf_counter()
        warnings.extend(w for w in outcome.warnings if w not in warnings)
        entry = {
            "task_id": item.task_id,
            "status": "ok" if outcome.results else "no_result",
            "result": outcome.results,
            "warnings": warnings,
        }
        if outcome.score is not None:
            entry["score"] = outcome.score
        timings = {"preprocess_ms": t1 - t0, "inference_ms": t2 - t1, "postprocess_ms": t3 - t2}
        return {"item": entry, "timings": timings}

    async def predict(self, body: dict) -> dict:
        request = validate_request(body, registry=self.registry, cfg=self.config)
        loop = asyncio.get_running_loop()
        timeout = self.config.item_timeout_ms / 1000.0
        totals = {"preprocess_ms": 0.0, "inference_ms": 0.0, "postprocess_ms": 0.0}
        items: list[dict] = []
        for item in request.items:
            try:
                processed = await asyncio.wait_for(loop.run_in_executor(self.executor, self._process_item, request, item), timeout)
            except ItemError as exc:
                items.append({"task_id": item.task_id, "status": "error", "result": [], "error_code": exc.code, "warnings": []})
                continue
            except asyncio.TimeoutError:
                LOG.warning("item timeout request_id=%s task_id=%r timeout_ms=%d", request.request_id, item.task_id, self.config.item_timeout_ms)
                items.append({"task_id": item.task_id, "status": "error", "result": [], "error_code": ITEM_TIMEOUT, "warnings": []})
                continue
            except Exception:  # noqa: BLE001 - defensive: never let one item take down the batch
                LOG.exception("item failed request_id=%s task_id=%r", request.request_id, item.task_id)
                items.append({"task_id": item.task_id, "status": "error", "result": [], "error_code": ITEM_INFERENCE_FAILED, "warnings": []})
                continue
            items.append(processed["item"])
            for key in totals:
                totals[key] += processed["timings"][key]
        return {
            "request_id": request.request_id,
            "model_version": request.model.spec.model_version,
            "mapping_version": request.mapping_version,
            "items": items,
            "timings_ms": {key: int(round(value * 1000)) for key, value in totals.items()},
        }
