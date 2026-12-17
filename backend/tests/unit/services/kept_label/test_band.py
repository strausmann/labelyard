# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The P-touch band: a stacked tape label is drawn upright and turned into the band the printer
takes (1.9.0 P5b, #551, plan Task 8). The backend has no orientation argument: it takes only a
band whose height equals the head's pins."""

from __future__ import annotations

import pytest
from app.integrations.kept.styles import Medium
from app.schemas.kept_style import KeptStyle
from app.schemas.label_layout import LabelOrientation
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import render_kept_label
from app.services.kept_label.band import PT_ACROSS_TURN, to_pt_band
from PIL import Image

from tests.unit.services.kept_label.conftest import ADDRESS, decode, facts, qr_ink

ACROSS = LabelOrientation.ACROSS
UNTURN = Image.Transpose.ROTATE_270  # the inverse of PT_ACROSS_TURN


class TestToPtBand:
    def test_the_turn_is_a_quarter_turn_and_its_inverse_gives_the_upright_image_back(self) -> None:
        upright = Image.new("1", (128, 400), 1)
        upright.putpixel((0, 0), 0)  # the top-left corner of the upright label
        band = to_pt_band(upright, 128)
        assert PT_ACROSS_TURN is Image.Transpose.ROTATE_90
        assert band.size == (400, 128)
        assert band.transpose(UNTURN).tobytes() == upright.tobytes()

    def test_the_top_of_the_upright_label_is_the_first_column_of_the_band(self) -> None:
        # Pins the open hardware check (Task 19): the label's top row is printed first.
        upright = Image.new("1", (128, 400), 1)
        for x in range(128):
            upright.putpixel((x, 0), 0)  # the top row is black
        band = to_pt_band(upright, 128)
        assert all(band.getpixel((0, y)) == 0 for y in range(128))
        assert all(band.getpixel((1, y)) == 1 for y in range(128))

    @pytest.mark.parametrize("width", [127, 129, 400])
    def test_an_image_that_is_not_as_wide_as_the_pins_is_refused(self, width: int) -> None:
        with pytest.raises(ValueError, match="printable"):
            to_pt_band(Image.new("1", (width, 300), 1), 128)


# Classic has no stacked form (the rc.2 label); test_classic.py covers it.
STYLES = [s for s in KeptStyle if s is not KeptStyle.CLASSIC]


@pytest.mark.parametrize(("tape", "dots"), [(24, 4), (18, 3)])
@pytest.mark.parametrize("style", STYLES)
def test_a_stacked_tape_image_is_the_band(style: KeptStyle, tape: int, dots: int) -> None:
    printable = TAPE_GEOMETRY[tape].printable_px
    rendered = render_kept_label(
        facts(style=style, orientation=ACROSS), ADDRESS, Medium("pt", width_mm=tape)
    )
    band = rendered.image
    assert rendered.variant.arrangement == "stacked"
    assert band.height == printable and band.width > printable  # a band: the pins high
    upright = band.transpose(UNTURN)
    assert upright.width == printable
    assert decode(upright) == [ADDRESS] and decode(band) == [ADDRESS]
    box = qr_ink(upright, dots)
    assert box[2] - box[0] == 29 * dots  # the QR code across the width, whole dots
    assert box[0] >= 0 and box[2] <= printable
