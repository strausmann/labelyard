# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The shape of an accepted picture is bounded, not only its area (ADR 0099).

Pillow keeps a pointer and a slice of memory for every row: 1 x 40,000,000 passes the pixel
limit and took 1.3 GiB.
"""

from __future__ import annotations

import io

import pytest
from app.images.encode import check_dimensions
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
