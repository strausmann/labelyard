# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Tower (1.9.0 P5b, #551, spec 5.2): stacked by nature, the QR code on top, then name, path
and code, all centred. ``tower`` (QL 62), ``tower_ql29`` (29 mm roll) and ``tower_tape`` (24 and
18 mm; the band turn applies)."""

from __future__ import annotations

from typing import Any

import pytest
from app.integrations.kept.glyphs import PATH_SEPARATOR
from app.integrations.kept.styles import Medium
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_layout import LabelOrientation
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import render_kept_label
from app.services.layout_engine import LayoutEngine
from PIL import Image

from tests.unit.services.kept_label.conftest import (
    ADDRESS,
    PRINTED,
    WORST_NAMES,
    Drawn,
    assert_whole_dots,
    data,
    decode,
    facts,
    ink_box,
    qr_ink,
)

TOWER = KeptStyle.TOWER
QL62, QL29 = Medium("ql", width_mm=62), Medium("ql", width_mm=29)
UNTURN = Image.Transpose.ROTATE_270


def _pt(width: int) -> Medium:
    return Medium("pt", width_mm=width)


def _draw(medium: Medium, **changes: Any) -> Image.Image:
    """The Tower with no direction chosen: the Tower is across also with Automatic."""
    image = render_kept_label(facts(style=TOWER, **changes), ADDRESS, medium).image
    return image.transpose(UNTURN) if medium.kind == "pt" else image


def _centre(d: Drawn, width: int, text_width: int) -> float:
    return d.xy[0] + text_width / 2 - width / 2


class TestTowerQl62:
    def test_tower_qr_is_centred_on_top_and_decodes(self, text_spy: list[Drawn]) -> None:
        image = _draw(QL62)
        assert image.width == 696 and decode(image) == [ADDRESS]
        box = qr_ink(image, 12)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * 12, 29 * 12)
        assert_whole_dots(image, box, 12)
        assert abs((box[0] + box[2]) / 2 - 696 / 2) <= 1  # centred across the roll
        assert box[1] < 60  # on top
        # then name, path and code below it, in that order
        path = PATH_SEPARATOR.join(("Basement", "Workshop", "Shelf 2"))
        assert [d.text for d in text_spy] == ["Cordless drill", path, PRINTED]
        assert all(d.xy[1] >= box[3] for d in text_spy)
        assert text_spy[0].xy[1] < text_spy[1].xy[1] < text_spy[2].xy[1]
        assert text_spy[0].size > text_spy[2].size > text_spy[1].size

    def test_the_text_is_centred(self, text_spy: list[Drawn]) -> None:
        image = _draw(QL62)
        for d in text_spy:
            row = ink_box(image, (0, d.xy[1], image.width, d.xy[1] + d.size))
            assert abs((row[0] + row[2]) / 2 - image.width / 2) <= 6, d.text

    def test_the_label_is_about_62_x_64_mm_and_follows_the_content(self) -> None:
        one = _draw(QL62, name="Drill")
        two = _draw(QL62, name="Cordless drill with a very long name " * 4)
        assert 600 < one.height < 800  # 64 mm is 756 dots
        assert one.height < two.height

    def test_a_container_and_a_place(self, text_spy: list[Drawn]) -> None:
        _draw(QL62, kind="container", name="Kiste", place_path=(), brand_model="IKEA SAMLA 22 l")
        assert [d.text for d in text_spy] == ["Kiste", "IKEA SAMLA 22 l", PRINTED]
        text_spy.clear()
        _draw(QL62, kind="place", name="Regal 2", place_path=())
        assert [d.text for d in text_spy] == ["Regal 2", PRINTED]


class TestTowerQl29:
    def test_tower_on_ql29_keeps_the_last_two_steps_of_the_path_and_is_across_on_a_roll_without_an_across_layout(  # noqa: E501
        self, text_spy: list[Drawn]
    ) -> None:
        deep = ("Home", "Basement", "Workshop", "Wall", "Shelf 2")
        # the engine draws it although TAPE_GEOMETRY has no 29 mm entry
        image = LayoutEngine().render(
            29, ContentType.KEPT_LABEL, data(facts(style=TOWER, place_path=deep))
        )
        assert image.width == 306 and decode(image) == [ADDRESS]
        box = qr_ink(image, 8)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * 8, 29 * 8)
        assert_whole_dots(image, box, 8)
        path = next(d.text for d in text_spy if d.size == min(t.size for t in text_spy))
        assert path.endswith(f"Wall{PATH_SEPARATOR}Shelf 2")
        assert "Basement" not in path and "Home" not in path  # only the last two steps
        assert next(d.text for d in text_spy) == "Cordless drill"
        assert text_spy[-1].text == PRINTED
        rendered = render_kept_label(facts(style=TOWER), ADDRESS, QL29)
        assert rendered.variant.id == "tower_ql29" and rendered.image.height > 306

    def test_the_path_stays_on_one_line_however_long(self, text_spy: list[Drawn]) -> None:
        image = _draw(
            QL29, place_path=("A very long first step name " * 3, "Another long one " * 3)
        )
        small = [d for d in text_spy if d.size == min(t.size for t in text_spy)]
        assert len(small) == 1 and decode(image) == [ADDRESS]
        assert ink_box(image)[2] <= image.width


@pytest.mark.parametrize(("tape", "dots"), [(24, 4), (18, 3)])
class TestTowerTape:
    def test_the_qr_is_across_the_printable_width_then_name_path_and_code(
        self, tape: int, dots: int, text_spy: list[Drawn]
    ) -> None:
        printable = TAPE_GEOMETRY[tape].printable_px
        band = render_kept_label(facts(style=TOWER), ADDRESS, _pt(tape)).image
        assert band.height == printable  # the band
        image = band.transpose(UNTURN)
        assert image.width == printable and decode(image) == [ADDRESS]
        box = qr_ink(image, dots)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * dots, 29 * dots)
        assert box[0] == (printable - 29 * dots) // 2  # centred
        assert text_spy[0].text.startswith("Cordless") and text_spy[-1].text == PRINTED
        assert min(d.size for d in text_spy) >= 18  # 2.5 mm em

    def test_nothing_is_inked_outside_the_printable_width(self, tape: int, dots: int) -> None:
        for name in WORST_NAMES.values():
            image = _draw(_pt(tape), name=name)
            assert ink_box(image)[2] <= image.width and decode(image) == [ADDRESS]


def test_a_tower_across_is_the_same_as_automatic() -> None:
    auto = render_kept_label(facts(style=TOWER), ADDRESS, QL62)
    chosen = render_kept_label(
        facts(style=TOWER, orientation=LabelOrientation.ACROSS), ADDRESS, QL62
    )
    assert auto.image.tobytes() == chosen.image.tobytes()
