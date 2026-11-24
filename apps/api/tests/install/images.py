"""Real test photos, each a colour drawn from its tag and carrying what a phone writes: a GPS position and an
orientation of 6 (turned a quarter), both of which the server must not keep."""

import hashlib
import io

from PIL import ExifTags, Image

from rada.install.images import without_metadata

WIDE = (16, 8)


def phone_exif() -> Image.Exif:
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6
    exif[ExifTags.IFD.GPSInfo] = {ExifTags.GPS.GPSLatitudeRef: "S", ExifTags.GPS.GPSLatitude: (1.0, 17.0, 0.0)}
    return exif


def photo(tag: bytes, fmt: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", WIDE, tuple(hashlib.sha256(tag).digest()[:3])).save(out, fmt, exif=phone_exif())
    return out.getvalue()


def jpeg(tag: bytes) -> bytes:
    return photo(tag, "JPEG")


def png(tag: bytes) -> bytes:
    return photo(tag, "PNG")


def noisy(fmt: str) -> bytes:
    """A photo whose pixels do not compress, so most of its file is image data that a cut can fall in."""
    out = io.BytesIO()
    Image.effect_noise((64, 64), 64).convert("RGB").save(out, fmt)
    return out.getvalue()


def kept(image: bytes) -> bytes:
    """What the server stores for `image`."""
    return without_metadata(image, "image/png" if image.startswith(b"\x89PNG") else "image/jpeg")
