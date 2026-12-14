# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Checks of a finished image before it becomes an inbox line (P3 spec 6.3, B45).

The type comes from the bytes, never from a caller's header. The pixel count comes from the
image header, before any decode; ``Image.verify()`` then checks the stream (a JPEG, which
``verify()`` does not check, is decoded once instead). Pillow's
module-wide ``MAX_IMAGE_PIXELS`` stays untouched because other renders share it.
"""

from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass

from PIL import Image, UnidentifiedImageError

MAX_IMAGE_BYTES = 1_048_576
MAX_IMAGE_PIXELS_INBOX = 8_000_000

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_FORMAT_MIME = {"PNG": "image/png", "JPEG": "image/jpeg"}


class InboxImageError(Exception):
    """An image the inbox refuses; ``code`` is one of the four codes below."""

    CODES = ("image_too_large", "image_pixels", "image_unsupported", "image_corrupt")

    def __init__(self, code: str) -> None:
        assert code in self.CODES
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class CheckedImage:
    mime: str
    width_px: int
    height_px: int
    sha256: str
    size_bytes: int


def _sniff(data: bytes) -> str:
    if data.startswith(_PNG_MAGIC):
        return "PNG"
    if data.startswith(_JPEG_MAGIC):
        return "JPEG"
    raise InboxImageError("image_unsupported")


def check_image(data: bytes, *, max_bytes: int = MAX_IMAGE_BYTES) -> CheckedImage:
    if len(data) > max_bytes:
        raise InboxImageError("image_too_large")
    expected = _sniff(data)
    try:
        with warnings.catch_warnings():
            # Between one and two times Pillow's limit it only warns; the header check below
            # is the control, so the warning carries nothing.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            probe = Image.open(io.BytesIO(data))  # reads the header only
            width, height = probe.size
            if probe.format != expected:
                raise InboxImageError("image_corrupt")
            if width * height > MAX_IMAGE_PIXELS_INBOX:
                raise InboxImageError("image_pixels")
            probe.verify()
            if expected == "JPEG":
                # verify() checks nothing for JPEG; the pixel count is bounded above, so a
                # full decode is affordable and catches a junk or truncated body now rather
                # than at print time.
                with Image.open(io.BytesIO(data)) as full:
                    full.load()
    except Image.DecompressionBombError:
        raise InboxImageError("image_pixels") from None
    except InboxImageError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, EOFError, ValueError):
        raise InboxImageError("image_corrupt") from None
    return CheckedImage(
        mime=_FORMAT_MIME[expected],
        width_px=width,
        height_px=height,
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
    )
