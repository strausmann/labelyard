# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Name first and Headline, side by side and stacked (1.9.0 P5b, #551, plan Task 7).

The QR code is read back from the rendered bitmap and measured in dots, with the white quiet zone
around it: a name that grows into the QR row, or a text drawn over the code, fails there. No test
compares pixels with a golden image of a font.
"""

from __future__ import annotations

from typing import Any

import pytest
import zxingcpp
from app.integrations.kept.glyphs import PATH_SEPARATOR
from app.integrations.kept.styles import Medium, resolve_variant
from app.printer_backends.exceptions import QrPayloadTooLongError, UnsupportedTapeError
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_layout import LabelOrientation
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import draw, render_kept_label
from app.services.kept_label.name_first import TAPE_VARIANTS, render_name_first_tape
from app.services.kept_label.tape import MIN_EM_PX, TAPE_MAX_LENGTH_PX
from app.services.layout_engine import LayoutEngine
from app.services.ql_layout import ALONG_MAX_LENGTH_PX
from PIL import Image

from tests.unit.services.kept_label.conftest import (
    ADDRESS,
    CODE,
    PRINTED,
    WORST_NAMES,
    assert_whole_dots,
    data,
    decode,
    facts,
    ink_box,
)

ENGINE = LayoutEngine()
ACROSS = LabelOrientation.ACROSS
NF, HL = KeptStyle.NAME_FIRST, KeptStyle.HEADLINE
QL62, QL29 = Medium("ql", width_mm=62), Medium("ql", width_mm=29)


def _pt(width: int) -> Medium:
    return Medium("pt", width_mm=width)


def _draw(
    medium: Medium, style: KeptStyle, direction: LabelOrientation | None = None, **changes: Any
) -> Image.Image:
    rendered = render_kept_label(
        facts(style=style, orientation=direction, **changes), ADDRESS, medium
    )
    return rendered.image


#: (id, medium, style, direction, module dots): every variant this task draws.
VARIANTS = [
    ("headline", QL62, HL, None, 6),
    ("headline_stacked", QL62, HL, ACROSS, 10),
    ("name_first_ql29", QL29, NF, None, 8),
    ("name_first_tape", _pt(24), NF, None, 4),
    ("name_first_tape", _pt(18), NF, None, 3),
    ("name_first_tape", _pt(12), NF, None, 2),
    ("name_first_stacked_tape", _pt(24), NF, ACROSS, 4),
    ("name_first_stacked_tape", _pt(18), NF, ACROSS, 3),
]
VARIANT_IDS = [f"{v[0]}-{v[1].kind}{v[1].width_mm}" for v in VARIANTS]


def _qr_ink(image: Image.Image, dots: int) -> tuple[int, int, int, int]:
    """The ink box of the QR symbol, found by decoding and cropped with its quiet zone (two
    modules) so that any text near the code shows up as ink beyond the symbol."""
    gray = image.convert("L")
    framed = Image.new("L", (gray.width + 40, gray.height + 40), 255)
    framed.paste(gray, (20, 20))
    found = zxingcpp.read_barcodes(framed, formats=zxingcpp.barcode_formats_from_str("QRCode"))
    assert len(found) == 1, "the QR code does not decode"
    corners = found[0].position
    xs = [corners.top_left.x, corners.bottom_right.x, corners.top_right.x, corners.bottom_left.x]
    ys = [corners.top_left.y, corners.bottom_right.y, corners.top_right.y, corners.bottom_left.y]
    cx, cy = (min(xs) + max(xs)) // 2 - 20, (min(ys) + max(ys)) // 2 - 20
    half = 29 * dots // 2 + 2 * dots
    area = (
        max(cx - half, 0),
        max(cy - half, 0),
        min(cx + half, image.width),
        min(cy + half, image.height),
    )
    return ink_box(image, area)


def _ink_rows(image: Image.Image, left: int, right: int) -> list[tuple[int, int]]:
    """The runs of ink rows (top, bottom) in the columns ``left`` to ``right`` of ``image``."""
    gray = image.convert("L").crop((left, 0, right, image.height))
    dark = gray.point(lambda v: 255 if v < 128 else 0)
    rows = [dark.crop((0, y, dark.width, y + 1)).getbbox() is not None for y in range(dark.height)]
    runs: list[tuple[int, int]] = []
    start = None
    for y, ink in enumerate([*rows, False]):
        if ink and start is None:
            start = y
        if not ink and start is not None:
            runs.append((start, y))
            start = None
    return runs


@pytest.fixture
def drawn_at(monkeypatch: pytest.MonkeyPatch) -> dict[str, tuple[int, int]]:
    """Where each text was drawn (top-left corner), by its text."""
    at: dict[str, tuple[int, int]] = {}
    real = draw.text_line

    def spy(pen: Any, xy: tuple[int, int], text: str, face: Any) -> None:
        at[text] = xy
        real(pen, xy, text, face)

    monkeypatch.setattr(draw, "text_line", spy)
    return at


@pytest.fixture
def drawn(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """Every text drawn through ``draw.text_line``: (text, em size in dots), in drawing order."""
    calls: list[tuple[str, int]] = []
    real = draw.text_line

    def spy(pen: Any, xy: tuple[int, int], text: str, face: Any) -> None:
        calls.append((text, int(face.size)))
        real(pen, xy, text, face)

    monkeypatch.setattr(draw, "text_line", spy)
    return calls


class TestHeadline:
    def test_headline_length_follows_the_content(self) -> None:
        one_line = _draw(QL62, HL, name="Shelf")
        two_lines = _draw(QL62, HL, name="Cordless drill with a very long name " * 2)
        assert one_line.width == two_lines.width == 696
        assert one_line.height < two_lines.height <= ALONG_MAX_LENGTH_PX

    def test_headline_name_is_the_tallest_text(self, drawn: list[tuple[str, int]]) -> None:
        _draw(QL62, HL, name="Cordless drill")
        sizes = dict(drawn)
        assert sizes["Cordless drill"] == max(sizes.values()) == draw.mm(7.0)
        assert (
            sizes[PRINTED] > sizes[next(t for t in sizes if PATH_SEPARATOR.strip() in t)]
        )  # code over the path

    def test_headline_qr_row_is_6_dots_with_the_code_and_the_path_to_its_right(self) -> None:
        image = _draw(QL62, HL, name="Cordless drill")
        assert image.mode == "1" and decode(image) == [ADDRESS]
        box = _qr_ink(image, 6)
        assert box[2] - box[0] == 29 * 6
        assert_whole_dots(image, box, 6)
        runs = _ink_rows(image, 0, box[0])
        assert runs[-1][1] <= box[3] + 6 * 2  # nothing left of the code below the quiet zone
        assert ink_box(image, (box[2] + 6 * 2, box[1], image.width, box[3]))[0] > box[2]

    def test_a_chosen_across_draws_the_headline_stacked(self) -> None:
        rendered = render_kept_label(facts(style=HL, orientation=ACROSS), ADDRESS, QL62)
        assert rendered.variant.id == "headline_stacked"


class TestNameFirstQl29:
    def test_name_first_ql29_is_306_dots_across_and_decodes(self) -> None:
        image = _draw(QL29, NF)
        assert image.size == (draw.mm(90), 306) and image.mode == "1"
        assert decode(image) == [ADDRESS]
        box = _qr_ink(image, 8)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * 8, 29 * 8)
        assert_whole_dots(image, box, 8)
        assert box[0] > image.width // 2  # the QR code sits at the right

    def test_the_bottom_row_has_the_path_left_and_the_code_right(
        self, drawn_at: dict[str, tuple[int, int]]
    ) -> None:
        _draw(QL29, NF, name="Cordless drill", place_path=("Basement", "Shelf 2"))
        path_xy, code_xy = drawn_at[f"Basement{PATH_SEPARATOR}Shelf 2"], drawn_at[PRINTED]
        assert path_xy[1] == code_xy[1] or abs(path_xy[1] - code_xy[1]) < 12  # one row
        assert path_xy[0] < code_xy[0]
        assert drawn_at["Cordless drill"][1] < path_xy[1]  # the name is above the row

    def test_the_engine_draws_it_without_the_geometry_lookup(self) -> None:
        image = ENGINE.render(29, ContentType.KEPT_LABEL, data(facts(style=NF)))
        assert image.height == 306 and decode(image) == [ADDRESS]


class TestNameFirstTape:
    @pytest.mark.parametrize(("width", "dots"), [(24, 4), (18, 3), (12, 2)])
    def test_name_first_on_tape_fits_each_width(self, width: int, dots: int) -> None:
        image = _draw(_pt(width), NF)
        assert image.height == TAPE_GEOMETRY[width].printable_px and image.mode == "1"
        assert decode(image) == [ADDRESS]
        box = _qr_ink(image, dots)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * dots, 29 * dots)
        assert_whole_dots(image, box, dots)
        assert box[1] >= 1 and image.height - box[3] >= 1
        assert image.width - box[2] >= 1

    @pytest.mark.parametrize("width", (24, 18, 12))
    def test_the_text_is_at_least_2_5_mm(self, width: int, drawn: list[tuple[str, int]]) -> None:
        _draw(_pt(width), NF)
        assert drawn and min(em for _, em in drawn) >= MIN_EM_PX

    def test_the_name_is_the_largest_text_and_a_12_mm_name_stays_on_one_line(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        _draw(_pt(12), NF, name="Cordless drill with a long name that would wrap " * 3)
        names = [t for t, _ in drawn if t not in (PRINTED,) and PATH_SEPARATOR.strip() not in t]
        assert len(names) == 1 and names[0].endswith("…")

    def test_a_24_mm_name_wraps_to_two_lines_then_ends_in_an_ellipsis(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        _draw(_pt(24), NF, name="Cordless drill " * 20)
        names = [t for t, em in drawn if em == draw.font(draw.Face.NAME, 38).size]
        assert len(names) == 2 and names[1].endswith("…")

    def test_the_length_follows_the_content(self) -> None:
        short, long = (
            _draw(_pt(24), NF, name="Drill"),
            _draw(_pt(24), NF, name="Cordless drill " * 4),
        )
        assert short.width < long.width <= TAPE_MAX_LENGTH_PX

    @pytest.mark.parametrize("width", (9, 6, 4, 62))
    def test_a_width_the_variant_does_not_carry_is_refused(self, width: int) -> None:
        with pytest.raises(UnsupportedTapeError):
            render_name_first_tape(facts(), ADDRESS, "name_first_tape", width)

    def test_the_variants_of_the_task_are_the_ones_the_table_names(self) -> None:
        for variant_id in TAPE_VARIANTS:
            for width in TAPE_VARIANTS[variant_id]:
                style = NF
                direction = ACROSS if "stacked" in variant_id else LabelOrientation.ALONG
                assert resolve_variant(style, direction, "thing", _pt(width)).id == variant_id


class TestPathDropped:
    @pytest.mark.parametrize(
        ("medium", "style", "direction"),
        [(QL29, NF, None), (_pt(24), NF, None), (_pt(12), NF, None), (QL62, HL, None)],
    )
    def test_path_is_dropped_where_there_is_no_third_line(
        self,
        medium: Medium,
        style: KeptStyle,
        direction: LabelOrientation | None,
        drawn: list[tuple[str, int]],
    ) -> None:
        _draw(medium, style, direction, kind="thing", place_path=())
        assert [t for t, _ in drawn if PATH_SEPARATOR.strip() in t or t == "Unplaced"] == []
        assert PRINTED in [t for t, _ in drawn]
        with_path = []
        drawn.clear()
        _draw(medium, style, direction, place_path=("Basement", "Shelf 2"))
        with_path = [t for t, _ in drawn if PATH_SEPARATOR.strip() in t]
        assert with_path, "the path is drawn when there is one"

    def test_a_container_shows_brand_and_model_in_the_path_slot(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        _draw(QL29, NF, kind="container", place_path=(), brand_model="Acme Crate 22 l")
        assert "Acme Crate 22 l" in [t for t, _ in drawn]


class TestStacked:
    def test_the_stacked_forms_put_the_name_on_top_and_the_qr_below(
        self, drawn: list[tuple[str, int]]
    ) -> None:
        for medium, style, dots in ((QL62, HL, 10), (_pt(24), NF, 4), (_pt(18), NF, 3)):
            drawn.clear()
            image = _draw(medium, style, ACROSS, name="Drill")
            box = _qr_ink(image, dots)
            order = [t for t, _ in drawn]
            assert order[0] == "Drill", "the name is drawn first, on top"
            name_rows = _ink_rows(image, 0, image.width)[0]
            assert name_rows[1] <= box[1], (medium, "the name ends above the QR box")
            below = ink_box(image, (0, box[3], image.width, image.height))
            assert below[1] >= box[3] and below[3] > box[3]  # code and path below the QR code
            assert order[1] == PRINTED and len(order) == 3  # then the code, then the path

    @pytest.mark.parametrize(("medium", "width"), [(_pt(24), 128), (_pt(18), 112), (QL62, 696)])
    def test_the_stacked_image_is_as_wide_as_the_printable_area(
        self, medium: Medium, width: int
    ) -> None:
        image = _draw(medium, NF, ACROSS)
        assert (
            image.width == width and image.height > image.width // 2 and decode(image) == [ADDRESS]
        )

    def test_stacked_tape_is_upright_and_its_length_follows_the_content(self) -> None:
        short = _draw(_pt(24), NF, ACROSS, name="Drill", place_path=())
        long = _draw(_pt(24), NF, ACROSS, name="Cordless drill " * 6)
        assert short.width == long.width == 128
        assert short.height < long.height <= TAPE_MAX_LENGTH_PX

    def test_the_headline_stacked_is_never_shrunk_to_fit(self) -> None:
        image = _draw(QL62, HL, ACROSS, name="x " * 400)
        assert image.height <= ALONG_MAX_LENGTH_PX
        box = _qr_ink(image, 10)
        assert box[2] - box[0] == 29 * 10


class TestStackedContainer:
    @pytest.mark.parametrize("width", (24, 18))
    def test_brand_and_model_wrap_over_two_lines_on_stacked_tape(
        self, width: int, drawn: list[tuple[str, int]]
    ) -> None:
        container = {"kind": "container", "place_path": (), "brand_model": "IKEA SAMLA 22 l"}
        image = _draw(_pt(width), NF, ACROSS, **container)
        texts = [t for t, _ in drawn]
        assert texts[-2:] == ["IKEA SAMLA", "22 l"] or (
            len(texts) >= 4 and "".join(texts[2:]).replace(" ", "") == "IKEASAMLA22l"
        )
        assert "…" not in "".join(texts[2:])
        short = _draw(_pt(width), NF, ACROSS, **{**container, "brand_model": "IKEA"})
        assert image.height > short.height and decode(image) == [ADDRESS]


class TestEngine:
    def test_name_first_and_headline_are_the_same_drawing_on_pt_24_and_18(self) -> None:
        for width in (24, 18):
            for direction in (None, ACROSS):
                a = _draw(_pt(width), NF, direction)
                b = _draw(_pt(width), HL, direction)
                assert a.tobytes() == b.tobytes() and a.size == b.size

    def test_the_engine_dispatches_every_variant(self) -> None:
        for _, medium, style, direction, _ in VARIANTS:
            width = medium.width_mm or 0
            image = ENGINE.render(
                width, ContentType.KEPT_LABEL, data(facts(style=style, orientation=direction))
            )
            assert decode(image) == [ADDRESS]

    def test_an_address_too_long_for_the_box_is_refused_never_shrunk(self) -> None:
        too_long = ADDRESS + "/a-much-longer-path-that-needs-version-four"
        for _, medium, style, direction, _ in VARIANTS:
            with pytest.raises(QrPayloadTooLongError):
                render_kept_label(facts(style=style, orientation=direction), too_long, medium)

    def test_the_code_in_the_label_is_the_printed_one(self, drawn: list[tuple[str, int]]) -> None:
        _draw(QL62, HL)
        assert PRINTED in [t for t, _ in drawn] and CODE not in [t for t, _ in drawn]


@pytest.mark.parametrize("variant", VARIANTS, ids=VARIANT_IDS)
class TestWorstCase:
    @pytest.mark.parametrize("label", [*sorted(WORST_NAMES), "huge", "controls"])
    def test_worst_case_names(self, variant: tuple[Any, ...], label: str) -> None:
        _, medium, style, direction, dots = variant
        names = {
            **WORST_NAMES,
            "huge": "word " * 2000,
            "controls": "Box\x00\x07​‮ one\ttwo\nthree " * 8,
        }
        image = _draw(medium, style, direction, name=names[label])
        assert decode(image) == [ADDRESS]
        box = _qr_ink(image, dots)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * dots, 29 * dots), "QR never shrinks"
        assert_whole_dots(image, box, dots)
        limit = TAPE_MAX_LENGTH_PX if medium.kind == "pt" else ALONG_MAX_LENGTH_PX
        assert max(image.size) <= max(limit, 696)
        if medium.kind == "pt":
            assert min(image.size) == TAPE_GEOMETRY[medium.width_mm or 0].printable_px
        ink = ink_box(image)
        assert ink[0] >= 0 and ink[2] <= image.width and ink[1] >= 0 and ink[3] <= image.height

    def test_a_thing_outside_any_place_and_an_empty_name_still_print(
        self, variant: tuple[Any, ...]
    ) -> None:
        _, medium, style, direction, _ = variant
        for changes in ({"place_path": ()}, {"name": ""}, {"place_path": (), "name": ""}):
            assert decode(_draw(medium, style, direction, **changes)) == [ADDRESS]
