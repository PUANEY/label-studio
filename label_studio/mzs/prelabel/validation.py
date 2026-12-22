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

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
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
    # Label Studio's result schema uses lower-case control types (e.g. "choices").
    # Models may echo the XML tag casing ("Choices"); normalize before persistence so
    # the labeling UI can match the result type against its MST union.
    normalized = dict(entry)
    normalized['type'] = key[2]
    return normalized


_VISIBILITY = {'visiblewhen', 'whentagname', 'whenchoicevalue', 'whenlabelvalue', 'whenrole'}


@lru_cache(maxsize=32)
def _template(label_config):
    """Return the actual XML attributes, including those omitted by the SDK's JSON schema."""
    root = ElementTree.fromstring(label_config, forbid_dtd=True)
    parents = {child: parent for parent in root.iter() for child in parent}
    return tuple(
        (
            node.tag,
            {key.lower(): value for key, value in node.attrib.items()},
            any(key.lower() in _VISIBILITY for parent in _ancestors(node, parents) for key in parent.attrib),
        )
        for node in root.iter()
    )


def _ancestors(node, parents):
    while node in parents:
        node = parents[node]
        yield node


def _applicable(attrs, area):
    # Required.js checks the region's labeling tag only in region-selected mode, but checks
    # whenLabelValue independently. AreaMixin.hasLabel prefers an exact match, then splits commas.
    if attrs.get('visiblewhen') == 'region-selected' and attrs.get('whentagname'):
        if area['from_name'] != attrs['whentagname']:
            return False
    condition = attrs.get('whenlabelvalue')
    labels = area['value'][VALUE_LIST_KEY[area['type'].lower()]]
    return not condition or condition in labels or any(label in labels for label in condition.split(','))


def complete_annotation(result, controls, label_config):
    """Require complete editor results within the supported single-image inference contract."""
    if not _interface(label_config).validate_annotation({'result': list(result)}):
        return False
    mapped = {control.from_name: control for control in controls}
    try:
        template = _template(label_config)
    except (ElementTree.ParseError, DefusedXmlException):
        return False
    tags = {attrs['name']: attrs for _, attrs, _ in template if 'name' in attrs}
    if any('valuelist' in tags.get(control.to_name, {}) for control in controls):
        # Multi-item images need all inputs and item_index in the result. The current wire
        # contract has neither, so even apparently complete results can only be predictions.
        return False

    filled, areas = {}, {}
    for entry in result:
        name, entry_type, region_id = entry['from_name'], entry['type'].lower(), entry['id']
        if not isinstance(region_id, str) or not region_id:
            return False
        if region_id in filled.setdefault(name, {}):
            return False
        values = entry['value'].get(VALUE_LIST_KEY[entry_type])
        filled[name][region_id] = bool(values)
        if entry_type != 'choices':
            if region_id in areas or not values:
                return False
            areas[region_id] = entry

    global_ids = set()
    for tag, attrs, conditional_parent in template:
        name = attrs.get('name')
        required = attrs.get('required', 'false').lower() != 'false'
        if not required and name not in mapped:
            continue
        control = mapped.get(name)
        if control is None or tag.lower() != control.type.lower():
            return False
        per_region = attrs.get('perregion', 'false').lower()
        # Editor-state conditions and per-item indices cannot be reconstructed from this payload.
        if (
            per_region not in ('true', 'false')
            or attrs.get('peritem', 'false').lower() != 'false'
            or conditional_parent
        ):
            return False
        values = filled.get(name, {})
        if per_region == 'true':
            if tag != 'Choices' or attrs.get('visiblewhen', '') not in ('', 'region-selected'):
                return False
            if 'whenchoicevalue' in attrs or 'whenrole' in attrs:
                return False
            applicable = {
                region_id
                for region_id, area in areas.items()
                if area['to_name'] == control.to_name and _applicable(attrs, area)
            }
            for region_id in values:
                if region_id not in areas or areas[region_id]['to_name'] != control.to_name:
                    return False
            if not all(values.get(region_id) for region_id in applicable):
                return False
        else:
            if _VISIBILITY.intersection(attrs) or not any(values.values()):
                return False
            if tag == 'Choices':
                if len(values) != 1 or areas.keys() & values.keys() or global_ids.intersection(values):
                    return False
                global_ids.update(values)
    return True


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
