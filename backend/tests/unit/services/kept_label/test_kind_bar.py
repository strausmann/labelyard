# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kind bar and the kind symbols (1.9.0 P5b, #551, spec 5.2)."""

from __future__ import annotations

from typing import Any

import pytest
from app.integrations.kept.lines import Kind
from app.integrations.kept.styles import Medium
from app.schemas.kept_style import KeptStyle
from app.schemas.label_layout import LabelOrientation
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import render_kept_label
from app.services.kept_label.kind_bar import BAR_QL_PX, BAR_STACKED_QL_PX, BAR_TAPE_PX
from app.services.kept_label.symbols import symbol_for
from PIL import Image, ImageDraw

from tests.unit.services.kept_label.conftest import (
    ADDRESS,
    PRINTED,
    Drawn,
    assert_whole_dots,
    decode,
    facts,
    ink_box,
    qr_ink,
)

ACROSS = LabelOrientation.ACROSS
BAR = KeptStyle.KIND_BAR
QL62 = Medium("ql", width_mm=62)
UNTURN = Image.Transpose.ROTATE_270
KIND_FACTS: dict[Kind, dict[str, Any]] = {
    "thing": {},
    "container": {
        "kind": "container",
        "place_path": (),
        "brand_model": "IKEA SAMLA 22 l",
        "name": "Kiste Weihnachtsdeko",
    },
    "place": {"kind": "place", "name": "Regal 2", "place_path": ("Keller",)},
}


def _pt(width: int) -> Medium:
    return Medium("pt", width_mm=width)


def _draw(medium: Medium, direction: LabelOrientation | None, **changes: Any) -> Image.Image:
    image = render_kept_label(
        facts(style=BAR, orientation=direction, **changes), ADDRESS, medium
    ).image
    return image.transpose(UNTURN) if medium.kind == "pt" else image


def _bar_rows(image: Image.Image) -> int:
    """How many rows from the top are a solid bar: black at both outer edges."""
    gray = image.convert("L")
    rows = 0
    while (
        rows < gray.height
        and gray.getpixel((0, rows)) == 0
        and gray.getpixel((gray.width - 1, rows)) == 0
    ):
        rows += 1
    return rows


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


@pytest.mark.parametrize("kind", KINDS)
class TestKindBarQl62:
    def test_the_kind_bar_is_a_solid_band_of_the_declared_height_and_the_code_is_white(
        self, kind: Kind, text_spy: list[Drawn]
    ) -> None:
        image = _draw(QL62, None, **KIND_FACTS[kind])
        assert image.width == 696 and _bar_rows(image) == BAR_QL_PX
        gray = image.convert("L")
        assert all(gray.getpixel((x, 0)) == 0 for x in range(gray.width))  # solid, edge to edge
        code = next(d for d in text_spy if d.text == PRINTED)
        assert code.fill == 255 and code.xy[1] < BAR_QL_PX  # white, inside the bar
        assert code.xy[0] > gray.width // 2  # the code at the right end, the symbol at the left
        bar = gray.crop((0, 0, gray.width, BAR_QL_PX))
        assert bar.point(lambda v: 255 if v > 128 else 0).getbbox() is not None  # white ink
        # the code is drawn nowhere else
        assert [d.text for d in text_spy].count(PRINTED) == 1

    def test_the_qr_is_6_dots_below_the_bar_with_name_and_path_to_its_right(
        self, kind: Kind, text_spy: list[Drawn]
    ) -> None:
        image = _draw(QL62, None, **KIND_FACTS[kind])
        assert decode(image) == [ADDRESS]
        box = qr_ink(image, 6)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * 6, 29 * 6)
        assert_whole_dots(image, box, 6)
        assert box[1] > BAR_QL_PX
        rest = [d for d in text_spy if d.text != PRINTED]
        assert rest and all(d.xy[0] >= box[2] for d in rest)
        assert all(BAR_QL_PX < d.xy[1] < image.height for d in rest)
        assert abs(image.height - 331) <= 30  # about 28 mm: 62 x 28


class TestKindBarVariantsAndRefusals:
    def test_the_kind_bar_is_the_automatic_across_label_on_ql_62(self) -> None:
        rendered = render_kept_label(facts(style=BAR), ADDRESS, QL62)
        assert rendered.variant.id == "kind_bar" and rendered.image.width == 696

    def test_a_container_third_line_is_brand_and_model_and_a_bare_place_has_two_lines(
        self, text_spy: list[Drawn]
    ) -> None:
        _draw(QL62, None, **KIND_FACTS["container"])
        assert [d.text for d in text_spy][-1] == "IKEA SAMLA 22 l"
        text_spy.clear()
        _draw(QL62, None, **{**KIND_FACTS["place"], "place_path": ()})
        assert [d.text for d in text_spy] == [PRINTED, "Regal 2"]


@pytest.mark.parametrize("kind", KINDS)
class TestKindBarStacked:
    def test_ql62_has_the_bar_on_top_then_the_qr_at_10_dots_then_name_and_path(
        self, kind: Kind, text_spy: list[Drawn]
    ) -> None:
        image = _draw(QL62, ACROSS, **KIND_FACTS[kind])
        assert image.width == 696 and _bar_rows(image) == BAR_STACKED_QL_PX
        assert decode(image) == [ADDRESS]
        box = qr_ink(image, 10)
        assert (box[2] - box[0], box[3] - box[1]) == (290, 290)
        assert_whole_dots(image, box, 10)
        assert box[1] > BAR_STACKED_QL_PX
        rest = [d for d in text_spy if d.text != PRINTED]
        assert rest and all(d.xy[1] >= box[3] for d in rest)  # name and path last
        assert next(d for d in text_spy if d.text == PRINTED).fill == 255

    @pytest.mark.parametrize(("tape", "dots"), [(24, 4), (18, 3)])
    def test_tape_has_the_bar_on_top_and_the_qr_across_the_printable_width(
        self, kind: Kind, tape: int, dots: int, text_spy: list[Drawn]
    ) -> None:
        printable = TAPE_GEOMETRY[tape].printable_px
        band = render_kept_label(
            facts(style=BAR, orientation=ACROSS, **KIND_FACTS[kind]), ADDRESS, _pt(tape)
        ).image
        assert band.height == printable  # the band
        image = band.transpose(UNTURN)
        assert image.width == printable and _bar_rows(image) == BAR_TAPE_PX
        assert decode(image) == [ADDRESS]
        box = qr_ink(image, dots)
        assert box[2] - box[0] == 29 * dots and box[1] > BAR_TAPE_PX
        code = next(d for d in text_spy if d.text == PRINTED)
        assert code.fill == 255 and code.size >= 18  # white, 2.5 mm em at the least
        # the symbol and the code both fit the bar: white ink on both sides of its middle
        bar = image.convert("L").crop((0, 0, printable, BAR_TAPE_PX))
        white = bar.point(lambda v: 255 if v > 128 else 0)
        left, right = (
            white.crop((0, 0, printable // 2, BAR_TAPE_PX)),
            white.crop((printable // 2, 0, printable, BAR_TAPE_PX)),
        )
        assert left.getbbox() is not None and right.getbbox() is not None
        assert ink_box(image)[2] <= printable
