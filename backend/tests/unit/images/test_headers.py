# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The hub's own reader of a picture's header: type and pixel size without Pillow, and the
refusal of files whose header area is crowded."""

from __future__ import annotations

import contextlib
import io
import random

import pytest
from app.images.encode import reencode
from app.images.errors import ImageRefused, ImageRefusedReason
from app.images.headers import (
    MAX_JPEG_HEADER_SEGMENTS,
    MAX_PNG_CHUNKS,
    MAX_PNG_COMPRESSED_CHUNKS,
    MAX_PNG_HEADER_BYTES,
    MAX_PNG_HEADER_CHUNKS,
    MAX_WEBP_CHUNKS,
    read_header,
)
from PIL import Image, ImageCms, PngImagePlugin

from tests.unit.images import _crafted, _samples


def save(image: Image.Image, fmt: str, **options: object) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **options)
    return out.getvalue()


def refused(data: bytes) -> ImageRefusedReason:
    with pytest.raises(ImageRefused) as caught:
        read_header(data)
    return caught.value.reason


def exif() -> bytes:
    tags = Image.Exif()
    tags[0x0112] = 6
    tags[0x010F] = "Invented camera " * 200
    return tags.tobytes()


ICC = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
LARGE_ICC = bytes(300_000)  # written over several APP2 segments
XMP = b"<x:xmpmeta xmlns:x='adobe:ns:meta/'>" + b" " * 40_000 + b"</x:xmpmeta>"
RGB = Image.new("RGB", (321, 123), (10, 20, 30))
RGBA = Image.new("RGBA", (321, 123), (10, 20, 30, 40))


def camera_png() -> bytes:
    info = PngImagePlugin.PngInfo()
    for n in range(20):
        info.add_text(f"date:{n}", "2026-01-01")
    info.add_text("Raw profile type exif", "0" * 5000, zip=True)
    info.add_itxt("XML:com.adobe.xmp", XMP.decode(), zip=True)
    return save(RGB, "PNG", pnginfo=info, exif=exif(), icc_profile=ICC, dpi=(300, 300))


def jpeg_with_extended_xmp() -> bytes:
    """A depth-map photo keeps its extended XMP in many APP1 segments."""
    plain = save(RGB, "JPEG", exif=exif(), icc_profile=LARGE_ICC)
    extended = _crafted.jpeg_segment(
        0xE1, b"http://ns.adobe.com/xmp/extension/\x00" + bytes(65_000)
    )
    return plain[:2] + extended * 60 + plain[2:]


ORDINARY = {
    "jpeg": lambda: save(RGB, "JPEG", exif=exif(), icc_profile=ICC, xmp=XMP),
    "jpeg progressive": lambda: save(RGB, "JPEG", progressive=True, exif=exif()),
    "jpeg restart markers": lambda: save(RGB, "JPEG", restart_marker_blocks=1),
    "jpeg grey": lambda: save(RGB.convert("L"), "JPEG"),
    "jpeg cmyk": lambda: save(RGB.convert("CMYK"), "JPEG"),
    "jpeg extended xmp": jpeg_with_extended_xmp,
    "jpeg two pictures": lambda: save(RGB, "MPO", save_all=True, append_images=[RGB]),
    "jpeg video behind it": lambda: save(RGB, "JPEG") + b"\xff\xda" * 500,
    "png": camera_png,
    "png alpha": lambda: save(RGBA, "PNG", icc_profile=ICC),
    "png palette": lambda: save(RGB.convert("P"), "PNG", transparency=0),
    "png animated": lambda: save(RGBA, "PNG", save_all=True, append_images=[RGBA.rotate(180)]),
    "png large": lambda: save(Image.effect_noise((1200, 1000), 60), "PNG"),
    "webp": lambda: save(RGB, "WEBP", exif=exif(), icc_profile=ICC, xmp=XMP),
    "webp alpha": lambda: save(RGBA, "WEBP", exif=exif()),
    "webp lossless": lambda: save(RGBA, "WEBP", lossless=True),
    "webp animated": lambda: save(RGBA, "WEBP", save_all=True, append_images=[RGBA.rotate(180)]),
}


@pytest.mark.parametrize("name", sorted(ORDINARY))
def test_ordinary_pictures_pass_and_their_size_is_read(name: str) -> None:
    data = ORDINARY[name]()

    header = read_header(data)

    with Image.open(io.BytesIO(data)) as opened:
        assert (header.width, header.height) == opened.size
    assert header.kind == name.split()[0].upper()
    assert reencode(data, "thumb").data


CROWDED = {
    "png profiles before the picture": lambda: _crafted.png(
        *[_crafted.inflating_chunk(b"iCCP")] * (MAX_PNG_COMPRESSED_CHUNKS + 1)
    ),
    "png texts behind the picture": lambda: _crafted.png(
        after=(_crafted.inflating_chunk(b"zTXt"),) * (MAX_PNG_COMPRESSED_CHUNKS + 1)
    ),
    "png header chunks": lambda: _crafted.png(
        *[_crafted.png_chunk(b"tEXt", b"k\x00v")] * MAX_PNG_HEADER_CHUNKS
    ),
    "png header bytes": lambda: _crafted.png(
        _crafted.png_chunk(b"tEXt", bytes(MAX_PNG_HEADER_BYTES))
    ),
    "png chunks": lambda: _crafted.png(
        after=(_crafted.png_chunk(b"tEXt", b"k\x00v"),) * MAX_PNG_CHUNKS
    ),
    "jpeg segments": lambda: (
        b"\xff\xd8"
        + _crafted.jpeg_segment(0xE3, b"") * MAX_JPEG_HEADER_SEGMENTS
        + _samples.jpeg()[2:]
    ),
    "jpeg fill bytes": lambda: b"\xff\xd8" + b"\xff" * 5000 + _samples.jpeg()[2:],
    "webp chunks": lambda: _crafted.webp_with_chunks(_samples.webp(), MAX_WEBP_CHUNKS),
}


@pytest.mark.parametrize("name", sorted(CROWDED))
def test_a_crowded_header_is_refused_before_pillow_opens_the_file(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = CROWDED[name]()

    def opened(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Pillow opened a crowded file")

    monkeypatch.setattr(Image, "open", opened)

    with pytest.raises(ImageRefused) as caught:
        reencode(data, "thumb")
    assert caught.value.reason is ImageRefusedReason.CROWDED_HEADER


def test_the_size_is_the_one_pillow_would_use() -> None:
    """A second size in the same file could override the first one for the decoder."""
    ihdr = _crafted.png_chunk(b"IHDR", bytes.fromhex("0000ffff0000ffff0802000000"))
    assert refused(_crafted.png(ihdr)) is ImageRefusedReason.DECODE_FAILED
    sof = _crafted.jpeg_segment(0xC0, b"\x08\xff\xff\xff\xff\x01\x01\x11\x00")
    plain = _samples.jpeg()
    assert refused(plain[:2] + sof + plain[2:]) is ImageRefusedReason.DECODE_FAILED


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\xff\xd8",
        b"\xff\xd8\xff\xe0\x00\x01",
        b"\xff\xd8\xff\xc0\x00\x08\x08\x00\x00\x00\x00\x01",
        b"\x89PNG\r\n\x1a\n",
        b"\x89PNG\r\n\x1a\n\xff\xff\xff\xffIHDR",
        b"RIFF\x04\x00\x00\x00WEBP",
        b"RIFF\xff\xff\xff\xffWEBPVP8 ",
        b"GIF89a",
    ],
)
def test_a_broken_header_is_refused(data: bytes) -> None:
    assert refused(data) is ImageRefusedReason.DECODE_FAILED


def test_damaged_files_are_only_read_or_refused() -> None:
    rng = random.Random(7)
    bases = [
        save(Image.new("RGB", (20, 10)), fmt, **options)
        for fmt, options in (("JPEG", {"progressive": True}), ("PNG", {}), ("WEBP", {}))
    ]
    for _ in range(3000):
        data = bytearray(rng.choice(bases))
        for _ in range(rng.randint(1, 8)):
            data[rng.randrange(len(data))] = rng.randrange(256)
        if rng.random() < 0.3:
            del data[rng.randrange(len(data)) :]
        with contextlib.suppress(ImageRefused):
            read_header(bytes(data))


# --- progressive JPEGs of many scans ------------------------------------------------


def scan_refusal(data: bytes) -> str | None:
    """The reason ``reencode`` refuses ``data``, or ``None`` when it serves it."""
    try:
        reencode(data, "thumb")
    except ImageRefused as exc:
        return exc.reason.value
    return None


@pytest.mark.parametrize(
    ("scans", "outcome"),
    [(10, None), (100, None), (101, "too_many_scans"), (3000, "too_many_scans")],
)
def test_a_jpeg_holds_at_most_a_hundred_scans(scans: int, outcome: str | None) -> None:
    assert scan_refusal(_crafted.progressive_jpeg(64, 64, scans)) == outcome


@pytest.mark.parametrize(
    ("side", "allowed"), [(4000, 100), (5000, 80), (6320, 50)], ids=["16mp", "25mp", "40mp"]
)
def test_the_largest_jpegs_hold_fewer_scans(side: int, allowed: int) -> None:
    """A scan costs time in proportion to the pixels, so both are bounded together."""
    fits = _crafted.progressive_jpeg(side, side, allowed, data=False)
    assert (read_header(fits).width, read_header(fits).height) == (side, side)
    over = _crafted.progressive_jpeg(side, side, allowed + 1, data=False)
    assert refused(over) is ImageRefusedReason.TOO_MANY_SCANS


def test_only_scans_of_the_picture_itself_are_counted() -> None:
    """The scans of an EXIF thumbnail or of a picture behind the end are never decoded."""
    many = _crafted.progressive_jpeg(8, 8, 90)
    thumbnail = _crafted.jpeg_segment(0xE1, many[:60_000])
    data = many[:2] + thumbnail + many[2:] + many + b"\xff\xda" * 500
    assert scan_refusal(data) is None
