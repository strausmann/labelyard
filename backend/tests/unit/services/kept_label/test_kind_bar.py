# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kind bar and the kind symbols (1.9.0 P5b, #551, spec 5.2)."""

from __future__ import annotations

import pytest
from app.integrations.kept.lines import Kind
from app.services.kept_label.symbols import symbol_for
from PIL import Image, ImageDraw

KINDS: list[Kind] = ["thing", "container", "place"]


def _symbol(kind: Kind, size: int = 60) -> Image.Image:
    """The symbol of ``kind`` as it is drawn on the bar: white on black."""
    canvas = Image.new("L", (size, size), 0)
    symbol_for(kind)(ImageDraw.Draw(canvas), (0, 0, size, size))
    return canvas


class TestSymbols:
    def test_the_three_kinds_have_three_different_symbols(self) -> None:
        drawn = {kind: _symbol(kind).tobytes() for kind in KINDS}
        assert len(set(drawn.values())) == 3

    @pytest.mark.parametrize("kind", KINDS)
    def test_a_symbol_is_white_ink_on_the_bar_inside_its_box(self, kind: Kind) -> None:
        canvas = Image.new("L", (80, 80), 0)
        symbol_for(kind)(ImageDraw.Draw(canvas), (10, 10, 70, 70))
        ink = canvas.point(lambda v: 255 if v > 128 else 0).getbbox()
        assert ink is not None
        assert ink[0] >= 10 and ink[1] >= 10 and ink[2] <= 70 and ink[3] <= 70
        assert ink[2] - ink[0] >= 40 and ink[3] - ink[1] >= 40  # fills most of its box

    @pytest.mark.parametrize("kind", KINDS)
    def test_a_symbol_still_differs_from_the_others_at_tape_size(self, kind: Kind) -> None:
        others = [k for k in KINDS if k != kind]
        for other in others:
            assert _symbol(kind, 24).tobytes() != _symbol(other, 24).tobytes()
