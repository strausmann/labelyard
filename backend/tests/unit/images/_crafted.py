# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Prepared picture files, built in memory: crowded headers and JPEGs of many scans."""

from __future__ import annotations

import struct
import zlib


def png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png(*before: bytes, after: tuple[bytes, ...] = (), size: tuple[int, int] = (8, 8)) -> bytes:
    """An RGB PNG with the chunks ``before`` and ``after`` its picture data."""
    width, height = size
    ihdr = png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    idat = png_chunk(b"IDAT", zlib.compress(bytes(height * (1 + 3 * width))))
    return b"".join([b"\x89PNG\r\n\x1a\n", ihdr, *before, idat, *after, png_chunk(b"IEND", b"")])


def inflating_chunk(kind: bytes) -> bytes:
    """A compressed profile or text chunk of about 1 KiB that inflates to nearly 1 MiB."""
    packed = zlib.compress(bytes(1024 * 1024 - 64), 9)
    return png_chunk(kind, (b"x\x00\x00" if kind == b"iCCP" else b"\x00\x00") + packed)


def jpeg_segment(marker: int, body: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(body) + 2) + body


def _entropy(bits: str) -> bytes:
    bits += "1" * (-len(bits) % 8)
    return int(bits, 2).to_bytes(len(bits) // 8, "big").replace(b"\xff", b"\xff\x00")


def progressive_jpeg(width: int, height: int, scans: int, *, data: bool = True) -> bytes:
    """A grey progressive JPEG of exactly ``scans`` scans; all but the first are empty.

    ``data=False`` leaves the entropy data out (for a declared size too large to fill).
    """
    blocks = ((width + 7) // 8) * ((height + 7) // 8)
    runs = -(-blocks // 32767)
    out = bytearray(b"\xff\xd8")
    out += jpeg_segment(0xDB, b"\x00" + bytes([1] * 64))
    out += jpeg_segment(0xC2, struct.pack(">BHHB", 8, height, width, 1) + b"\x01\x11\x00")
    out += jpeg_segment(0xC4, b"\x00" + bytes([1] + [0] * 15) + b"\x00")
    out += jpeg_segment(0xC4, b"\x10" + bytes([1] + [0] * 15) + b"\xe0")
    out += jpeg_segment(0xDA, b"\x01\x01\x00\x00\x00\x00") + _entropy("0" * blocks if data else "0")
    one = jpeg_segment(0xDA, b"\x01\x01\x00\x01\x3f\x00")
    one += _entropy(("0" + "1" * 14) * (runs if data else 1))
    out += one * (scans - 1)
    out += b"\xff\xd9"
    return bytes(out)


def hidden_scans_jpeg(width: int, height: int, scans: int) -> bytes:
    """A JPEG whose second and later scans stand inside a reserved segment (``FF 02 FF FF``).

    With a restart interval of one, libjpeg meets ``FF 02`` where it expects a restart marker,
    drops it and searches on: a reader that skips the segment by its length sees one scan.
    """
    runs = -(-((width + 7) // 8) * ((height + 7) // 8) // 32767)
    one = jpeg_segment(0xDA, b"\x01\x01\x00\x01\x3f\x00") + _entropy(("0" + "1" * 14) * runs)
    hidden = jpeg_segment(0xDD, b"\x00\x00") + one * scans
    out = bytearray(b"\xff\xd8")
    out += jpeg_segment(0xDB, b"\x00" + bytes([1] * 64))
    out += jpeg_segment(0xC2, struct.pack(">BHHB", 8, height, width, 1) + b"\x01\x11\x00")
    out += jpeg_segment(0xC4, b"\x00" + bytes([1] + [0] * 15) + b"\x00")
    out += jpeg_segment(0xC4, b"\x10" + bytes([1] + [0] * 15) + b"\xe0")
    out += jpeg_segment(0xDD, b"\x00\x01")
    out += jpeg_segment(0xDA, b"\x01\x01\x00\x00\x00\x00") + _entropy("0")
    out += b"\xff\x02\xff\xff" + hidden.ljust(0xFFFF - 2, b"\x00")
    out += b"\xff\xd9"
    return bytes(out)


def hidden_segments_jpeg(plain: bytes, marker: int = 0xF0) -> bytes:
    """``plain`` with thousands of small APP1 segments inside one segment of ``marker``, which
    Pillow does not skip by its length."""
    inside = jpeg_segment(0xE1, b"x") * 13_000
    return plain[:2] + jpeg_segment(marker, inside) + plain[2:]


def webp_with_chunks(still: bytes, count: int) -> bytes:
    """``still`` (a plain WebP) with ``count`` empty chunks of an unknown kind behind it."""
    body = still[8:] + (b"JUNK" + struct.pack("<I", 0)) * count
    return b"RIFF" + struct.pack("<I", len(body)) + body
