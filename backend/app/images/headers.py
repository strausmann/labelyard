# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Read a fetched picture's type and pixel size from its bytes, without Pillow (ADR 0099).

This runs before anything else looks at the file, also on the event loop, so it is strict,
bounded in work and raises nothing but ``ImageRefused``. It only walks the containers (PNG
chunks, JPEG segments, WebP chunks); nothing is inflated or decoded.

Pillow reads a file's header area in Python, chunk by chunk, and inflates every compressed
PNG profile or text chunk it meets (up to 1 MiB each, no bound on the sum for a profile). A
5 MiB file crowded with them costs many seconds, so such a file is refused here. Pillow is
also handed the picture without its metadata (``app.images.strip``); the limits stay as the
bound that does not depend on that. They are far above what cameras, phones and editors
write:

* PNG: a phone or editor puts a dozen or two chunks before the picture data (colour, density,
  time, text, EXIF, ICC, XMP); libpng writes picture data in 8 KiB chunks, so a 5 MiB file
  has about 650, and one chunk per row of the largest accepted picture stays below
  ``MAX_PNG_CHUNKS``. ImageMagick writes up to a handful of compressed "raw profile" chunks.
  An ICC profile and XMP together are some hundred KiB.
* JPEG: EXIF, ICC (split in 64 KiB pieces), XMP and the tables are a few dozen segments; the
  extended XMP of a depth photo can fill the whole 5 MiB with about 80 pieces.
* WebP: a still picture has a handful of chunks, an animation one per frame.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from app.images.errors import ImageRefused, ImageRefusedReason

MAX_SIDE = 30_000
"""Width and height, each. Pillow keeps a pointer and a piece of memory per row, so a shape
of 1 x 40,000,000 took 1.3 GiB although its area is allowed. Up to 65,000 the peaks were the
same as for a square picture; a phone panorama is about 16,000 wide."""
MAX_PNG_CHUNKS = 16_384
MAX_PNG_HEADER_CHUNKS = 128
"""Before the first ``IDAT``."""
MAX_PNG_HEADER_BYTES = 2 * 1024 * 1024
"""Before the first ``IDAT``."""
MAX_PNG_COMPRESSED_CHUNKS = 16
"""``zTXt``, ``iTXt`` and ``iCCP`` anywhere in the file: at most 16 MiB to inflate."""

MAX_JPEG_HEADER_SEGMENTS = 512
"""Before the first scan."""
MAX_JPEG_SEGMENTS = 2048
MAX_JPEG_FILL_BYTES = 1024
"""Bytes before the first scan that belong to no segment; Pillow steps over them one by one."""

MAX_JPEG_RAW_SCAN_MARKS = 250
"""The bytes ``FF DA`` anywhere in the file, the second line of defence: it holds even where
this reader and the decoder disagreed about what is a scan. A photo has one per scan of itself,
its EXIF thumbnail and a second picture (some tens), and video behind the end has one by
chance in 64 KiB, about 80 in 5 MiB."""
MAX_JPEG_SCANS = 100
MAX_JPEG_SCAN_PIXELS = 1_500_000_000
"""Scans times pixels. Every scan of a progressive JPEG walks the whole picture, however few
bytes it has: a 40 megapixel picture with 100 scans decodes for some 6 s, and one of four
components with 50 for 4 s. So it may hold 37,
and anything up to 15 megapixels 100. libjpeg writes about 10 scans, other encoders a few
dozen at most."""

MAX_WEBP_CHUNKS = 4096
"""Including the chunks inside animation frames: libwebp appends each to a list it walks."""

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_COMPRESSED = (b"zTXt", b"iTXt", b"iCCP")
_JPEG_FRAMES = frozenset({0xC0, 0xC1, 0xC2})
"""Baseline, extended and progressive, all Huffman-coded: what browsers show. Arithmetic coding
decodes for seconds a scan out of no data at all (10 s for 50 scans at 40 megapixels)."""
_JPEG_SEGMENTS = _JPEG_FRAMES | {0xC4, 0xDA, 0xDB, 0xDC, 0xDD, 0xFE, *range(0xE0, 0xF0)}
"""The only markers accepted, each with a length behind it (frames, DHT, SOS, DQT, DNL,
DRI, APPn, COM). Beside them: ``0xD9`` ends the picture and restarts stand inside scan data.
Every other marker makes the file broken, because Pillow and libjpeg do not step over it by a
length: Pillow reads on inside ``C8`` and ``F0``..``FD``, and libjpeg, looking for a restart,
drops anything below ``C0`` and searches on. What a reader skipped, they would still read."""
# Within scan data 0xFF00 is a data byte, 0xFF 0xD0..0xD7 a restart and 0xFFFF padding.
_JPEG_NEXT_MARKER = re.compile(rb"\xff[\x01-\xcf\xd8-\xfe]")


@dataclass(frozen=True)
class PictureHeader:
    kind: Literal["JPEG", "PNG", "WEBP"]
    width: int
    height: int


def _broken() -> ImageRefused:
    return ImageRefused(ImageRefusedReason.DECODE_FAILED)


def _crowded() -> ImageRefused:
    return ImageRefused(ImageRefusedReason.CROWDED_HEADER)


def _check_sides(*sizes: tuple[int, int]) -> None:
    if any(max(size) > MAX_SIDE for size in sizes):
        raise ImageRefused(ImageRefusedReason.TOO_MANY_PIXELS)


def read_header(data: bytes) -> PictureHeader:
    """The type and declared size of ``data``, or ``ImageRefused``."""
    if data.startswith(_PNG_SIGNATURE):
        return _png(data)
    if data.startswith(b"\xff\xd8"):
        return _jpeg(data)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _webp(data)
    raise _broken()


def png_chunks(data: bytes) -> Iterator[tuple[bytes, int, int]]:
    """(type, start, end) of every chunk up to and including ``IEND``."""
    position = len(_PNG_SIGNATURE)
    while position < len(data):
        length = int.from_bytes(data[position : position + 4], "big")
        kind = data[position + 4 : position + 8]
        end = position + 12 + length  # length, type, body, checksum
        if end > len(data):
            raise _broken()
        yield kind, position, end
        if kind == b"IEND":
            break
        position = end


def _png(data: bytes) -> PictureHeader:
    size: tuple[int, int] | None = None
    compressed = 0
    picture_data = False
    for chunks, (kind, position, end) in enumerate(png_chunks(data), 1):
        if chunks > MAX_PNG_CHUNKS:
            raise _crowded()
        if size is None:
            if kind != b"IHDR" or end - position != 25:
                raise _broken()
            width = int.from_bytes(data[position + 8 : position + 12], "big")
            size = (width, int.from_bytes(data[position + 12 : position + 16], "big"))
        elif kind == b"IHDR":
            raise _broken()
        if kind in _PNG_COMPRESSED:
            compressed += 1
            if compressed > MAX_PNG_COMPRESSED_CHUNKS:
                raise _crowded()
        picture_data = picture_data or kind == b"IDAT"
        if not picture_data and (chunks > MAX_PNG_HEADER_CHUNKS or end > MAX_PNG_HEADER_BYTES):
            raise _crowded()
    if size is None or not picture_data or 0 in size:
        raise _broken()
    _check_sides(size)
    return PictureHeader("PNG", *size)


def _jpeg_segment_end(data: bytes, position: int) -> int:
    """Where the segment whose length stands at ``position`` ends."""
    length = int.from_bytes(data[position : position + 2], "big")
    if length < 2 or position + length > len(data):
        raise _broken()
    return position + length


def jpeg_header_segments(data: bytes) -> Iterator[tuple[int, int, int]]:
    """(marker, position of the length, end) of every segment up to the first scan header,
    that one included."""
    position = 2
    segments = fill = 0
    while True:
        if position + 1 >= len(data):
            raise _broken()
        marker = data[position + 1]
        if data[position] != 0xFF or marker in (0x00, 0xFF):
            fill += 1
            if fill > MAX_JPEG_FILL_BYTES:
                raise _crowded()
            position += 1
            continue
        position += 2
        segments += 1
        if segments > MAX_JPEG_HEADER_SEGMENTS:
            raise _crowded()
        if marker not in _JPEG_SEGMENTS:
            raise _broken()
        end = _jpeg_segment_end(data, position)
        yield marker, position, end
        position = end
        if marker == 0xDA:
            return


def _jpeg(data: bytes) -> PictureHeader:
    # Needs no agreement with any decoder: every scan there is starts with these two bytes.
    if data.count(b"\xff\xda") > MAX_JPEG_RAW_SCAN_MARKS:
        raise ImageRefused(ImageRefusedReason.TOO_MANY_SCANS)
    size: tuple[int, int] | None = None
    segments = 0
    after_first_scan_header = 2
    for marker, position, end in jpeg_header_segments(data):
        segments += 1
        after_first_scan_header = end
        if marker in _JPEG_FRAMES:
            if size is not None or end - position < 8:
                raise _broken()
            height = int.from_bytes(data[position + 3 : position + 5], "big")
            size = (int.from_bytes(data[position + 5 : position + 7], "big"), height)
    if size is None or 0 in size:
        raise _broken()
    _check_sides(size)
    scans = min(MAX_JPEG_SCANS, MAX_JPEG_SCAN_PIXELS // (size[0] * size[1]))
    _jpeg_scans(data, after_first_scan_header, segments, scans)
    return PictureHeader("JPEG", *size)


def jpeg_later_segments(data: bytes, position: int) -> Iterator[tuple[int, int, int]]:
    """(marker, start, end) of what follows the scan header ending at ``position``: every
    further segment, then ``0xD9`` where the picture ends. Scan data lies between them."""
    while (found := _JPEG_NEXT_MARKER.search(data, position)) is not None:
        marker = data[found.start() + 1]
        if marker == 0xD9:
            yield marker, found.start(), found.end()
            return
        position = _jpeg_segment_end(data, found.end())
        yield marker, found.start(), position


def _jpeg_scans(data: bytes, position: int, segments: int, allowed: int) -> None:
    """Walk what follows the first scan header up to the end of this picture.

    Whatever stands behind it (a second picture, a phone's video) is never decoded.
    """
    scans = 1
    for marker, _, _ in jpeg_later_segments(data, position):
        if marker == 0xD9:
            return
        segments += 1
        if segments > MAX_JPEG_SEGMENTS:
            raise _crowded()
        if marker in _JPEG_FRAMES or marker not in _JPEG_SEGMENTS:  # one picture, one frame
            raise _broken()
        if marker == 0xDA:
            scans += 1
            if scans > allowed:
                raise ImageRefused(ImageRefusedReason.TOO_MANY_SCANS)


def _u24(data: bytes, position: int) -> int:
    return int.from_bytes(data[position : position + 3], "little")


def webp_chunks(data: bytes, position: int, stop: int) -> Iterator[tuple[bytes, int, int]]:
    """(type, start of the body, length) of every chunk in one chunk list."""
    while position + 8 <= stop:
        length = int.from_bytes(data[position + 4 : position + 8], "little")
        body = position + 8
        if body + length > stop:
            raise _broken()
        yield data[position : position + 4], body, length
        position = body + length + (length & 1)


def _webp(data: bytes) -> PictureHeader:
    end = 8 + int.from_bytes(data[4:8], "little")
    if end > len(data):
        raise _broken()
    sizes: list[tuple[int, int]] = []
    count = 0
    # (start, end) of the chunk lists to walk: the file, then the inside of each frame.
    lists = [(12, end)]
    index = 0
    while index < len(lists):
        position, stop = lists[index]
        inside_frame = index > 0
        index += 1
        for kind, body, length in webp_chunks(data, position, stop):
            count += 1
            if count > MAX_WEBP_CHUNKS:
                raise _crowded()
            if kind == b"VP8X" and not inside_frame:
                if length < 10:
                    raise _broken()
                sizes.append((_u24(data, body + 4) + 1, _u24(data, body + 7) + 1))
            elif kind == b"VP8 ":
                if length < 10 or data[body + 3 : body + 6] != b"\x9d\x01\x2a":
                    raise _broken()
                width = int.from_bytes(data[body + 6 : body + 8], "little") & 0x3FFF
                height = int.from_bytes(data[body + 8 : body + 10], "little") & 0x3FFF
                sizes.append((width, height))
            elif kind == b"VP8L":
                if length < 5 or data[body] != 0x2F:
                    raise _broken()
                bits = int.from_bytes(data[body + 1 : body + 5], "little")
                sizes.append(((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1))
            elif kind == b"ANMF" and not inside_frame:
                if length < 16:
                    raise _broken()
                lists.append((body + 16, body + length))
    if not sizes or any(0 in size for size in sizes):
        raise _broken()
    _check_sides(*sizes)
    # The largest of canvas and frames: what has to fit in memory.
    return PictureHeader("WEBP", *max(sizes, key=lambda size: size[0] * size[1]))
