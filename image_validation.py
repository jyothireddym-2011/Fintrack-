"""Checks on an uploaded photo before anything else touches it (standard library only).

A photo arrives as a data URL ("data:image/jpeg;base64,..."). It must be the type the form allows, small enough, valid
base64, and its first bytes must really be a JPEG or PNG (a text file renamed to .jpg is refused).
"""
import base64, binascii, re

from . import ImageError

MAX_DATA_URL_CHARS = 1024 * 1024                 # about 750 KB of picture; the browser sends a compressed JPEG
FORMATS = {"jpeg": (b"\xff\xd8\xff", "image/jpeg"), "png": (b"\x89PNG\r\n\x1a\n", "image/png")}   # name -> (first bytes, MIME)
_DATA_URL = re.compile(r"^data:image/(jpeg|png);base64,([A-Za-z0-9+/=]+)$")


def _wrong_type_message(allowed):
    return f"The borrower image must be a {' or '.join(n.upper() for n in allowed)} under 1 MB."


def validate(value, allowed=("jpeg", "png")):
    """data URL -> (format name, image bytes). Raises ImageError with a message the person can act on."""
    message = _wrong_type_message(allowed)
    if not isinstance(value, str) or len(value) > MAX_DATA_URL_CHARS:
        raise ImageError(message)
    m = _DATA_URL.match(value)
    if not m or m.group(1) not in allowed:
        raise ImageError(message)
    kind = m.group(1)
    try:
        data = base64.b64decode(m.group(2), validate=True)
    except (binascii.Error, ValueError):
        raise ImageError(message) from None
    if not data.startswith(FORMATS[kind][0]):
        raise ImageError("That file is not a real " + kind.upper() + " image. Use a normal photo.")
    return kind, data


def error_message(value, allowed=("jpeg", "png")):
    """Same check, but returns the message (or None when the photo is fine). Handy for form validators."""
    try:
        validate(value, allowed)
    except ImageError as e:
        return str(e)
    return None
