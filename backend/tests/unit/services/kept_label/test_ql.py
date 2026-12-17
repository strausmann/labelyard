# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept style on QL rolls: compact, large and QL 29 (1.9.0 P5b, #551, plan Task 5).

The QR code is read back from the rendered bitmap (what a phone would scan) and measured in
dots; no test compares pixels with a golden image of a font.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.integrations.kept.styles import Medium, VariantUnavailable
from app.printer_backends.exceptions import (
    ContentTypeDataMismatchError,
    QrPayloadTooLongError,
    UnsupportedTapeError,
)
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_layout import LabelOrientation
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import (
    draw,
    kept_label_direction,
    kept_variant_for,
    render_kept_label,
)
from app.services.layout_engine import LayoutEngine
from app.services.ql_layout import ACROSS_MAX_LENGTH_PX, ALONG_MAX_LENGTH_PX
from PIL import Image

from tests.unit.services.kept_label.conftest import (
    ACROSS,
    ADDRESS,
    ALONG,
    LONG_WORD,
    PATH_TEXT,
    PRINTED,
    WORST_NAMES,
    assert_whole_dots,
    data,
    decode,
    facts,
    ink_box,
    no_facts,
)

QL62 = Medium("ql", width_mm=62)
QL29 = Medium("ql", width_mm=29)
ENGINE = LayoutEngine()


def _render(tape_mm: int, **changes: Any) -> Image.Image:
    return ENGINE.render(tape_mm, ContentType.KEPT_LABEL, data(facts(**changes)))


def _qr_box(image: Image.Image, width_px: int) -> tuple[int, int, int, int]:
    """The ink of the QR box: the left ``width_px`` columns of the label."""
    return ink_box(image, (0, 0, width_px, image.height))


@pytest.fixture
def drawn(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Every text drawn through ``draw.text_line``: (text, font file)."""
    calls: list[tuple[str, str]] = []
    real = draw.text_line

    def spy(pen: Any, xy: tuple[int, int], text: str, face: Any) -> None:
        calls.append((text, str(face.path).rsplit("/", 1)[-1]))
        real(pen, xy, text, face)

    monkeypatch.setattr(draw, "text_line", spy)
    return calls


class TestCompact:
    def test_kept_compact_is_62_wide_with_qr_at_6_dots_per_module(self) -> None:
        image = _render(62)
        assert image.width == 696
        assert decode(image) == [ADDRESS]
        box = _qr_box(image, 222)  # (29 + 8 quiet) modules x 6 dots
        assert box[2] - box[0] == 29 * 6  # version 3: 29 modules at 6 dots
        assert_whole_dots(image, box, 6)
        assert box[1] >= 2 * 6 and image.height - box[3] >= 2 * 6  # 2 modules along the feed
        assert image.height <= ACROSS_MAX_LENGTH_PX  # at most 50 mm

    def test_the_variant_is_compact_across_and_the_image_is_the_across_image(self) -> None:
        rendered = render_kept_label(facts(), ADDRESS, QL62)
        assert (rendered.variant.id, rendered.variant.direction) == ("kept_compact", ACROSS)
        assert rendered.image.width == 696 and rendered.image.mode == "1"

    def test_a_container_prints_brand_and_model_as_the_third_line(self, drawn: list) -> None:
        _render(62, kind="container", name="Cable box", brand_model="Acme CB-14", place_path=())
        assert [text for text, _ in drawn] == [PRINTED, "Cable box", "Acme CB-14"]

    def test_a_thing_outside_any_place_has_two_lines(self, drawn: list) -> None:
        _render(62, place_path=())
        assert [text for text, _ in drawn] == [PRINTED, "Cordless drill"]


class TestLarge:
    def test_kept_large_is_along_with_14_dots_per_module_and_its_length_follows_the_content(
        self,
    ) -> None:
        short = _render(62, orientation=ALONG, name="Drill")
        long = _render(62, orientation=ALONG, name="Cordless drill with two batteries and a case")
        assert short.height == long.height == 696  # the along band
        assert short.width < long.width <= ALONG_MAX_LENGTH_PX
        for image in (short, long):
            assert decode(image) == [ADDRESS]
            box = _qr_box(image, 520)
            assert box[2] - box[0] == 29 * 14  # 14 is the mockup's geometry (Calculated)
            assert_whole_dots(image, box, 14)

    def test_the_variant_is_large_along(self) -> None:
        rendered = render_kept_label(facts(orientation=ALONG), ADDRESS, QL62)
        assert (rendered.variant.id, rendered.variant.direction) == ("kept_large", ALONG)


class TestQl29:
    def test_kept_ql29_fits_306_dots_at_8_dots_per_module_and_is_not_refused_by_the_geometry_lookup(
        self,
    ) -> None:
        assert 29 not in TAPE_GEOMETRY  # the premise: the generic lookup would refuse this roll
        image = _render(29)
        assert image.height == 306
        assert decode(image) == [ADDRESS]
        box = _qr_box(image, 300)
        assert box[2] - box[0] == 29 * 8
        assert_whole_dots(image, box, 8)
        assert box[1] >= 2 * 8 and image.height - box[3] >= 2 * 8

    def test_the_variant_is_ql29_along(self) -> None:
        rendered = render_kept_label(facts(), ADDRESS, QL29)
        assert (rendered.variant.id, rendered.variant.direction) == ("kept_ql29", ALONG)


def test_the_code_leads_bold_and_is_grouped(drawn: list) -> None:
    _render(62)
    text, font_file = drawn[0]
    assert text == PRINTED and "-" in text and chr(0x2011) not in text
    assert font_file == "IBMPlexMono-Bold.ttf"
    assert [text for text, _ in drawn[1:]] == ["Cordless drill", PATH_TEXT]


@pytest.mark.parametrize("name", WORST_NAMES.values(), ids=WORST_NAMES.keys())
@pytest.mark.parametrize(
    ("tape_mm", "orientation", "qr_dots", "band"),
    [(62, None, 6, None), (62, ALONG, 14, 696), (29, None, 8, 306)],
    ids=["compact", "large", "ql29"],
)
def test_worst_case_names_never_shrink_the_qr_and_end_in_an_ellipsis(
    name: str,
    tape_mm: int,
    orientation: LabelOrientation | None,
    qr_dots: int,
    band: int | None,
    drawn: list,
) -> None:
    image = _render(tape_mm, name=name, orientation=orientation)
    assert decode(image) == [ADDRESS]
    box = _qr_box(image, 520 if qr_dots == 14 else 300 if qr_dots == 8 else 222)
    assert box[2] - box[0] == 29 * qr_dots  # the QR never shrinks or grows with the name
    assert_whole_dots(image, box, qr_dots)
    if band is not None:
        assert image.height == band
    assert image.width <= ALONG_MAX_LENGTH_PX or image.height <= ALONG_MAX_LENGTH_PX
    name_lines = [t for t, f in drawn if f.startswith("Atkinson") and t != drawn[-1][0]]
    if name == WORST_NAMES["wide_letters"]:
        assert name_lines[-1].endswith("…")  # cut after the last line, never overflowing


def test_one_very_long_word_is_cut_inside_the_word(drawn: list) -> None:
    _render(62, name=LONG_WORD)
    lines = [t for t, f in drawn if f.startswith("Atkinson")][:-1]  # the last is the path
    assert len(lines) == 2
    assert LONG_WORD.startswith(lines[0]) and 0 < len(lines[0]) < len(LONG_WORD)
    assert lines[1].endswith("…")


@pytest.mark.parametrize("name", WORST_NAMES.values(), ids=WORST_NAMES.keys())
def test_nothing_is_inked_outside_the_printable_width(name: str) -> None:
    compact = _render(62, name=name)
    assert compact.width == 696
    _, _, right, bottom = ink_box(compact)
    assert right <= 696 - 12 and bottom < compact.height  # the right margin of the text column
    for tape_mm, band in ((62, 696), (29, 306)):
        along = _render(tape_mm, name=name, orientation=ALONG if tape_mm == 62 else None)
        assert along.height == band
        _, top, right, bottom = ink_box(along)
        assert top >= 1 and bottom <= band - 1 and right <= along.width - 1


@pytest.mark.parametrize(("tape_mm", "orientation"), [(62, None), (62, ALONG), (29, None)])
def test_an_address_too_long_for_the_box_is_refused_not_shrunk(
    tape_mm: int, orientation: LabelOrientation | None
) -> None:
    too_long = ADDRESS + "/" + "x" * 60  # version 5: more modules than the fixed box holds
    with pytest.raises(QrPayloadTooLongError):
        ENGINE.render(
            tape_mm,
            ContentType.KEPT_LABEL,
            data(facts(orientation=orientation), qr_payload=too_long),
        )


def test_a_shorter_address_keeps_the_module_size() -> None:
    image = ENGINE.render(
        62, ContentType.KEPT_LABEL, data(facts(), qr_payload="https://x.invalid/l/K7D")
    )
    box = _qr_box(image, 222)
    assert (box[2] - box[0]) % 6 == 0 and (box[2] - box[0]) // 6 == 25  # version 2
    assert_whole_dots(image, box, 6)


def test_a_variant_that_needs_the_address_without_one_raises_a_data_mismatch() -> None:
    with pytest.raises(ContentTypeDataMismatchError) as excinfo:
        render_kept_label(facts(), None, QL62)
    assert excinfo.value.missing_fields == ("qr_payload",)


def test_the_engine_dispatches_kept_label_before_the_geometry_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(self: LayoutEngine, tape_mm: int) -> None:
        raise UnsupportedTapeError(tape_mm=tape_mm)

    monkeypatch.setattr(LayoutEngine, "_lookup_geometry", refuse)
    assert _render(29).height == 306  # the lookup would have refused every roll here
    assert _render(62).width == 696
    with pytest.raises(UnsupportedTapeError):  # a generic label still goes through the lookup
        ENGINE.render(62, ContentType.QR_ONE_LINE, no_facts(primary_id="X"))


def test_the_engine_asks_for_the_facts() -> None:
    with pytest.raises(ContentTypeDataMismatchError) as excinfo:
        ENGINE.render(62, ContentType.KEPT_LABEL, no_facts())
    assert excinfo.value.missing_fields == ("kept",)


class TestTheEntryPointsOfThePrintPaths:
    def test_variants_and_directions_by_tape(self) -> None:
        cases: list[tuple[int, LabelOrientation | None, str, LabelOrientation]] = [
            (62, None, "kept_compact", ACROSS),
            (62, ALONG, "kept_large", ALONG),
            (29, None, "kept_ql29", ALONG),
            (24, None, "kept_tape", ALONG),
        ]
        for tape_mm, orientation, variant_id, direction in cases:
            label = data(facts(orientation=orientation))
            assert kept_variant_for(tape_mm, label).id == variant_id
            assert kept_label_direction(tape_mm, label) is direction

    def test_the_tower_is_across_also_with_automatic(self) -> None:
        label = data(facts(style=KeptStyle.TOWER))
        assert kept_label_direction(62, label) is ACROSS

    @pytest.mark.parametrize(("tape_mm", "direction"), [(102, ACROSS), (38, ALONG), (50, ALONG)])
    def test_a_roll_without_kept_variants_keeps_its_p4_direction(
        self, tape_mm: int, direction: LabelOrientation
    ) -> None:
        label = data()
        assert kept_label_direction(tape_mm, label) is direction
        with pytest.raises(VariantUnavailable):
            kept_variant_for(tape_mm, label)

    def test_a_label_without_facts_is_a_data_mismatch(self) -> None:
        for call in (kept_variant_for, kept_label_direction):
            with pytest.raises(ContentTypeDataMismatchError):
                call(62, no_facts())

    def test_a_variant_drawn_by_a_later_task_is_refused_not_faked(self) -> None:
        # the sheet cell variants arrive with the sheet task
        cell = Medium("cell", cell_w_hmm=7000, cell_h_hmm=3600)
        with pytest.raises(UnsupportedTapeError):
            render_kept_label(facts(style=KeptStyle.KEPT), ADDRESS, cell)


@pytest.mark.parametrize(
    ("name", "step"),
    [
        ("صندوق الأدوات", "Shelf"),
        ("Tool box \N{TOOLBOX}", "\N{TOOLBOX} Shelf"),
    ],
    ids=["arabic", "emoji"],
)
@pytest.mark.parametrize("tape_mm", [62, 29])
def test_characters_the_font_lacks_never_print_as_empty_boxes(
    name: str, step: str, tape_mm: int, drawn: list
) -> None:
    _render(tape_mm, name=name, place_path=("Basement", step))
    for text, font_file in drawn:
        face = draw.font(draw.Face.CODE if font_file.startswith("IBMPlex") else draw.Face.NAME, 40)
        notdef = face.getmask("￿")
        for char in text:
            mask = face.getmask(char)
            assert char.isspace() or mask.size != notdef.size or bytes(mask) != bytes(notdef), (
                f"{char!r} is drawn as the missing-glyph box"
            )
    assert any("?" in text for text, _ in drawn)  # the visible substitute


def test_the_engine_follows_kept_variant_for_whatever_orientation_it_is_given() -> None:
    label = data(facts(orientation=ALONG))
    assert kept_variant_for(62, label).id == "kept_large"
    for asked in (ACROSS, ALONG, None):
        image = ENGINE.render(62, ContentType.KEPT_LABEL, label, orientation=asked)
        assert image.height == 696 and image.width != 696  # the along band, kept_large
    compact = data(facts(orientation=None))
    image = ENGINE.render(62, ContentType.KEPT_LABEL, compact, orientation=ALONG)
    assert image.width == 696  # kept_compact: the facts decide, not the argument
