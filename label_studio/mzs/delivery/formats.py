from label_studio_sdk._extensions.label_studio_tools.core.label_config import (
    parse_config,
)
from label_studio_sdk.converter.converter import Converter
from mzs.access.api_base import AccessError

DEFAULT_MEDIA = {
    "JSON": False,
    "CSV": False,
    "YOLO": False,
    "YOLO_WITH_IMAGES": True,
    "ASR_MANIFEST": True,
}


def converter_for(xml, **kwargs):
    return Converter(config=parse_config(xml) if xml else {}, project_dir=None, **kwargs)


def formats_for(xml):
    supported = set(converter_for(xml).supported_formats)
    return [
        dict(
            key=key,
            includes_media=media,
            enabled=key in supported,
            **({} if key in supported else {"reason": "UNSUPPORTED_FORMAT"}),
        )
        for key, media in DEFAULT_MEDIA.items()
    ]


def check_format(xml, key, include_media):
    if key not in DEFAULT_MEDIA or key not in converter_for(xml).supported_formats:
        raise AccessError(
            "UNSUPPORTED_FORMAT",
            "The project template does not support this format.",
            422,
        )
    if include_media is None:
        return DEFAULT_MEDIA[key]
    if key != "ASR_MANIFEST" and include_media != DEFAULT_MEDIA[key]:
        raise AccessError(
            "UNSUPPORTED_FORMAT",
            "This format does not support the requested media mode.",
            422,
        )
    return include_media
