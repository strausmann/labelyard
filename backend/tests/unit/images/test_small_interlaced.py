# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Pillow keeps how to read a file (an interlaced PNG above all) in ``info`` until it is loaded.

A picture that already fits the box is not loaded by scaling it, so it must be before the hub
drops ``info``. And the few segments the stripper keeps carry nothing but what they are kept for.
"""

import io
import zlib

import pytest
from app.images.encode import reencode
from app.images.headers import jpeg_header_segments
from app.images.strip import strip_metadata
from PIL import Image, ImageChops

from tests.unit.images._crafted import jpeg_segment, png_chunk

_PASSES = (
    (0, 0, 8, 8),
    (4, 0, 8, 8),
    (0, 4, 4, 8),
    (2, 0, 4, 4),
    (0, 2, 2, 4),
    (1, 0, 2, 2),
    (0, 1, 1, 2),
)
_COLOUR_TYPES = {"L": 0, "RGB": 2, "P": 3, "LA": 4, "RGBA": 6}


def _adam7(picture: Image.Image) -> bytes:
    data, (width, height), bands = picture.tobytes(), picture.size, len(picture.getbands())
    raw = bytearray()
    for left, top, across, down in _PASSES:
        for y in range(top, height, down):
            starts = [(y * width + x) * bands for x in range(left, width, across)]
            if starts:
                raw += b"\0" + b"".join(data[at : at + bands] for at in starts)
    header = width.to_bytes(4, "big") + height.to_bytes(4, "big")
    header += bytes((8, _COLOUR_TYPES[picture.mode], 0, 0, 1))
    palette = png_chunk(b"PLTE", bytes(picture.getpalette() or [])) if picture.mode == "P" else b""
    return b"".join(
        (
            b"\x89PNG\r\n\x1a\n",
            png_chunk(b"IHDR", header),
            palette,
            png_chunk(b"IDAT", zlib.compress(bytes(raw))),
            png_chunk(b"IEND", b""),
        )
    )


def _picture(mode: str) -> Image.Image:
    grey = Image.radial_gradient("L").resize((120, 90))
    colour = Image.merge("RGB", (grey, grey.rotate(180), Image.new("L", grey.size, 90)))
    if mode == "P":
        return colour.quantize(32)
    if mode in ("RGBA", "LA"):
        colour.putalpha(grey)
    return colour.convert(mode)


@pytest.mark.parametrize("size", ["thumb", "detail"])
@pytest.mark.parametrize("mode", ["L", "LA", "P", "RGB", "RGBA"])
def test_a_small_interlaced_png_looks_like_the_plain_one(mode: str, size: str) -> None:
    picture = _picture(mode)
    plain = io.BytesIO()
    picture.save(plain, "PNG")

    interlaced = reencode(_adam7(picture), size)  # type: ignore[arg-type]

    expected = reencode(plain.getvalue(), size)  # type: ignore[arg-type]
    assert interlaced.content_type == expected.content_type
    shown = Image.open(io.BytesIO(interlaced.data)).convert("RGBA")
    wanted = Image.open(io.BytesIO(expected.data)).convert("RGBA")
    assert shown.size == wanted.size == (120, 90)
    assert ImageChops.difference(shown, wanted).getbbox(alpha_only=False) is None


def _jpeg(*segments: bytes) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (16, 16), (200, 30, 30)).save(out, "JPEG")
    data = out.getvalue()
    end = 4 + int.from_bytes(data[4:6], "big")  # behind the JFIF segment Pillow writes
    return data[:2] + b"".join(segments) + data[end:]


def test_a_jfif_thumbnail_and_extra_adobe_bytes_do_not_stay() -> None:
    jfif = b"JFIF\0\x01\x02\x01\x00\x48\x00\x48"
    data = _jpeg(
        jpeg_segment(0xE0, jfif + b"\x02\x01" + b"SECRET"),
        jpeg_segment(0xEE, b"Adobe\0\x64\0\0\0\0\x01" + b"SECRET"),
    )

    bare = strip_metadata(data).data

    assert b"SECRET" not in bare
    kept = {m: bare[at + 2 : end] for m, at, end in jpeg_header_segments(bare) if m >= 0xE0}
    assert kept == {0xE0: jfif + b"\0\0", 0xEE: b"Adobe\0\x64\0\0\0\0\x01"}
    with Image.open(io.BytesIO(data)) as before, Image.open(io.BytesIO(bare)) as after:
        assert before.tobytes() == after.tobytes()


def test_a_cut_off_jfif_or_adobe_segment_is_dropped() -> None:
    bare = strip_metadata(_jpeg(jpeg_segment(0xE0, b"JFIF\0"), jpeg_segment(0xEE, b"Adobe"))).data

    assert not [m for m, _, _ in jpeg_header_segments(bare) if m >= 0xE0]


def test_nothing_stays_inside_the_end_chunk_of_a_png() -> None:
    out = io.BytesIO()
    Image.new("RGB", (4, 4)).save(out, "PNG")
    data = out.getvalue()[:-12] + png_chunk(b"IEND", b"SECRET")

    assert strip_metadata(data).data == out.getvalue()
