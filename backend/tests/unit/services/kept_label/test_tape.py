# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept style on P-touch tape: 24 to 3.5 mm (1.9.0 P5b, #551, plan Task 6).

The QR code is read back from the rendered bitmap (what a phone would scan) and measured in dots;
no test compares pixels with a golden image of a font.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.integrations.kept.styles import Medium, resolve_variant
from app.printer_backends.exceptions import (
    ContentTypeDataMismatchError,
    QrPayloadTooLongError,
    UnsupportedTapeError,
)
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import draw, render_kept_label
from app.services.kept_label.tape import MIN_EM_PX, TAPE_MAX_LENGTH_PX, render_tape
from app.services.layout_engine import LayoutEngine
from PIL import Image

from tests.unit.services.kept_label.conftest import (
    ADDRESS,
    CODE,
    PATH_TEXT,
    PRINTED,
    WORST_NAMES,
    assert_whole_dots,
    data,
    decode,
    facts,
    ink_box,
)

ENGINE = LayoutEngine()
NON_BREAKING_HYPHEN = chr(0x2011)
WIDTHS = (24, 18, 12, 9, 6, 4)  # 4 is the 3.5 mm tape


def _pt(width: int) -> Medium:
    return Medium("pt", width_mm=width)


def _render(width: int, **changes: Any) -> Image.Image:
    return ENGINE.render(width, ContentType.KEPT_LABEL, data(facts(**changes)))


@pytest.fixture
def drawn(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """Every text drawn through ``draw.text_line``: (text, em size in dots)."""
    calls: list[tuple[str, int]] = []
    real = draw.text_line

    def spy(pen: Any, xy: tuple[int, int], text: str, face: Any) -> None:
        calls.append((text, int(face.size)))
        real(pen, xy, text, face)

    monkeypatch.setattr(draw, "text_line", spy)
    return calls


class TestStrip:
    @pytest.mark.parametrize("width", WIDTHS)
    def test_the_image_is_the_pt_band_as_high_as_the_printable_pins(self, width: int) -> None:
        image = _render(width)
        assert image.height == TAPE_GEOMETRY[width].printable_px
        assert image.mode == "1"

    @pytest.mark.parametrize(
        ("width", "variant"),
        [
            (24, "kept_tape"),
            (18, "kept_tape"),
            (12, "kept_tape_12"),
            (9, "kept_tape_9_short"),
            (6, "one_line_short_6"),
            (4, "text_only_3_5"),
        ],
    )
    def test_the_variant_of_each_tape_is_drawn(self, width: int, variant: str) -> None:
        rendered = render_kept_label(facts(), ADDRESS, _pt(width))
        assert rendered.variant.id == variant

    def test_the_length_follows_the_content(self) -> None:
        short, long = _render(24, name="Drill"), _render(24, name="Cordless drill " * 4)
        assert short.width < long.width <= TAPE_MAX_LENGTH_PX

    @pytest.mark.parametrize(("width", "dots"), [(24, 4), (18, 3)])
    def test_18_and_24_mm_use_the_modules_of_spec_5_2(self, width: int, dots: int) -> None:
        assert len(ADDRESS) == 37
        image = _render(width)
        assert decode(image) == [ADDRESS]
        left = (dots * 29 + 12) // 1  # the symbol and its margin; the text starts further right
        box = ink_box(image, (0, 0, left, image.height))
        assert box[2] - box[0] == 29 * dots  # version 3: 29 modules
        assert_whole_dots(image, box, dots)
        assert box[1] >= 1 and image.height - box[3] >= 1

    def test_12_mm_uses_2_dots_per_module(self) -> None:
        image = _render(12)
        assert decode(image) == [ADDRESS]
        box = ink_box(image, (0, 0, 66, image.height))
        assert box[2] - box[0] == 29 * 2
        assert_whole_dots(image, box, 2)

    def test_a_shorter_address_keeps_the_module_size(self) -> None:
        image = render_kept_label(facts(), "https://k.example.invalid/l/K7D2QX", _pt(18)).image
        assert decode(image) == ["https://k.example.invalid/l/K7D2QX"]
        box = ink_box(image, (0, 0, 80, image.height))
        assert (box[2] - box[0]) % 3 == 0 and (box[2] - box[0]) // 3 in (25, 29)  # v2 or v3
        assert_whole_dots(image, box, 3)

    @pytest.mark.parametrize("width", (24, 18, 12))
    def test_an_address_that_does_not_fit_version_3_is_refused_never_shrunk(
        self, width: int
    ) -> None:
        too_long = ADDRESS + "/a-much-longer-path-that-needs-version-four"
        with pytest.raises(QrPayloadTooLongError):
            render_kept_label(facts(), too_long, _pt(width))

    def test_the_address_is_required_where_the_variant_carries_it(self) -> None:
        with pytest.raises(ContentTypeDataMismatchError):
            render_kept_label(facts(), None, _pt(24))


class TestNarrow:
    def test_9_mm_qr_decodes_to_the_bare_code_at_2_dots_per_module(self) -> None:
        image = _render(9)
        assert decode(image) == [CODE]
        box = ink_box(image, (0, 0, 46, image.height))
        assert (box[2] - box[0], box[3] - box[1]) == (21 * 2, 21 * 2)  # version 1
        assert_whole_dots(image, box, 2)

    def test_9_mm_needs_no_address(self) -> None:
        image = render_kept_label(facts(), None, _pt(9)).image
        assert decode(image) == [CODE]

    def test_the_gap_between_the_qr_and_the_text_on_24_mm_is_four_modules(self) -> None:
        image = _render(24)
        qr = ink_box(image, (0, 0, 122, image.height))
        text = ink_box(image, (qr[2] + 1, 0, image.width, image.height))
        assert text[0] - qr[2] >= 4 * 4  # 4 modules of 4 dots

    def test_the_full_address_on_9_mm_would_not_decode_to_the_bare_code(self) -> None:
        # Counter-test: the symbol of the address at 2 dots is a different payload (and version 3
        # needs 58 dots of the 50): the bare code is what makes the 9 mm tape readable.
        assert draw.build_tape_qr(ADDRESS, 2).width == 58 > 50
        assert decode(_render(9)) != [ADDRESS]

    def test_6_mm_qr_is_version_1_at_1_dot_per_module_and_decodes(self) -> None:
        image = _render(6)
        assert decode(image) == [CODE]
        box = ink_box(image, (0, 0, 26, image.height))
        assert (box[2] - box[0], box[3] - box[1]) == (21, 21)
        assert_whole_dots(image, box, 1)

    def test_6_mm_prints_the_name_large_and_the_code_after_it_as_drawn(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        _render(6)
        assert sorted(drawn) == sorted([("Cordless drill", 23), (PRINTED, 18)])  # 3.2 and 2.5 mm

    def test_9_mm_kept_style_has_two_lines_code_over_name_as_drawn(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        image = _render(9)
        assert [text for text, _ in drawn] == [PRINTED, "Cordless drill"]
        box = ink_box(image)
        assert box[1] >= 1 and image.height - box[3] >= 1  # 2 x 24 dots fit the 50

    def test_3_5_mm_has_no_qr_and_the_text_starts_at_the_front(self) -> None:
        image = _render(4)
        assert decode(image) == []
        assert ink_box(image)[0] <= 4  # a margin of a few dots, no QR box before the text

    def test_name_first_on_9_mm_is_text_only(self) -> None:
        image = _render(9, style=KeptStyle.NAME_FIRST)
        variant = resolve_variant(KeptStyle.NAME_FIRST, None, "thing", _pt(9))
        assert variant.id == "text_only_9"
        assert decode(image) == []
        assert ink_box(image)[0] <= 4

    def test_3_5_mm_prints_the_code_and_the_name_on_one_line(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        _render(4, style=KeptStyle.NAME_FIRST)
        assert [text for text, _ in drawn] == [PRINTED, "Cordless drill"]

    def test_text_only_9_mm_has_the_name_large_over_the_path_and_the_code(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        image = _render(9, style=KeptStyle.NAME_FIRST)
        assert drawn == [("Cordless drill", 23), (PATH_TEXT, 18), (PRINTED, 18)]
        box = ink_box(image)
        assert box[1] >= 1 and image.height - box[3] >= 1
        assert 23 / (180 / 25.4) >= 3.1  # the name is about 3.2 mm em

    def test_text_only_9_mm_of_a_container_shows_brand_and_model_before_the_code(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        _render(
            9,
            style=KeptStyle.NAME_FIRST,
            kind="container",
            name="Cable box",
            brand_model="Acme CB-14",
            place_path=(),
        )
        assert [text for text, _ in drawn] == ["Cable box", "Acme CB-14", PRINTED]


class TestRightMargin:
    @pytest.mark.parametrize("width", (6, 4))
    def test_one_line_strips_end_with_the_margin_not_a_gap(self, width: int) -> None:
        image = _render(width)
        assert image.width - ink_box(image)[2] <= 2 + 1  # margin_px 2, one dot of side bearing
        long = _render(width, name="Cordless drill " * 20)  # the ellipsized strip too
        assert long.width - ink_box(long)[2] <= 2 + 1

    @pytest.mark.parametrize("width", (9, 12, 18, 24))
    def test_text_strips_end_with_their_margin(self, width: int) -> None:
        image = _render(width)
        assert image.width - ink_box(image)[2] <= 6 + 1  # the largest margin_px of the strips


class TestTwelve:
    def test_12_mm_with_and_without_a_path_has_three_or_two_lines(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        _render(12)
        assert [t for t, _ in drawn][0:2] == [PRINTED, "Cordless drill"]
        assert len(drawn) == 3
        drawn.clear()
        _render(12, place_path=())
        assert [text for text, _ in drawn] == [PRINTED, "Cordless drill"]

    def test_a_container_prints_brand_and_model_as_the_third_line_as_drawn(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        _render(12, kind="container", name="Cable box", brand_model="Acme CB-14", place_path=())
        assert [text for text, _ in drawn] == [PRINTED, "Cable box", "Acme CB-14"]

    def test_a_container_without_brand_and_model_has_two_lines(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        _render(12, kind="container", name="Cable box", brand_model=None, place_path=())
        assert [text for text, _ in drawn] == [PRINTED, "Cable box"]

    def test_three_lines_fit_inside_the_70_dots(self) -> None:
        image = _render(12)
        box = ink_box(image)
        assert box[1] >= 1 and image.height - box[3] >= 1


class TestText:
    @pytest.mark.parametrize("width", WIDTHS)
    def test_text_is_at_least_2_5_mm_em_on_every_tape(
        self, width: int, drawn: list[tuple[str, int]]
    ) -> None:
        _render(width)
        assert drawn, "nothing was drawn"
        assert min(size for _, size in drawn) >= MIN_EM_PX
        assert MIN_EM_PX / (180 / 25.4) >= 2.5  # 180 dpi: 18 dots are 2.54 mm

    @pytest.mark.parametrize("width", WIDTHS)
    @pytest.mark.parametrize("name", list(WORST_NAMES.values()))
    def test_a_long_name_never_overflows_the_strip_height(self, width: int, name: str) -> None:
        image = _render(width, name=name)
        height = TAPE_GEOMETRY[width].printable_px
        assert image.height == height
        box = ink_box(image)
        assert box[1] >= 1 and height - box[3] >= 1, "ink touches the edge of the band"
        assert image.width <= TAPE_MAX_LENGTH_PX

    @pytest.mark.parametrize("width", WIDTHS)
    def test_the_code_in_every_tape_variant_uses_the_ascii_hyphen(
        self, width: int, drawn: list[tuple[str, int]]
    ) -> None:
        image = _render(width)
        shown = [text for text, _ in drawn if text.startswith(CODE[:3])]
        assert not any(NON_BREAKING_HYPHEN in text for text, _ in drawn)
        assert shown == [PRINTED] and "-" in shown[0]
        if width in (9, 6):  # the QR code holds the bare ASCII code
            assert decode(image) == [CODE]

    @pytest.mark.parametrize("width", WIDTHS)
    def test_characters_the_font_lacks_print_as_a_question_mark(
        self, width: int, drawn: list[tuple[str, int]]
    ) -> None:
        _render(width, name="Tool \N{TOOLBOX} box")
        assert not any("\N{TOOLBOX}" in text for text, _ in drawn)


class TestDispatch:
    def test_a_variant_the_width_does_not_carry_is_refused(self) -> None:
        variant = resolve_variant(KeptStyle.KEPT, None, "thing", _pt(12))
        with pytest.raises(UnsupportedTapeError):
            render_tape(facts(), ADDRESS, variant, 24)
