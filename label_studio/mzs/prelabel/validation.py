"""Deterministic validation of inference responses before anything reaches a ``Prediction``.

The platform re-checks what the service already enforces (architecture §6.3): the answer belongs to
the request, covers exactly the requested tasks in order, and every region targets a declared
control with declared labels, finite geometry and bounded scores. Unknown labels and incomplete
output are rejected, never repaired.
"""

import math
import re
from dataclasses import dataclass
from functools import lru_cache

from label_studio_sdk.label_interface import LabelInterface
from mzs.jobs.models import ItemState

from .client import DEFAULT_MAX_RESULTS, UpstreamError
from .schema import RESULT_KEYS, VALUE_LIST_KEY

OK, SKIPPED, FAILED = 'ok', 'skipped', 'failed'
TOKEN = re.compile(r'^[A-Z][A-Z0-9_]{0,63}$')
ITEM_STATES = {OK: ItemState.SUCCEEDED, SKIPPED: ItemState.SKIPPED, FAILED: ItemState.FAILED}


@dataclass(frozen=True)
class Outcome:
    state: str
    reason: str = ''
    result: tuple = ()
    score: float | None = None
    accept_score: float | None = None
    unfiltered: bool = False

    @property
    def item_state(self):
        return ITEM_STATES[self.state]


def _rejected(task_ids, reason):
    return {task_id: Outcome(FAILED, reason) for task_id in task_ids}


def _finite(value):
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(_finite(item) for item in value.values())
    if isinstance(value, list):
        return all(_finite(item) for item in value)
    return True


def _score(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value) if 0 <= value <= 1 else None


@lru_cache(maxsize=32)
def _interface(label_config):
    return LabelInterface(label_config)


def _validate_region(entry, controls, label_config):
    """Return a normalized region or raise ``ValueError`` with a stable reason."""
    if not isinstance(entry, dict) or set(entry) - RESULT_KEYS:
        raise ValueError('INVALID_MODEL_OUTPUT')
    missing = {'id', 'from_name', 'to_name', 'type', 'value'} - set(entry)
    if missing or not isinstance(entry['value'], dict) or not _finite(entry):
        raise ValueError('INVALID_MODEL_OUTPUT')
    key = (str(entry['from_name']), str(entry['to_name']), str(entry['type']).lower())
    control = next((item for item in controls if (item.from_name, item.to_name, item.type.lower()) == key), None)
    if control is None:
        raise ValueError('INVALID_MODEL_OUTPUT')
    labels = entry['value'].get(VALUE_LIST_KEY[key[2]], [])
    if not isinstance(labels, list) or any(label not in control.labels for label in labels):
        raise ValueError('UNKNOWN_LABEL')
    errors = _interface(label_config).validate_prediction({'result': [entry]}, return_errors=True)
    if errors:
        raise ValueError('INVALID_MODEL_OUTPUT')
    return entry


def complete_annotation(result, controls, label_config):
    """Check the entire formal result against the native template and its required controls."""
    interface = _interface(label_config)
    if not interface.validate_annotation({'result': list(result)}):
        return False
    filled = {
        (entry['from_name'], entry['to_name'], entry['type'].lower())
        for entry in result
        if entry['value'].get(VALUE_LIST_KEY[entry['type'].lower()])
    }
    required = interface.to_json_schema()['required']
    return set(required).issubset({name for name, _, _ in filled}) and all(
        (control.from_name, control.to_name, control.type.lower()) in filled for control in controls
    )


def _validate_ok(item, controls, label_config, min_score, max_results):
    regions = item.get('result')
    if not isinstance(regions, list) or len(regions) > max_results:
        return Outcome(FAILED, 'INVALID_MODEL_OUTPUT')
    kept, scores, kept_scores = [], [], []
    for entry in regions:
        try:
            region = _validate_region(entry, controls, label_config)
        except ValueError as exc:
            return Outcome(FAILED, str(exc))
        region_score = _score(region.get('score'))
        scores.append(region_score)
        if region_score is not None:
            if region_score < min_score:
                continue
            kept_scores.append(region_score)
        kept.append(region)
    if not kept:
        return Outcome(SKIPPED, 'NO_RESULT')
    score = _score(item.get('score'))
    accept_score = min(score, *scores) if score is not None and None not in scores else None
    warnings = item.get('warnings', [])
    unfiltered = (
        len(kept) == len(regions)
        and isinstance(warnings, list)
        and all(warning in ('CONTEXT_IGNORED', 'CLIPPED_GEOMETRY') for warning in warnings)
    )
    return Outcome(
        OK,
        result=tuple(kept),
        score=score if score is not None else min(kept_scores, default=None),
        accept_score=accept_score,
        unfiltered=unfiltered,
    )


def validate(
    payload, *, request_id, task_ids, label_config, controls, model_version, min_score, max_results=DEFAULT_MAX_RESULTS
):
    """Map every requested ``task_id`` to an :class:`Outcome`; request-level faults fail the batch."""
    if payload.get('request_id') != request_id:
        raise UpstreamError('INVALID_MODEL_OUTPUT')
    if payload.get('model_version') != model_version:
        raise UpstreamError('MODEL_REVISION_CHANGED')
    items = payload.get('items')
    if (
        not isinstance(items, list)
        or len(items) != len(task_ids)
        or any(not isinstance(item, dict) or item.get('task_id') != task_id for item, task_id in zip(items, task_ids))
    ):
        return _rejected(task_ids, 'INVALID_MODEL_OUTPUT')
    outcomes = {}
    for task_id, item in zip(task_ids, items):
        status = item.get('status')
        if status == 'ok':
            outcomes[task_id] = _validate_ok(item, controls, label_config, min_score, max_results)
        elif status == 'no_result':
            outcomes[task_id] = Outcome(SKIPPED, 'NO_RESULT')
        elif status == 'error':
            code = str(item.get('error_code') or '')
            outcomes[task_id] = Outcome(FAILED, code if TOKEN.match(code) else 'UPSTREAM_ITEM_ERROR')
        else:
            outcomes[task_id] = Outcome(FAILED, 'INVALID_MODEL_OUTPUT')
    return outcomes
