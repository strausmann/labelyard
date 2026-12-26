# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Checks of a finished image before it becomes an inbox line (P3 spec 6.3, B45).

The type comes from the bytes, never from a caller's header. An upload is as foreign as a
picture from an integration and meets the same bounds (ADR 0099): the hub's own reader judges
its shape and structure first, and Pillow only gets it without its metadata.
``Image.verify()`` then checks the stream (a JPEG, which ``verify()`` does not check, is
decoded once instead). Pillow's module-wide ``MAX_IMAGE_PIXELS`` stays untouched because other
renders share it.

What is stored are those stripped bytes, never the upload: no place, time or camera reaches the
database, and whoever reads a line later meets only checked bytes. A turned photo keeps its
orientation in an EXIF block of the hub's own.

``check_image`` blocks: call it from a thread, never on the event loop. It decodes one upload
at a time, so parallel uploads do not add up in memory.
"""

from __future__ import annotations

import hashlib
import io
import threading
from dataclasses import dataclass, field

from PIL import Image, UnidentifiedImageError

from app.images.errors import ImageRefused, ImageRefusedReason
from app.images.strip import StrippedPicture, keep_orientation, strip_metadata

MAX_IMAGE_BYTES = 1_048_576
MAX_IMAGE_PIXELS_INBOX = 8_000_000

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_FORMAT_MIME = {"PNG": "image/png", "JPEG": "image/jpeg"}
_ONE_DECODE = threading.Lock()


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
    data: bytes = field(repr=False)
    """The bytes to store: the checked picture without metadata."""


def _sniff(data: bytes) -> str:
    if data.startswith(_PNG_MAGIC):
        return "PNG"
    if data.startswith(_JPEG_MAGIC):
        return "JPEG"
    raise InboxImageError("image_unsupported")


def _checked(data: bytes) -> StrippedPicture:
    try:
        return strip_metadata(data)
    except ImageRefused as exc:
        if exc.reason is ImageRefusedReason.TOO_MANY_PIXELS:
            code = "image_pixels"
        elif exc.reason in (ImageRefusedReason.CROWDED_HEADER, ImageRefusedReason.TOO_MANY_SCANS):
            code = "image_unsupported"
        else:
            code = "image_corrupt"
        raise InboxImageError(code) from None


def check_image(data: bytes, *, max_bytes: int = MAX_IMAGE_BYTES) -> CheckedImage:
    if len(data) > max_bytes:
        raise InboxImageError("image_too_large")
    _sniff(data)  # PNG and JPEG only
    checked = _checked(data)
    header = checked.header
    if header.width * header.height > MAX_IMAGE_PIXELS_INBOX:
        raise InboxImageError("image_pixels")
    try:
        with _ONE_DECODE, Image.open(io.BytesIO(checked.data), formats=(header.kind,)) as decoded:
            if header.kind == "PNG":
                decoded.verify()
            else:
                # verify() checks nothing for JPEG; the pixel count is bounded above, so a
                # full decode is affordable and catches a junk or truncated body now rather
                # than at print time.
                decoded.load()
    except (UnidentifiedImageError, OSError, SyntaxError, EOFError, ValueError):
        raise InboxImageError("image_corrupt") from None
    stored = keep_orientation(checked)
    return CheckedImage(
        mime=_FORMAT_MIME[header.kind],
        width_px=header.width,
        height_px=header.height,
        sha256=hashlib.sha256(stored).hexdigest(),
        size_bytes=len(stored),
        data=stored,
    )
