# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Header-first image checks of the print inbox (P3 spec 6.3, B45)."""

from __future__ import annotations

import hashlib
import io
import struct
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from app.images.headers import read_header
from app.inbox.images import CheckedImage, InboxImageError, check_image
from PIL import Image, ImageFile, PngImagePlugin

from tests.unit.images import _crafted


def _png(width: int = 4, height: int = 3) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (5, 6), (200, 100, 50)).save(buf, format="JPEG")
    return buf.getvalue()


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _png_header_only(width: int, height: int) -> bytes:
    """A valid signature and IHDR claiming the size, with an empty picture data chunk."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    head = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
    return head + _chunk(b"IDAT", b"") + _chunk(b"IEND", b"")


def test_png_and_jpeg_are_accepted() -> None:
    png = check_image(_png())
    assert isinstance(png, CheckedImage)
    assert (png.mime, png.width_px, png.height_px) == ("image/png", 4, 3)
    jpg = check_image(_jpeg())
    assert (jpg.mime, jpg.width_px, jpg.height_px) == ("image/jpeg", 5, 6)


def test_png_header_with_junk_body_is_refused() -> None:
    data = b"\x89PNG\r\n\x1a\n" + b"junk" * 40
    with pytest.raises(InboxImageError) as exc:
        check_image(data)
    assert exc.value.code == "image_corrupt"
    truncated = _png()[:-20]
    with pytest.raises(InboxImageError) as exc2:
        check_image(truncated)
    assert exc2.value.code == "image_corrupt"


def test_jpeg_header_with_junk_or_cut_body_is_refused() -> None:
    """``Image.verify()`` checks nothing for JPEG; the full decode has to catch it."""
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (1, 2, 3)).save(buf, format="JPEG", quality=95)
    whole = buf.getvalue()
    sos = whole.index(b"\xff\xda")
    junk = whole[: sos + 12] + b"\x00junk" * 20
    for bad in (junk, whole[: len(whole) // 2]):
        with pytest.raises(InboxImageError) as exc:
            check_image(bad)
        assert exc.value.code == "image_corrupt"
    assert check_image(whole).mime == "image/jpeg"


def test_unknown_bytes_are_unsupported() -> None:
    for data in (b"GIF89a" + b"\x00" * 20, b"%PDF-1.7 ...", b""):
        with pytest.raises(InboxImageError) as exc:
            check_image(data)
        assert exc.value.code == "image_unsupported"


def test_decode_bomb_header_is_refused_before_decoding(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("the image must not be decoded")

    monkeypatch.setattr(ImageFile.ImageFile, "load", boom)
    monkeypatch.setattr(Image.Image, "load", boom)
    with pytest.raises(InboxImageError) as exc:
        check_image(_png_header_only(12_000, 12_000))  # 144 MP: Pillow only warns here
    assert exc.value.code == "image_pixels"


def test_pillow_bomb_error_maps_to_image_pixels() -> None:
    with pytest.raises(InboxImageError) as exc:
        check_image(_png_header_only(20_000, 20_000))  # 400 MP: Pillow raises on open
    assert exc.value.code == "image_pixels"


def test_just_over_eight_megapixels_is_refused() -> None:
    with pytest.raises(InboxImageError) as exc:
        check_image(_png_header_only(8_001, 1_000))
    assert exc.value.code == "image_pixels"


def test_pillow_module_limit_is_untouched() -> None:
    before = Image.MAX_IMAGE_PIXELS
    check_image(_png())
    assert before == Image.MAX_IMAGE_PIXELS


def test_over_one_mib_is_refused() -> None:
    with pytest.raises(InboxImageError) as exc:
        check_image(b"\x89PNG\r\n\x1a\n" + b"\x00" * (1_048_576))
    assert exc.value.code == "image_too_large"
    exactly = _png()
    assert check_image(exactly, max_bytes=len(exactly)).size_bytes == len(exactly)
    with pytest.raises(InboxImageError):
        check_image(exactly, max_bytes=len(exactly) - 1)


def test_hash_and_size_are_reported() -> None:
    data = _png()
    assert check_image(data).sha256 == hashlib.sha256(data).hexdigest()
    assert check_image(data).size_bytes == len(data)
    assert check_image(_png(5, 5)).sha256 != check_image(data).sha256


# --- the bounds and the stripping of app.images apply to uploads too (ADR 0099) -------

_CANARY = b"CanarySecretPlace"


def _no_pillow(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("Pillow must not see this file")

    monkeypatch.setattr(Image, "open", boom)


def _refused(data: bytes) -> str:
    with pytest.raises(InboxImageError) as exc:
        check_image(data)
    return exc.value.code


def test_a_jpeg_of_thousands_of_scans_is_refused_before_pillow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _crafted.progressive_jpeg(64, 64, 3000)
    _no_pillow(monkeypatch)
    assert _refused(data) == "image_unsupported"


def test_a_png_of_many_compressed_chunks_is_refused_before_pillow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _crafted.png(*[_crafted.inflating_chunk(b"iCCP")] * 500)
    _no_pillow(monkeypatch)
    assert _refused(data) == "image_unsupported"


def test_a_very_long_side_and_an_arithmetic_jpeg_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    arithmetic = bytearray(_jpeg())
    arithmetic[arithmetic.index(b"\xff\xc0") + 1] = 0xC9
    long_side = _png_header_only(1, 40_000)
    _no_pillow(monkeypatch)
    assert _refused(long_side) == "image_pixels"
    assert _refused(bytes(arithmetic)) == "image_corrupt"


def _photo(kind: str) -> bytes:
    """Orientation 6, a place in the EXIF data, a comment or text, and a second picture."""
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x8825] = {29: _CANARY.decode()}  # a GPS entry
    buf = io.BytesIO()
    if kind == "PNG":
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", _CANARY.decode())
        Image.new("RGB", (40, 20)).save(buf, kind, exif=exif, pnginfo=info)
        return buf.getvalue()
    Image.new("RGB", (40, 20)).save(buf, kind, exif=exif, comment=_CANARY)
    return buf.getvalue() + b"\xff\xd8" + _CANARY


@pytest.mark.parametrize("kind", ["JPEG", "PNG"])
def test_the_stored_bytes_carry_the_orientation_and_nothing_else(kind: str) -> None:
    source = _photo(kind)

    checked = check_image(source)

    assert read_header(checked.data).kind == kind
    assert _CANARY not in checked.data
    assert checked.sha256 == hashlib.sha256(checked.data).hexdigest()
    assert checked.size_bytes == len(checked.data) <= len(source)
    assert (checked.width_px, checked.height_px) == (40, 20)
    with Image.open(io.BytesIO(checked.data)) as stored:
        stored.load()
        assert dict(stored.getexif()) == {0x0112: 6}
    again = check_image(checked.data)
    assert again.data == checked.data  # the same picture again is the same line


def test_an_ordinary_png_is_stored_as_it_arrived() -> None:
    data = _png(384, 96)
    assert check_image(data).data == data


def test_uploads_are_decoded_one_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    running: list[int] = []
    together: list[int] = []
    real_open = Image.open

    def slow_open(*args: object, **kwargs: object) -> Image.Image:
        running.append(1)
        together.append(len(running))
        time.sleep(0.05)
        running.pop()
        return real_open(*args, **kwargs)  # type: ignore[arg-type]

    data = _png()
    with monkeypatch.context() as patched:
        patched.setattr(Image, "open", slow_open)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(check_image, [data] * 4))

    assert together == [1, 1, 1, 1]
