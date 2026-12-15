# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Reading single pixels of a Pillow image in a test."""

from __future__ import annotations

from PIL import Image


def gray_at(image: Image.Image, xy: tuple[int, int]) -> int:
    """The value of one pixel of a single-band image (mode ``L`` or ``1``).

    ``Image.getpixel`` is typed to return a number, a tuple or ``None``; a one-band image gives
    a plain ``int``, which this checks.
    """
    value = image.getpixel(xy)
    assert isinstance(value, int | float)
    return int(value)
