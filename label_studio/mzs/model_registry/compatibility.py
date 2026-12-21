"""Capability and label-mapping analysis for B4 compatibility checks.

Compatibility is derived from the project label config (input modality + control type + bound
object + label set + interaction mode) and from what the inference service reported. Project
names, model names and free translation are never used to infer a match.
"""

import hashlib
import os
import re

from core.label_config import parse_config, validate_label_config
from django.conf import settings
from rest_framework import serializers

MODALITY_BY_OBJECT_TAG = {
    'Image': 'image',
    'Text': 'text',
    'Paragraphs': 'text',
    'HyperText': 'text',
    'List': 'text',
    'Audio': 'audio',
    'Video': 'video',
    'TimeSeries': 'timeseries',
}

BLOCKING_ISSUES = frozenset(
    {
        'CAPABILITIES_UNKNOWN',
        'UNSUPPORTED_CONTROL_TYPE',
        'UNSUPPORTED_MODALITY',
        'AMBIGUOUS_CONTROL',
        'MODE_UNSUPPORTED',
        'INVALID_LABEL_MAP',
        'MODEL_UNAVAILABLE',
        'AMBIGUOUS_LABEL',
        'UNMAPPED_LABEL',
        'LABEL_CLASSES_UNKNOWN',
    }
)


def config_digest(label_config):
    """Stable digest of the exact label config text a binding was validated against."""
    return hashlib.sha256(label_config.encode('utf-8')).hexdigest()


def describe_config(label_config):
    """Return the controls, modalities and labels of a label config plus its digest."""
    try:
        validate_label_config(label_config)
        parsed = parse_config(label_config)
    except serializers.ValidationError:
        raise
    except Exception as exc:  # noqa: BLE001 - any parser failure is an invalid config for this API
        raise serializers.ValidationError({'label_config': 'The label config could not be parsed.'}) from exc
    controls = []
    for name, info in parsed.items():
        inputs = info.get('inputs') or []
        modalities = sorted(
            {MODALITY_BY_OBJECT_TAG.get(item.get('type'), 'unknown') for item in inputs if isinstance(item, dict)}
        )
        controls.append(
            {
                'name': name,
                'type': info.get('type') or '',
                'to_name': list(info.get('to_name') or []),
                'modalities': modalities,
                'labels': list(info.get('labels') or []),
            }
        )
    return {'config_revision': config_digest(label_config), 'controls': controls}


def capabilities_from_config(label_config):
    """Capabilities an LS-compatible service implies through the label config it returns from /setup."""
    try:
        described = describe_config(label_config)
    except Exception:  # noqa: BLE001 - an unusable setup payload simply means unknown capabilities
        return None
    control_types, modalities = [], []
    for control in described['controls']:
        if control['type'] and control['type'] not in control_types:
            control_types.append(control['type'])
        for modality in control['modalities']:
            if modality != 'unknown' and modality not in modalities:
                modalities.append(modality)
    return {'modalities': modalities, 'control_types': control_types, 'modes': ['batch']}


def normalize(text):
    return re.sub(r'[\s_\-]+', '', text.strip()).casefold()


def alias_table():
    """Operator-controlled bilingual alias table: ``{alias: canonical model class}``."""
    value = getattr(settings, 'MZS_MODEL_LABEL_ALIASES', None)
    if value is None:
        raw = os.environ.get('MZS_MODEL_LABEL_ALIASES')
        value = {} if not raw else _load_aliases(raw)
    if not isinstance(value, dict):
        return {}
    return {str(key): str(item) for key, item in value.items() if isinstance(key, str) and isinstance(item, str)}


def _load_aliases(raw):
    import json

    try:
        value = json.loads(raw)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def alias_keys(model_class, aliases):
    """Normalized keys a model class may match: itself plus every alias/canonical naming it.

    The table is read in **both** directions — an entry whose alias names the class contributes its
    canonical, and an entry whose canonical names the class contributes its alias — and only one hop,
    so a chain never widens a match beyond the entries that literally name the class. Entries that
    disagree about the same class widen the candidate set instead of picking a winner; the caller
    reports more than one candidate as ambiguity and never proposes it.
    """
    target = normalize(model_class)
    keys = {target}
    for alias, canonical in aliases.items():
        left, right = normalize(alias), normalize(canonical)
        if not left or not right:
            continue
        if target in (left, right):
            keys.update((left, right))
    return keys


def propose_label_map(model_classes, project_labels):
    """Exact and controlled-alias matching only. Ambiguous and unknown classes are reported."""
    index = {}
    for label in project_labels:
        index.setdefault(normalize(label), []).append(label)
    aliases = alias_table()
    proposal, ambiguous, unmapped = {}, [], []
    for model_class in model_classes:
        keys = alias_keys(model_class, aliases)
        candidates = []
        for key in keys:
            for label in index.get(key, []):
                if label not in candidates:
                    candidates.append(label)
        if len(candidates) == 1:
            proposal[model_class] = candidates[0]
        elif len(candidates) > 1:
            ambiguous.append(model_class)
        else:
            unmapped.append(model_class)
    return proposal, ambiguous, unmapped


def _issue(code, message):
    return {'code': code, 'message': message}


def evaluate(*, capabilities, model_classes, described, label_map=None, required_modes=()):
    """Compare stored model capabilities with a described label config."""
    issues = []
    capabilities = capabilities if isinstance(capabilities, dict) else {}
    modalities = {str(item).lower() for item in capabilities.get('modalities') or []}
    control_types = {str(item).lower() for item in capabilities.get('control_types') or []}
    modes = [str(item) for item in capabilities.get('modes') or []]
    classes = [str(item) for item in model_classes or []]
    proposal = {}

    if not modalities or not control_types:
        issues.append(_issue('CAPABILITIES_UNKNOWN', 'The model capabilities have not been observed yet.'))
        return {'compatible': False, 'issues': issues, 'proposed_label_map': proposal}

    controls = described['controls']
    type_matches = [control for control in controls if control['type'].lower() in control_types]
    if not type_matches:
        issues.append(
            _issue('UNSUPPORTED_CONTROL_TYPE', 'The project uses no control type this model can fill.')
        )
    else:
        modality_matches = [
            control for control in type_matches if set(control['modalities']) & modalities
        ]
        if not modality_matches:
            issues.append(
                _issue('UNSUPPORTED_MODALITY', 'The project input modality is not supported by this model.')
            )
        elif len(modality_matches) > 1:
            names = ', '.join(sorted(control['name'] for control in modality_matches))
            issues.append(
                _issue('AMBIGUOUS_CONTROL', f'More than one control matches this model: {names}.')
            )
        else:
            target = modality_matches[0]
            if classes:
                proposal, ambiguous, unmapped = propose_label_map(classes, target['labels'])
                if ambiguous:
                    issues.append(
                        _issue(
                            'AMBIGUOUS_LABEL',
                            'Ambiguous model classes need an explicit mapping: ' + ', '.join(sorted(ambiguous)) + '.',
                        )
                    )
                if unmapped:
                    issues.append(
                        _issue(
                            'UNMAPPED_LABEL',
                            'Model classes without a matching project label: ' + ', '.join(sorted(unmapped)) + '.',
                        )
                    )
            else:
                issues.append(
                    _issue('LABEL_CLASSES_UNKNOWN', 'The model classes are unknown; an explicit label map is required.')
                )
            if label_map is not None:
                # The proposal is deliberately not adopted when ambiguous or incomplete; an
                # explicit, validated operator map is the only way to resolve those classes.
                issues = [
                    issue for issue in issues if issue['code'] not in {'AMBIGUOUS_LABEL', 'UNMAPPED_LABEL'}
                ]
                issues.extend(_label_map_issues(label_map, classes, target['labels']))

    for mode in required_modes:
        if mode not in modes:
            issues.append(_issue('MODE_UNSUPPORTED', f'The model does not support the {mode} mode.'))

    compatible = not any(issue['code'] in BLOCKING_ISSUES for issue in issues)
    return {'compatible': compatible, 'issues': issues, 'proposed_label_map': proposal}


def _label_map_issues(label_map, model_classes, project_labels):
    if not isinstance(label_map, dict):
        return [_issue('INVALID_LABEL_MAP', 'The label map must be an object.')]
    issues = []
    unknown_classes = sorted({key for key in label_map if model_classes and key not in model_classes})
    if unknown_classes:
        issues.append(
            _issue('INVALID_LABEL_MAP', 'Unknown model classes in the label map: ' + ', '.join(unknown_classes) + '.')
        )
    unknown_labels = sorted({str(value) for value in label_map.values() if value not in project_labels})
    if unknown_labels:
        issues.append(
            _issue('INVALID_LABEL_MAP', 'Unknown project labels in the label map: ' + ', '.join(unknown_labels) + '.')
        )
    return issues
