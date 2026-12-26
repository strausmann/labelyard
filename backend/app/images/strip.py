# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Give Pillow the picture without its metadata, and read the one number it held (ADR 0099).

Pillow parses metadata on its own, in Python and without a useful bound: opening a JPEG reads
its EXIF directory (to find a resolution) and its multi-picture index, opening a PNG inflates
profiles and text, and turning a picture by ``ImageOps.exif_transpose`` rewrites the whole
EXIF block (30 s and 600 MiB for one of 4.9 MB). So a foreign file is rebuilt from the parts
that make its pixels, and the orientation is read here: tag 0x0112 of the first directory,
nothing else. EXIF, XMP, ICC profiles and comments never reach Pillow.

``strip_metadata`` expects bytes that ``read_header`` accepted.
"""

from __future__ import annotations

from typing import Literal

from app.images.headers import (
    jpeg_header_segments,
    jpeg_later_segments,
    png_chunks,
    webp_chunks,
)

MAX_EXIF_ENTRIES = 512
"""Cameras write a dozen or two entries into the first directory."""

_EXIF_PREFIX = b"Exif\x00\x00"
_ORIENTATION = 0x0112
_SHORT, _LONG = 3, 4

_PNG_KEPT = (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND")
_WEBP_KEPT = (b"VP8X", b"VP8 ", b"VP8L", b"ALPH", b"ANIM", b"ANMF")
_WEBP_METADATA_FLAGS = 0x20 | 0x08 | 0x04  # ICC, EXIF, XMP
# The two application segments libjpeg takes the colour space from.
_JPEG_KEPT_APP = {0xE0: b"JFIF", 0xEE: b"Adobe"}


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


def strip_metadata(data: bytes, kind: Literal["JPEG", "PNG", "WEBP"]) -> tuple[bytes, int]:
    """``data`` without metadata, and the orientation its EXIF block stated."""
    if kind == "JPEG":
        return _jpeg(data)
    if kind == "PNG":
        return _png(data)
    return _webp(data)


def _jpeg(data: bytes) -> tuple[bytes, int]:
    parts = [data[:2]]
    exif: bytes | None = None
    for marker, position, end in jpeg_header_segments(data):
        if marker == 0xDA:
            parts.append(data[position - 2 : end])
            parts.extend(_jpeg_scan_parts(data, end))
            break
        if marker == 0xE1 and exif is None and data.startswith(_EXIF_PREFIX, position + 2, end):
            exif = data[position + 2 : end]
        if 0xE0 <= marker <= 0xEF:
            name = _JPEG_KEPT_APP.get(marker)
            if name is None or not data.startswith(name, position + 2, end):
                continue
        if marker != 0xFE:  # a comment
            parts.append(data[position - 2 : end])
    return b"".join(parts), exif_orientation(exif or b"")


def _jpeg_scan_parts(data: bytes, position: int) -> list[bytes]:
    """The scans up to the end of this picture, without application segments and comments
    between them. Whatever stands behind (a second picture, a video) has metadata of its own
    and is left out."""
    parts: list[bytes] = []
    for marker, start, end in jpeg_later_segments(data, position):
        if marker == 0xD9:
            parts.append(data[position:end])
            return parts
        if 0xE0 <= marker <= 0xEF or marker == 0xFE:
            parts.append(data[position:start])
            position = end
    parts.append(data[position:])  # no end marker: as broken as it arrived
    return parts


def _png(data: bytes) -> tuple[bytes, int]:
    parts = [data[:8]]
    exif: bytes | None = None
    for kind, start, end in png_chunks(data):
        if kind in _PNG_KEPT:
            parts.append(data[start:end])
        elif kind == b"eXIf" and exif is None:
            exif = data[start + 8 : end - 4]
    return b"".join(parts), exif_orientation(exif or b"")


def _webp(data: bytes) -> tuple[bytes, int]:
    parts = [b"WEBP"]
    exif: bytes | None = None
    for kind, body, length in webp_chunks(data, 12, 8 + int.from_bytes(data[4:8], "little")):
        if kind == b"EXIF" and exif is None:
            exif = data[body : body + length]
        if kind not in _WEBP_KEPT:
            continue
        chunk = bytearray(data[body - 8 : body + length])
        if kind == b"VP8X":
            chunk[8] &= ~_WEBP_METADATA_FLAGS & 0xFF
        parts.append(bytes(chunk) + b"\x00" * (length & 1))
    riff = b"".join(parts)
    return b"RIFF" + len(riff).to_bytes(4, "little") + riff, exif_orientation(exif or b"")
