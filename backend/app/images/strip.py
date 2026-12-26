# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Give Pillow the picture without its metadata, and read the one number it held (ADR 0099).

Pillow parses metadata on its own, in Python and without a useful bound: opening a JPEG reads
its EXIF directory (to find a resolution) and its multi-picture index, opening a PNG inflates
profiles and text, and turning a picture by ``ImageOps.exif_transpose`` rewrites the whole
EXIF block (30 s and 600 MiB for one of 4.9 MB). So a foreign file is rebuilt from the parts
that make its pixels, and the orientation is read here: tag 0x0112 of the first directory,
nothing else. EXIF, XMP, ICC profiles and comments never reach Pillow.

``strip_metadata`` is the one way in: it reads the header before and after.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from typing import Literal

from app.images.errors import ImageRefused, ImageRefusedReason
from app.images.headers import (
    PictureHeader,
    jpeg_header_segments,
    jpeg_later_segments,
    png_chunks,
    read_header,
    webp_chunks,
)

MAX_EXIF_ENTRIES = 512
"""Cameras write a dozen or two entries into the first directory."""

_EXIF_PREFIX = b"Exif\x00\x00"
_ORIENTATION = 0x0112
_SHORT, _LONG = 3, 4

_PNG_KEPT = (b"IHDR", b"PLTE", b"tRNS", b"IDAT")
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"
_WEBP_KEPT = (b"VP8X", b"VP8 ", b"VP8L", b"ALPH", b"ANIM")
_WEBP_FRAME_KEPT = (b"VP8 ", b"VP8L", b"ALPH")
_WEBP_METADATA_FLAGS = 0x20 | 0x08 | 0x04  # ICC, EXIF, XMP
# The two application segments libjpeg takes the colour space from,
# with how many bytes it reads of them: a JFIF thumbnail or anything else behind is not kept.
_JPEG_KEPT_APP = {0xE0: (b"JFIF\x00", 14), 0xEE: (b"Adobe", 12)}
_JFIF_THUMBNAIL_AT = 12  # its width and height, one byte each


def exif_orientation(block: bytes) -> int:
    """The orientation (1..8) an EXIF block states; 1 for anything else than a plain answer.

    Reads the TIFF header and at most ``MAX_EXIF_ENTRIES`` entries of the first directory.
    No pointer to a further directory or to a value is followed, and nothing is refused.
    """
    if block.startswith(_EXIF_PREFIX):
        block = block[len(_EXIF_PREFIX) :]
    order: Literal["little", "big"]
    if block[:4] == b"II*\x00":
        order = "little"
    elif block[:4] == b"MM\x00*":
        order = "big"
    else:
        return 1
    directory = int.from_bytes(block[4:8], order)
    if directory < 8 or directory + 2 > len(block):
        return 1
    count = int.from_bytes(block[directory : directory + 2], order)
    for index in range(min(count, MAX_EXIF_ENTRIES)):
        entry = block[directory + 2 + 12 * index : directory + 14 + 12 * index]
        if len(entry) < 12:
            break
        if int.from_bytes(entry[:2], order) != _ORIENTATION:
            continue
        kind = int.from_bytes(entry[2:4], order)
        if kind not in (_SHORT, _LONG) or int.from_bytes(entry[4:8], order) != 1:
            break
        value = int.from_bytes(entry[8 : 10 if kind == _SHORT else 12], order)
        return value if 1 <= value <= 8 else 1
    return 1


@dataclass(frozen=True)
class StrippedPicture:
    header: PictureHeader
    data: bytes
    orientation: int


def strip_metadata(data: bytes) -> StrippedPicture:
    """``data`` without metadata, checked, and the orientation its EXIF block stated.

    What is returned is what was checked: ``read_header`` reads the rebuilt bytes again, and a
    result it refuses, or of another type or size than the upload, is refused. Hand
    ``data`` of the result straight to Pillow.
    """
    header = read_header(data)
    bare, orientation = _rebuild(data, header.kind)
    if read_header(bare) != header:
        raise ImageRefused(ImageRefusedReason.DECODE_FAILED)
    return StrippedPicture(header, bare, orientation)


def _rebuild(data: bytes, kind: Literal["JPEG", "PNG", "WEBP"]) -> tuple[bytes, int]:
    if kind == "JPEG":
        return _jpeg(data)
    if kind == "PNG":
        return _png(data)
    return _webp(data)


def _jpeg_segment(data: bytes, marker: int, position: int, end: int) -> bytes:
    """One segment as a whole part (``0xFF``, the marker, then its length and body), or nothing
    for one that is not kept."""
    if marker == 0xFE:  # a comment
        return b""
    if not 0xE0 <= marker <= 0xEF:
        return bytes((0xFF, marker)) + data[position:end]
    name, length = _JPEG_KEPT_APP.get(marker, (b"", 0))
    body = data[position + 2 : end][:length]
    if not length or len(body) < length or not body.startswith(name):
        return b""
    if marker == 0xE0:
        body = body[:_JFIF_THUMBNAIL_AT] + b"\x00\x00"
    return bytes((0xFF, marker)) + (length + 2).to_bytes(2, "big") + body


def _jpeg(data: bytes) -> tuple[bytes, int]:
    # Nothing is copied that is not a whole segment or scan data: a padding byte left over
    # beside a removed segment would form a marker with what follows it.
    parts = [b"\xff\xd8"]
    exif: bytes | None = None
    for marker, position, end in jpeg_header_segments(data):
        if marker == 0xE1 and exif is None and data.startswith(_EXIF_PREFIX, position + 2, end):
            exif = data[position + 2 : end]
        parts.append(_jpeg_segment(data, marker, position, end))
        if marker == 0xDA:
            parts.extend(_jpeg_scan_parts(data, end))
            break
    return b"".join(parts), exif_orientation(exif or b"")


def _jpeg_scan_parts(data: bytes, position: int) -> list[bytes]:
    """The scans up to the end of this picture, without application segments and comments.

    Scan data is copied only from the end of a scan header up to the ``0xFF`` that starts the
    next marker; in it ``0xFF`` is followed by ``0x00`` or a restart, so ones at its end are
    padding. What stands between other segments is not copied at all. Whatever is behind the
    picture (a second one, a video) has metadata of its own and is left out.
    """
    parts: list[bytes] = []
    in_scan = True
    for marker, start, end in jpeg_later_segments(data, position):
        if in_scan:
            parts.append(data[position:start].rstrip(b"\xff"))
        if marker == 0xD9:
            parts.append(b"\xff\xd9")
            return parts
        parts.append(_jpeg_segment(data, marker, start + 2, end))
        in_scan = marker == 0xDA
        position = end
    if in_scan:  # no end marker: as broken as it arrived
        parts.append(data[position:].rstrip(b"\xff"))
    return parts


def _png(data: bytes) -> tuple[bytes, int]:
    parts = [data[:8]]
    exif: bytes | None = None
    for kind, start, end in png_chunks(data):
        if kind == b"IEND":
            parts.append(_PNG_END)  # whatever stood inside it is no part of the picture
        elif kind in _PNG_KEPT:
            parts.append(data[start:end])
        elif kind == b"eXIf" and exif is None:
            exif = data[start + 8 : end - 4]
    return b"".join(parts), exif_orientation(exif or b"")


def _webp_chunk(data: bytes, body: int, length: int) -> bytes:
    """One chunk as a whole part, padded with a zero of its own."""
    return data[body - 8 : body + length] + b"\x00" * (length & 1)


def _webp_frame(data: bytes, body: int, length: int) -> bytes:
    """An animation frame of its header and picture chunks only: libwebp reads any other
    chunk inside a frame, a further frame too, as a chunk of the file."""
    inner = [data[body : body + 16]]
    for kind, start, size in webp_chunks(data, body + 16, body + length):
        if kind in _WEBP_FRAME_KEPT:
            inner.append(_webp_chunk(data, start, size))
    frame = b"".join(inner)
    return b"ANMF" + len(frame).to_bytes(4, "little") + frame


def _webp(data: bytes) -> tuple[bytes, int]:
    parts = [b"WEBP"]
    exif: bytes | None = None
    for kind, body, length in webp_chunks(data, 12, 8 + int.from_bytes(data[4:8], "little")):
        if kind == b"EXIF" and exif is None:
            exif = data[body : body + length]
        if kind == b"ANMF":
            parts.append(_webp_frame(data, body, length))
        elif kind in _WEBP_KEPT:
            chunk = bytearray(_webp_chunk(data, body, length))
            if kind == b"VP8X":
                chunk[8] &= ~_WEBP_METADATA_FLAGS & 0xFF
            parts.append(bytes(chunk))
    riff = b"".join(parts)
    return b"RIFF" + len(riff).to_bytes(4, "little") + riff, exif_orientation(exif or b"")


def keep_orientation(picture: StrippedPicture) -> bytes:
    """A stripped picture with an EXIF block of the hub's own that states the orientation and
    nothing else, for a JPEG or PNG that is stored and shown again as it is. Checked like the
    stripped bytes."""
    bare, orientation = picture.data, picture.orientation
    if orientation == 1:
        return bare
    block = b"MM\x00*\x00\x00\x00\x08\x00\x01\x01\x12\x00\x03\x00\x00\x00\x01"
    block += orientation.to_bytes(2, "big") + bytes(6)
    if picture.header.kind == "PNG":
        chunk = b"eXIf" + block
        entry = len(block).to_bytes(4, "big") + chunk + zlib.crc32(chunk).to_bytes(4, "big")
        at = 8 + 25  # behind the signature and IHDR
    else:
        body = _EXIF_PREFIX + block
        entry = b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body
        # JFIF wants its own segment first.
        at = 4 + int.from_bytes(bare[4:6], "big") if bare[2:4] == b"\xff\xe0" else 2
    stored = bare[:at] + entry + bare[at:]
    if read_header(stored) != picture.header:
        raise ImageRefused(ImageRefusedReason.DECODE_FAILED)
    return stored
