# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A foreign picture's metadata never reaches Pillow: one number, the orientation, is read by
the hub's own small reader (ADR 0099)."""

from __future__ import annotations

import io
import struct
import zlib

import pytest
from app.images.encode import reencode
from app.images.strip import MAX_EXIF_ENTRIES, exif_orientation, strip_metadata
from PIL import Image, ImageCms, ImageOps, PngImagePlugin

from tests.unit.images import _crafted

_CANARY = b"CanarySecretPlace"
_COLOURS = ((220, 20, 20), (20, 200, 20), (20, 20, 220), (240, 240, 240))


def _quadrants(width: int = 96, height: int = 64) -> Image.Image:
    """Red, green, blue, white: every one of the eight orientations gives another picture."""
    image = Image.new("RGB", (width, height))
    for index, colour in enumerate(_COLOURS):
        left, top = (index % 2) * width // 2, (index // 2) * height // 2
        image.paste(colour, (left, top, left + width // 2, top + height // 2))
    return image


def _corners(image: Image.Image) -> list[int]:
    """Which of the four colours stands in each corner, row by row."""
    rgb = image.convert("RGB")
    points = [(x, y) for y in (4, rgb.height - 5) for x in (4, rgb.width - 5)]
    found = []
    for point in points:
        pixel = rgb.getpixel(point)
        assert isinstance(pixel, tuple)
        distance = [sum(abs(a - b) for a, b in zip(c, pixel, strict=True)) for c in _COLOURS]
        found.append(distance.index(min(distance)))
    return found


def _exif(orientation: int) -> Image.Exif:
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x010F] = _CANARY.decode()
    return exif


def _save(image: Image.Image, kind: str, **options: object) -> bytes:
    if kind == "PNG":
        options.setdefault("compress_level", 1)
    elif kind == "JPEG":
        options.setdefault("quality", 100)
    else:
        options.setdefault("lossless", True)
    out = io.BytesIO()
    image.save(out, kind, **options)
    return out.getvalue()


def _open(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
@pytest.mark.parametrize("orientation", range(1, 9))
def test_each_orientation_is_applied(kind: str, orientation: int) -> None:
    source = _save(_quadrants(), kind, exif=_exif(orientation))

    out = _open(reencode(source, "detail").data)

    upright = ImageOps.exif_transpose(_open(source))  # the test's own picture, not a foreign one
    assert out.size == upright.size
    assert _corners(out) == _corners(upright)
    assert not out.getexif()


def _png_exif_after_the_picture(orientation: int) -> bytes:
    plain = _save(_quadrants(), "PNG")
    block = _exif(orientation).tobytes()[6:]
    end = plain.index(b"IEND") - 4
    return plain[:end] + _crafted.png_chunk(b"eXIf", block) + plain[end:]


def test_orientation_behind_the_png_picture_data_is_applied() -> None:
    out = _open(reencode(_png_exif_after_the_picture(6), "detail").data)
    assert out.size == (64, 96)


def _with_metadata(kind: str) -> bytes:
    """Orientation 6 in EXIF, and the canary in every other place a format has for it."""
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes() + _CANARY
    xmp = b'<x:xmpmeta tiff:Orientation="3">' + _CANARY + b"</x:xmpmeta>"
    exif = _exif(6)
    if kind == "PNG":
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", _CANARY.decode())
        info.add_text("Raw profile type exif", _CANARY.decode(), zip=True)
        info.add_itxt("XML:com.adobe.xmp", xmp.decode())
        return _save(_quadrants(), kind, exif=exif, icc_profile=icc, pnginfo=info)
    if kind == "JPEG":
        return _save(_quadrants(), kind, exif=exif, icc_profile=icc, xmp=xmp, comment=_CANARY)
    return _save(_quadrants(), kind, exif=exif, icc_profile=icc, xmp=xmp)


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_pillow_never_sees_the_metadata_of_a_foreign_file(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _with_metadata(kind)
    handed: list[bytes] = []
    real_open = Image.open

    def spy_open(fp: io.BytesIO, *args: object, **kwargs: object) -> Image.Image:
        handed.append(fp.getvalue())
        return real_open(fp, *args, **kwargs)  # type: ignore[arg-type]

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("Pillow parses EXIF of a foreign file")

    with monkeypatch.context() as patched:
        patched.setattr(Image, "open", spy_open)
        patched.setattr(Image.Exif, "load", forbidden)
        patched.setattr(ImageOps, "exif_transpose", forbidden)
        result = reencode(source, "detail")

    (given,) = handed
    assert _CANARY not in given
    opened = _open(given)
    assert not {"exif", "xmp", "icc_profile", "comment", "XML:com.adobe.xmp"} & set(opened.info)
    assert _CANARY not in result.data
    assert _open(result.data).size == (64, 96)  # the orientation still counts
    assert not _open(result.data).getexif()


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_an_orientation_only_xmp_states_is_not_applied(kind: str) -> None:
    """Changed with the own reader: browsers read the orientation from EXIF only, and so
    does the hub."""
    xmp = b'<x:xmpmeta tiff:Orientation="6"></x:xmpmeta>'
    if kind == "PNG":
        info = PngImagePlugin.PngInfo()
        info.add_itxt("XML:com.adobe.xmp", xmp.decode())
        source = _save(_quadrants(), kind, pnginfo=info)
    else:
        source = _save(_quadrants(), kind, xmp=xmp)

    assert _open(reencode(source, "detail").data).size == (96, 64)


def _interlaced_png() -> bytes:
    """2 x 2 grey, Adam7: only the passes 1, 6 and 7 hold pixels."""
    head = b"\x89PNG\r\n\x1a\n"
    ihdr = _crafted.png_chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 0, 0, 0, 1))
    raw = b"\x00\x0a" + b"\x00\x40" + b"\x00\x80\xc0"
    return (
        head
        + ihdr
        + _crafted.png_chunk(b"IDAT", zlib.compress(raw))
        + _crafted.png_chunk(b"IEND", b"")
    )


def _plain_files() -> dict[str, bytes]:
    colour = _quadrants()
    palette = colour.convert("P")
    frames = [colour, colour.rotate(180)]
    animated = {"save_all": True, "append_images": frames[1:], "duration": 100}
    return {
        "jpeg": _save(colour, "JPEG", exif=_exif(1)),
        "jpeg-progressive": _save(colour, "JPEG", progressive=True, restart_marker_blocks=4),
        "jpeg-cmyk": _save(colour.convert("CMYK"), "JPEG", exif=_exif(1)),
        "jpeg-grey": _save(colour.convert("L"), "JPEG"),
        "png-rgba16": _save(colour.convert("I;16"), "PNG", exif=_exif(1)),
        "png-palette": _save(palette, "PNG", transparency=0, exif=_exif(1)),
        "png-grey-trns": _save(colour.convert("L"), "PNG", transparency=0),
        "png-bits": _save(colour.convert("1"), "PNG"),
        "png-interlaced": _interlaced_png(),
        "png-animated": _save(frames[0], "PNG", **animated),
        "webp-lossy-alpha": _save(colour.convert("RGBA"), "WEBP", lossless=False, exif=_exif(1)),
        "webp-lossless": _save(colour, "WEBP", exif=_exif(1)),
        "webp-animated": _save(frames[0], "WEBP", exif=_exif(1), **animated),
    }


@pytest.mark.parametrize("name", sorted(_plain_files()))
def test_the_picture_itself_is_unchanged_without_the_metadata(name: str) -> None:
    source = _plain_files()[name]
    kind = "WEBP" if name.startswith("webp") else name.split("-")[0].upper()

    stripped = strip_metadata(source)
    bare, orientation = stripped.data, stripped.orientation
    assert stripped.header.kind == kind

    before, after = _open(source), _open(bare)
    assert orientation == 1
    assert (after.mode, after.size) == (before.mode, before.size)
    assert after.convert("RGBA").tobytes() == before.convert("RGBA").tobytes()


def test_data_behind_the_first_jpeg_picture_stays_harmless() -> None:
    source = _save(_quadrants(), "JPEG") + b"\x00video of a motion photo" * 100
    bare = strip_metadata(source).data
    assert _open(bare).size == (96, 64)


def _tiff(
    entries: list[tuple[int, int, int, bytes]], *, order: str = "<", offset: int = 8
) -> bytes:
    mark = b"II*\x00" if order == "<" else b"MM\x00*"
    body = struct.pack(order + "H", len(entries))
    for tag, kind, count, value in entries:
        body += struct.pack(order + "HHL", tag, kind, count) + value.ljust(4, b"\x00")
    return mark + struct.pack(order + "L", offset) + b"\x00" * (offset - 8) + body + bytes(4)


def _short(value: int, order: str = "<") -> bytes:
    return struct.pack(order + "H", value)


@pytest.mark.parametrize("order", ["<", ">"])
def test_the_orientation_is_read_in_both_byte_orders(order: str) -> None:
    block = _tiff([(0x010F, 2, 4, b"abc"), (0x0112, 3, 1, _short(8, order))], order=order)
    assert exif_orientation(block) == 8
    assert exif_orientation(b"Exif\x00\x00" + block) == 8


def test_a_long_value_and_a_directory_further_back_are_read_too() -> None:
    block = _tiff([(0x0112, 4, 1, struct.pack("<L", 5))], offset=40)
    assert exif_orientation(block) == 5


@pytest.mark.parametrize(
    "block",
    [
        b"",
        b"II",
        b"not a tiff block at all",
        b"II*\x00\xff\xff\xff\xff",
        b"II*\x00\x00\x00\x00\x00",
        b"II+\x00\x08\x00\x00\x00\x00\x00",  # BigTIFF
        _tiff([(0x0112, 3, 1, _short(0))]),
        _tiff([(0x0112, 3, 1, _short(9))]),
        _tiff([(0x0112, 2, 1, b"6")]),
        _tiff([(0x0112, 3, 2, _short(6))]),
        _tiff([(0x0112, 3, 1, _short(6))])[:-12],  # the entry is cut off
        b"Exif\x00\x00" * 3 + _tiff([(0x0112, 3, 1, _short(6))]),
    ],
)
def test_anything_odd_means_no_rotation(block: bytes) -> None:
    assert exif_orientation(block) == 1


def test_only_the_first_entries_of_the_first_directory_are_read() -> None:
    other = (0x9999, 3, 1, _short(1))
    wanted = (0x0112, 3, 1, _short(6))
    assert exif_orientation(_tiff([other] * (MAX_EXIF_ENTRIES - 1) + [wanted])) == 6
    assert exif_orientation(_tiff([other] * MAX_EXIF_ENTRIES + [wanted])) == 1


def test_nothing_behind_the_first_jpeg_picture_is_kept() -> None:
    """A second picture or a phone's video carries its own metadata, location included."""
    picture = _save(_quadrants(), "JPEG")
    second = _save(_quadrants(), "JPEG", exif=_exif(6))
    bare = strip_metadata(picture + second + _CANARY).data
    assert _CANARY not in bare
    assert bare == strip_metadata(picture).data
    assert bare.endswith(b"\xff\xd9")


def test_metadata_between_the_scans_is_dropped_too() -> None:
    source = _save(_quadrants(), "JPEG", progressive=True)
    second_scan = source.index(b"\xff\xda", source.index(b"\xff\xda") + 2)
    hidden = _crafted.jpeg_segment(0xE1, _CANARY) + _crafted.jpeg_segment(0xFE, _CANARY)
    bare = strip_metadata(source[:second_scan] + hidden + source[second_scan:]).data
    assert _CANARY not in bare
    assert _open(bare).tobytes() == _open(source).tobytes()
