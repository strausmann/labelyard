# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Re-encoding: what the browser receives is always bytes the hub produced (ADR 0078)."""

from __future__ import annotations

import io

import pytest
from app.images.encode import MAX_PIXELS, check_dimensions, reencode
from app.images.errors import ImageRefused, ImageRefusedReason
from PIL import Image

from tests.unit.images import _samples


def _open(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


@pytest.mark.parametrize(("size", "edge"), [("thumb", 160), ("detail", 640)])
def test_reencode_is_hub_produced_and_bounded(size: str, edge: int) -> None:
    exif = Image.Exif()
    exif[0x010F] = "CanaryCam"  # Make
    source = _samples.jpeg((1600, 900), exif=exif)
    assert b"CanaryCam" in source

    out = reencode(source, size)  # type: ignore[arg-type]

    assert out.content_type == "image/webp"
    assert out.data != source
    assert b"CanaryCam" not in out.data
    image = _open(out.data)
    assert max(image.size) <= edge
    assert not image.getexif()
    assert "exif" not in image.info


def test_a_small_source_is_not_enlarged() -> None:
    image = _open(reencode(_samples.jpeg((40, 30)), "detail").data)
    assert image.size == (40, 30)


def test_alpha_source_stays_png_and_is_hub_produced() -> None:
    source = _samples.png((300, 200), mode="RGBA")
    out = reencode(source, "thumb")
    assert out.content_type == "image/png"
    assert out.data != source
    assert out.data.startswith(b"\x89PNG")
    assert _open(out.data).mode == "RGBA"


def test_reencode_applies_exif_orientation_before_stripping() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 270: a landscape 200x100 sensor image is shown as portrait
    source = _samples.jpeg((200, 100), exif=exif)
    assert Image.open(io.BytesIO(source)).size == (200, 100)

    image = _open(reencode(source, "detail").data)

    assert image.size == (100, 200)
    assert not image.getexif()


@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
def test_orientation_of_a_png_is_applied_too(mode: str) -> None:
    exif = Image.Exif()
    exif[0x0112] = 6
    out = io.BytesIO()
    Image.new(mode, (200, 100)).save(out, "PNG", exif=exif)

    image = _open(reencode(out.getvalue(), "thumb").data)

    assert image.size == (80, 160)
    assert not image.getexif()


@pytest.mark.parametrize(
    ("mode", "kind"), [("RGB", "PNG"), ("RGBA", "PNG"), ("RGB", "JPEG"), ("L", "JPEG")]
)
def test_no_full_size_copy_of_a_plain_picture_is_made(
    mode: str, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Memory: the picture is scaled first; turning and converting see the small one only."""
    exif = Image.Exif()
    exif[0x0112] = 6
    out = io.BytesIO()
    Image.new(mode, (2000, 1000)).save(out, kind, exif=exif)
    seen: list[int] = []
    real_convert, real_copy, real_transpose = (
        Image.Image.convert,
        Image.Image.copy,
        Image.Image.transpose,
    )

    def spy(real):
        def wrapped(self: Image.Image, *args: object, **kwargs: object) -> Image.Image:
            if self.mode != "RGBa":  # the premultiplied working copy of the resize itself
                seen.append(max(self.size))
            return real(self, *args, **kwargs)

        return wrapped

    monkeypatch.setattr(Image.Image, "copy", spy(real_copy))
    monkeypatch.setattr(Image.Image, "transpose", spy(real_transpose))
    if mode != "RGBA":  # resizing RGBA premultiplies through convert: Pillow's own step
        monkeypatch.setattr(Image.Image, "convert", spy(real_convert))

    reencode(out.getvalue(), "thumb")

    assert max(seen, default=0) <= 320, seen


@pytest.mark.parametrize("mode", ["P", "1", "I;16", "CMYK"])
def test_other_modes_are_converted_before_scaling(mode: str) -> None:
    """Scaling a palette picture would be nearest-neighbour: it is converted first."""
    source = Image.new("RGB", (640, 640))
    source.paste((255, 255, 255), (0, 0, 640, 640))
    for x in range(0, 640, 2):  # one-pixel stripes: smooth scaling gives grey
        source.paste((0, 0, 0), (x, 0, x + 1, 640))
    converted = source.convert("P") if mode == "P" else source.convert("L").convert(mode)
    out = io.BytesIO()
    if mode == "CMYK":
        converted.save(out, "JPEG", quality=100)
    else:
        converted.save(out, "PNG")

    image = _open(reencode(out.getvalue(), "thumb").data).convert("L")

    if mode != "I;16":  # its full range is clipped by Pillow's conversion, as before
        assert 40 < image.tobytes()[80 * image.width + 80] < 220


def test_pixel_cap_is_checked_from_the_header() -> None:
    at_cap = _samples.png((8000, 5000), mode="1")
    header = check_dimensions(at_cap)
    assert (header.width, header.height) == (8000, 5000)
    assert MAX_PIXELS == 8000 * 5000
    over = _samples.png((40_001, 1000), mode="1")
    with pytest.raises(ImageRefused) as caught:
        check_dimensions(over)
    assert caught.value.reason is ImageRefusedReason.TOO_MANY_PIXELS


def test_reencode_refuses_garbage_with_its_own_reason() -> None:
    with pytest.raises(ImageRefused) as caught:
        reencode(b"\xff\xd8\xff" + b"not really a picture", "thumb")
    assert caught.value.reason is ImageRefusedReason.DECODE_FAILED


def test_damaged_picture_data_fails_at_decode_not_at_the_header() -> None:
    source = _samples.png((300, 300))
    start = source.index(b"IDAT") + 4
    broken = source[:start] + b"\xff" * 8 + source[start + 8 :]  # same chunks, damaged data
    assert check_dimensions(broken).width == 300  # the header is intact
    with pytest.raises(ImageRefused) as caught:
        reencode(broken, "thumb")
    assert caught.value.reason is ImageRefusedReason.DECODE_FAILED


def test_decompression_bomb_error_is_the_pixel_cap_layer() -> None:
    # 200 Mpx is above twice Pillow's own MAX_IMAGE_PIXELS, where Image.open itself raises.
    bomb = _samples.png((20_000, 10_000), mode="1")
    with pytest.raises(ImageRefused) as caught:
        check_dimensions(bomb)
    assert caught.value.reason is ImageRefusedReason.TOO_MANY_PIXELS
    with pytest.raises(ImageRefused) as caught:
        reencode(bomb, "thumb")
    assert caught.value.reason is ImageRefusedReason.TOO_MANY_PIXELS


def test_pillow_warning_between_its_cap_and_ours_is_not_emitted() -> None:
    import warnings

    big = _samples.png((12_000, 10_000), mode="1")  # 120 Mpx: Pillow would warn, we refuse
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        with pytest.raises(ImageRefused) as caught:
            check_dimensions(big)
    assert caught.value.reason is ImageRefusedReason.TOO_MANY_PIXELS
    assert not [w for w in seen if issubclass(w.category, Image.DecompressionBombWarning)]
