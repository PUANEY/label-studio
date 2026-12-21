"""Bounded media handling: inline image bytes -> model input tensor.

Only inline ``image/png`` and ``image/jpeg`` bytes are accepted (allowlisted
content types, verified against the actual decoded format). Everything else —
remote URLs, storage references, video/audio/text/PDF/SVG, animated or
multi-frame images — is rejected with a stable code; see the README section
"Unsupported flows". Every decode is bounded by ``max_image_bytes`` (encoded
bytes) and ``max_pixels`` (decompression-bomb guard).
"""

from __future__ import annotations

import io
import warnings
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

from .errors import ITEM_INPUT_TOO_LARGE, ITEM_INVALID_MEDIA, ITEM_UNSUPPORTED_MEDIA, ItemError

FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG"}


@dataclass(frozen=True)
class DecodedImage:
    width: int  # displayed (EXIF-transposed) size, used for original_width/original_height
    height: int
    content_type: str
    tensor: np.ndarray  # float32 [1, 3, H, W] in [0, 1], RGB


def configure_pillow(max_pixels: int) -> None:
    """Install the decompression-bomb guard once at start-up."""
    Image.MAX_IMAGE_PIXELS = max_pixels
    # Treat Pillow's "image exceeds N pixels" warning as an error so the limit is exact.
    warnings.filterwarnings("error", category=Image.DecompressionBombWarning)


def decode_inline_image(
    data: bytes,
    content_type: str,
    *,
    allowed_content_types: tuple[str, ...],
    max_image_bytes: int,
    input_size: tuple[int, int],
) -> DecodedImage:
    if len(data) > max_image_bytes:
        raise ItemError(ITEM_INPUT_TOO_LARGE, f"image is {len(data)} bytes; the limit is {max_image_bytes} bytes")
    normalized = content_type.strip().lower()
    if normalized not in allowed_content_types or normalized not in FORMATS:
        supported = ", ".join(allowed_content_types)
        raise ItemError(ITEM_UNSUPPORTED_MEDIA, f"content type {content_type!r} is not allowlisted; supported: {supported}")
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format != FORMATS[normalized]:
                raise ItemError(
                    ITEM_INVALID_MEDIA,
                    f"declared {normalized} but the bytes decode as {img.format or 'an unknown format'}",
                )
            if getattr(img, "is_animated", False):
                raise ItemError(ITEM_UNSUPPORTED_MEDIA, "animated or multi-frame images are not supported; send a single frame")
            img.load()  # force full decode so truncated files fail here
            transposed = ImageOps.exif_transpose(img)
            rgb = transposed.convert("RGB")
            width, height = rgb.size
            resized = rgb.resize((input_size[1], input_size[0]), Image.Resampling.BILINEAR)
            array = np.asarray(resized, dtype=np.float32) / 255.0
    except ItemError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ItemError(ITEM_INPUT_TOO_LARGE, f"image exceeds the pixel limit: {exc}") from exc
    except (OSError, ValueError, SyntaxError) as exc:  # UnidentifiedImageError subclasses OSError
        raise ItemError(ITEM_INVALID_MEDIA, f"image could not be decoded: {exc}") from exc
    tensor = np.ascontiguousarray(array.transpose(2, 0, 1)[None, ...], dtype=np.float32)
    return DecodedImage(width=width, height=height, content_type=normalized, tensor=tensor)
