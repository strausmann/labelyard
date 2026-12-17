# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The stacked Kept forms (QR code on top) on QL 62 and on 24 / 18 mm tape (1.9.0 P5b, #551,
spec 5.2): ``kept_stacked`` and ``kept_stacked_tape``, and what holds for every style's stacked
form. A stacked tape label is the band (height = the head's pins); ``_upright`` turns it back.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.integrations.kept.glyphs import PATH_SEPARATOR
from app.integrations.kept.styles import Medium
from app.schemas.kept_style import KeptStyle
from app.schemas.label_layout import LabelOrientation
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import render_kept_label
from app.services.kept_label.tape import TAPE_MAX_LENGTH_PX
from app.services.ql_layout import (
    ACROSS_MAX_LENGTH_PX,
    ALONG_MAX_LENGTH_PX,
    KEPT_ACROSS_MAX_LENGTH_PX,
)
from PIL import Image

from tests.unit.services.kept_label.conftest import (
    ADDRESS,
    PRINTED,
    WORST_NAMES,
    Drawn,
    assert_whole_dots,
    decode,
    facts,
    ink_box,
    qr_ink,
)

ACROSS = LabelOrientation.ACROSS
KEPT = KeptStyle.KEPT
QL62 = Medium("ql", width_mm=62)
UNTURN = Image.Transpose.ROTATE_270


def _pt(width: int) -> Medium:
    return Medium("pt", width_mm=width)


def _draw(medium: Medium, style: KeptStyle, **changes: Any) -> Image.Image:
    """The stacked label as the renderer returns it (tape: the band)."""
    return render_kept_label(
        facts(style=style, orientation=ACROSS, **changes), ADDRESS, medium
    ).image


def _upright(medium: Medium, style: KeptStyle, **changes: Any) -> Image.Image:
    """The stacked label upright: a tape band turned back."""
    image = _draw(medium, style, **changes)
    return image.transpose(UNTURN) if medium.kind == "pt" else image


def name_lines_of(spy: list[Drawn]) -> list[str]:
    """The lines drawn in the size of the name (the second text of a stacked label)."""
    return [d.text for d in spy if d.size == spy[1].size]


def _texts(spy: list[Drawn]) -> list[str]:
    return [d.text for d in spy]


class TestKeptStackedOnQl62:
    def test_the_qr_is_on_top_at_12_dots_then_code_name_and_path_below_it(
        self, text_spy: list[Drawn]
    ) -> None:
        image = _draw(QL62, KEPT)
        assert image.width == 696 and decode(image) == [ADDRESS]
        box = qr_ink(image, 12)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * 12, 29 * 12)
        assert_whole_dots(image, box, 12)
        assert _texts(text_spy) == [
            PRINTED,
            "Cordless drill",
            PATH_SEPARATOR.join(("Basement", "Workshop", "Shelf 2")),
        ]
        code, name, path = text_spy
        assert box[3] <= code.xy[1] < name.xy[1] < path.xy[1]
        assert code.xy[0] == name.xy[0] == path.xy[0]  # left aligned, as the mockup draws it
        assert code.size > name.size > path.size  # the code leads, bold and largest

    def test_a_container_shows_brand_and_model_as_the_third_line(
        self, text_spy: list[Drawn]
    ) -> None:
        _draw(QL62, KEPT, kind="container", place_path=(), brand_model="IKEA SAMLA 22 l")
        assert _texts(text_spy)[-1] == "IKEA SAMLA 22 l"

    def test_a_place_without_a_path_has_code_and_name_only(self, text_spy: list[Drawn]) -> None:
        image = _draw(QL62, KEPT, kind="place", name="Shelf 2", place_path=())
        assert _texts(text_spy) == [PRINTED, "Shelf 2"] and decode(image) == [ADDRESS]

    def test_a_stacked_ql62_label_is_not_cut_at_50_mm_and_keeps_its_qr_size(
        self, text_spy: list[Drawn]
    ) -> None:
        long_path = tuple(f"Step number {n} of the long path" for n in range(1, 9))
        image = _draw(
            QL62, KEPT, name="Cordless drill with a very long name " * 6, place_path=long_path
        )
        assert ACROSS_MAX_LENGTH_PX < image.height <= KEPT_ACROSS_MAX_LENGTH_PX
        assert KEPT_ACROSS_MAX_LENGTH_PX == ALONG_MAX_LENGTH_PX
        assert len(name_lines_of(text_spy)) == 2  # the name keeps both lines: nothing was cut
        assert decode(image) == [ADDRESS]
        box = qr_ink(image, 12)
        assert box[2] - box[0] == 29 * 12
        assert name_lines_of(text_spy)[-1].endswith("…")  # the name ends in an ellipsis

    def test_a_huge_name_is_cut_with_an_ellipsis_and_never_grows_past_the_cap(self) -> None:
        image = _draw(QL62, KEPT, name="word " * 2000)
        assert image.height <= KEPT_ACROSS_MAX_LENGTH_PX
        assert decode(image) == [ADDRESS]


@pytest.mark.parametrize(("tape", "dots", "width"), [(24, 4, 128), (18, 3, 112)])
class TestKeptStackedOnTape:
    def test_the_qr_is_across_the_width_then_code_name_and_path(
        self, tape: int, dots: int, width: int, text_spy: list[Drawn]
    ) -> None:
        image = _upright(_pt(tape), KEPT)
        assert image.width == width == TAPE_GEOMETRY[tape].printable_px
        assert decode(image) == [ADDRESS]
        box = qr_ink(image, dots)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * dots, 29 * dots)
        assert_whole_dots(image, box, dots)
        assert box[0] == (width - 29 * dots) // 2  # centred across the tape
        assert _texts(text_spy)[0] == PRINTED
        assert text_spy[0].xy[1] >= box[3]  # the code below the QR code
        assert text_spy[1].xy[1] > text_spy[0].xy[1]
        assert min(d.size for d in text_spy) >= 18  # 2.5 mm em at 180 dpi

    def test_the_length_follows_the_content(self, tape: int, dots: int, width: int) -> None:
        short = _upright(_pt(tape), KEPT, name="Drill", place_path=())
        long = _upright(_pt(tape), KEPT, name="Cordless drill " * 6)
        assert short.width == long.width == width
        assert short.height < long.height <= TAPE_MAX_LENGTH_PX

    def test_nothing_is_inked_outside_the_printable_width(
        self, tape: int, dots: int, width: int
    ) -> None:
        for name in WORST_NAMES.values():
            image = _upright(_pt(tape), KEPT, name=name)
            ink = ink_box(image)
            assert ink[0] >= 0 and ink[2] <= width and decode(image) == [ADDRESS]
