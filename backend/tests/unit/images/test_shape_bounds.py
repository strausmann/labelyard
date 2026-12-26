# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The shape of an accepted picture is bounded, not only its area (ADR 0099).

Pillow keeps a pointer and a slice of memory for every row: 1 x 40,000,000 passes the pixel
limit and took 1.3 GiB.
"""

from __future__ import annotations

import io

import pytest
from app.images.encode import check_dimensions, reencode
from app.images.errors import ImageRefused, ImageRefusedReason
from app.images.headers import MAX_SIDE
from PIL import Image

from tests.unit.images import _crafted
from tests.unit.images.test_headers import riff, vp8l, vp8x


def _png(width: int, height: int) -> bytes:
    return _crafted.png(size=(width, height))


def _jpeg(width: int, height: int) -> bytes:
    """A small JPEG whose frame header states another size: only the header is read."""
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, "JPEG")
    data = bytearray(out.getvalue())
    frame = data.index(b"\xff\xc0") + 5  # marker, length, precision
    data[frame : frame + 4] = height.to_bytes(2, "big") + width.to_bytes(2, "big")
    return bytes(data)


def _webp(width: int, height: int) -> bytes:
    return riff(vp8x(width, height), vp8l(8, 8))


def _refused(data: bytes) -> ImageRefusedReason:
    with pytest.raises(ImageRefused) as caught:
        check_dimensions(data)
    return caught.value.reason


@pytest.mark.parametrize("build", [_png, _jpeg, _webp])
def test_a_side_above_the_limit_is_refused_in_both_directions(build) -> None:
    for size in ((MAX_SIDE + 1, 1), (1, MAX_SIDE + 1)):
        assert _refused(build(*size)) is ImageRefusedReason.TOO_MANY_PIXELS
    for size in ((MAX_SIDE, 1), (1, MAX_SIDE)):
        header = check_dimensions(build(*size))
        assert (header.width, header.height) == size


@pytest.mark.parametrize("build", [_png, _jpeg, _webp])
def test_a_phone_panorama_passes(build) -> None:
    assert check_dimensions(build(16_000, 1_500)).width == 16_000


def test_a_long_webp_canvas_is_not_hidden_by_a_larger_frame() -> None:
    data = riff(vp8x(1, MAX_SIDE + 1), vp8l(400, 400))
    assert _refused(data) is ImageRefusedReason.TOO_MANY_PIXELS


@pytest.mark.parametrize(
    ("mode", "options"),
    [("RGB", {"transparency": (0, 0, 0)}), ("L", {"transparency": 0}), ("LA", {}), ("P", {})],
)
def test_the_converted_source_is_released_before_scaling(
    mode: str, options: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Memory: a converted picture at the pixel cap held the source, its RGBA copy and the
    premultiplied copy of the resize at once, about 500 MiB."""
    out = io.BytesIO()
    Image.new(mode, (400, 300)).save(out, "PNG", **options)
    opened: list[Image.Image] = []
    released: list[bool] = []
    real_open, real_thumbnail = Image.open, Image.Image.thumbnail

    def spy_open(*args: object, **kwargs: object) -> Image.Image:
        opened.append(real_open(*args, **kwargs))  # type: ignore[arg-type]
        return opened[-1]

    def spy_thumbnail(self: Image.Image, *args: object, **kwargs: object) -> None:
        released.append(type(opened[0].__dict__["_im"]).__name__ == "DeferredError")
        real_thumbnail(self, *args, **kwargs)  # type: ignore[arg-type]

    with monkeypatch.context() as patched:
        patched.setattr(Image, "open", spy_open)
        patched.setattr(Image.Image, "thumbnail", spy_thumbnail)
        reencode(out.getvalue(), "thumb")

    assert released == [True]


@pytest.mark.parametrize("marker", [0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF])
def test_a_jpeg_no_camera_writes_is_refused(marker: int) -> None:
    """Arithmetic, lossless and hierarchical frames. A 40 megapixel arithmetic JPEG
    with 50 scans and no data decoded for 8 to 10 s, and the scan budget does not count the
    components of a lossless one. No browser shows them, no camera or editor writes them."""
    data = bytearray(_jpeg(8, 8))
    data[data.index(b"\xff\xc0") + 1] = marker
    assert _refused(bytes(data)) is ImageRefusedReason.DECODE_FAILED


def test_a_jpeg_with_an_arithmetic_conditioning_table_is_refused() -> None:
    data = _jpeg(8, 8)
    with_table = data[:2] + _crafted.jpeg_segment(0xCC, b"\x00\x10") + data[2:]
    assert _refused(with_table) is ImageRefusedReason.DECODE_FAILED


@pytest.mark.parametrize("marker", [0xC0, 0xC1, 0xC2])
def test_the_huffman_frames_pass(marker: int) -> None:
    data = bytearray(_jpeg(8, 8))
    data[data.index(b"\xff\xc0") + 1] = marker
    assert check_dimensions(bytes(data)).width == 8
