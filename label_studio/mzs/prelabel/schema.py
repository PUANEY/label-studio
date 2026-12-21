"""Label config compilation for prelabeling (architecture §6.3).

The inference request carries only what the XML declares: the output controls the bound model may
fill and the object tags they are attached to. Nothing is inferred from the project or model name.
"""

from dataclasses import dataclass

from label_studio_sdk._extensions.label_studio_tools.core.label_config import parse_config as sdk_parse_config
from mzs.model_registry.compatibility import config_digest
from rest_framework.exceptions import ValidationError

IMAGE_OBJECTS = frozenset({'Image'})
# Result keys Label Studio accepts for region/classification results; anything else is rejected.
RESULT_KEYS = frozenset(
    {'id', 'from_name', 'to_name', 'type', 'value', 'original_width', 'original_height', 'image_rotation', 'score'}
)
VALUE_LIST_KEY = {
    'rectanglelabels': 'rectanglelabels',
    'polygonlabels': 'polygonlabels',
    'choices': 'choices',
}


@dataclass(frozen=True)
class Control:
    from_name: str
    to_name: str
    type: str  # Label Studio tag name, e.g. "RectangleLabels"
    labels: tuple
    object_type: str
    data_key: str  # task.data field holding the media reference


@dataclass(frozen=True)
class LabelSchema:
    config_digest: str
    controls: tuple

    def output_controls(self, control_types):
        """Controls the model declared it can fill, as ``label_schema.output_controls``."""
        wanted = {str(name).lower() for name in control_types or ()}
        return tuple(control for control in self.controls if control.type.lower() in wanted)


def compile_schema(project):
    try:
        parsed = sdk_parse_config(project.label_config)
    except Exception as exc:  # noqa: BLE001 - any parser failure means "no usable schema"
        raise ValidationError({'label_config': 'The label config could not be parsed.'}) from exc
    controls = []
    for name, info in parsed.items():
        inputs = [item for item in info.get('inputs') or [] if isinstance(item, dict)]
        targets = info.get('to_name') or []
        if len(inputs) != 1 or len(targets) != 1 or not isinstance(targets[0], str):
            continue
        controls.append(
            Control(
                from_name=name,
                to_name=targets[0],
                type=info.get('type') or '',
                labels=tuple(info.get('labels') or []),
                object_type=inputs[0].get('type') or '',
                data_key=inputs[0].get('value') or '',
            )
        )
    return LabelSchema(config_digest=config_digest(project.label_config), controls=tuple(controls))


__all__ = ['IMAGE_OBJECTS', 'RESULT_KEYS', 'VALUE_LIST_KEY', 'Control', 'LabelSchema', 'compile_schema']
