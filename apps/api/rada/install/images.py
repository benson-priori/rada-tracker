"""A photo kept as its pixels alone. A phone writes where and with what a picture was taken into the file (EXIF GPS,
the camera's serial, XMP, comments, PNG text chunks); the office needs only the picture, so the image is decoded and
encoded afresh from a new image that carries none of the original's metadata, colour profile included. The
orientation tag is applied to the pixels first, so the picture still stands the right way up without it. The same
file always encodes to the same bytes, so a retried upload keeps its digest.

A file of a few kilobytes can declare a billion pixels, so the size the header declares is checked against
`MAX_PIXELS` before any pixel is decoded, and the whole image is then decoded: a file cut short is refused, never
padded out (Pillow's `LOAD_TRUNCATED_IMAGES` stays off). A JPEG over the cap, as a phone set to 50 or 108 megapixels
shoots, is decoded at a half, a quarter or an eighth of each side, which its decoder does without ever holding the
full size, and kept at that size; only an image no such scale brings under the cap is refused, as `TooManyPixels`."""

import io

from PIL import Image, ImageOps

FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG"}
ENCODING: dict[str, dict[str, int]] = {"image/jpeg": {"quality": 90}, "image/png": {"compress_level": 6}}
MAX_PIXELS = 25_000_000
"""Twice a phone camera's usual 12 megapixels; Pillow holds 4 bytes a pixel, so one decode stays near 100 MB a copy."""


SCALES = (2, 4, 8)
"""The fractions of each side a JPEG decoder can decode at."""


class UnreadableImage(Exception):
    """The bytes carry a JPEG or PNG signature but do not decode as one."""


class TooManyPixels(Exception):
    """The image declares more than `MAX_PIXELS`, and no scale its decoder offers brings it under."""


def _within_cap(image: Image.Image) -> None:
    """Sets a JPEG over the cap to decode at the smallest reduction that fits; refuses what nothing fits."""
    width, height = image.size
    if width * height <= MAX_PIXELS:
        return
    scale = next((s for s in SCALES if (width // s) * (height // s) <= MAX_PIXELS), None)
    if image.format == "JPEG" and scale is not None:
        image.draft(image.mode, (max(1, width // scale), max(1, height // scale)))
    if image.width * image.height > MAX_PIXELS:
        raise TooManyPixels(f"{width}x{height} is over {MAX_PIXELS} pixels")


def without_metadata(data: bytes, content_type: str) -> bytes:
    try:
        with Image.open(io.BytesIO(data), formats=[FORMATS[content_type]]) as image:
            _within_cap(image)
            image.load()
            ImageOps.exif_transpose(image, in_place=True)
            mode = "RGBA" if content_type == "image/png" and image.has_transparency_data else "RGB"
            fresh = Image.new(mode, image.size)
            fresh.paste(image if image.mode == mode else image.convert(mode))
    except TooManyPixels:
        raise
    except Image.DecompressionBombError as e:
        raise TooManyPixels(str(e)) from e
    except Exception as e:
        raise UnreadableImage(type(e).__name__) from e
    out = io.BytesIO()
    fresh.save(out, FORMATS[content_type], **ENCODING[content_type])
    return out.getvalue()
