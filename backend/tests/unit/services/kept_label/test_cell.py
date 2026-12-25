# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label on a sheet cell (1.9.0 P5b, #551, plan Task 9, spec 5.4).

Every case passes the cell through ``content_box`` as the sheet pipeline does, and decodes the QR
code from the rendered bitmap. Classic is compared with the frozen rc.2 reference
(``rc2_reference``), never with today's helpers.
"""

from __future__ import annotations

from typing import Any, Final

import pytest
from app.integrations.kept.styles import VariantUnavailable
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import ClassicLayout, KeptFacts, LabelData
from app.schemas.label_layout import LabelOrientation
from app.services.kept_label.cell import TURN, cell_variant, render_kept_cell
from app.sheets.cell_render import (
    DEFAULT_CELL_RENDERER,
    RasterCellRenderer,
    content_box,
    map_content_type,
)
from app.sheets.geometry import Geometry
from PIL import Image

from tests.unit.services.kept_label import rc2_reference as rc2
from tests.unit.services.kept_label.conftest import ADDRESS, CODE, data, decode, facts

ALONG: Final = LabelOrientation.ALONG
ACROSS: Final = LabelOrientation.ACROSS
DPI: Final = 300


def geometry(w_hmm: int, h_hmm: int, radius: int | None = None) -> Geometry:
    """A one-cell sheet whose cell is ``w_hmm`` x ``h_hmm`` (hundredths of a millimetre)."""
    return Geometry(
        page_size="A4",
        page_w=21000,
        page_h=29700,
        label_w=w_hmm,
        label_h=h_hmm,
        cols=1,
        rows=1,
        pitch_x=w_hmm,
        pitch_y=h_hmm,
        margin_top=0,
        margin_left=0,
        corner_radius=radius,
        shape="rectangle",
    )


def draw(
    kept: KeptFacts,
    g: Geometry,
    direction: LabelOrientation | None = None,
    *,
    dpi: int = DPI,
    allow_qr: bool = True,
) -> Image.Image:
    """The cell as the pipeline draws it: the content box of the cell, the cell's geometry."""
    box = content_box(g, 1)
    return render_kept_cell(
        kept,
        ADDRESS if allow_qr else None,
        box.w / 100,
        box.h / 100,
        dpi,
        direction,
        allow_qr=allow_qr,
        geometry=g,
    )


def variant_of(
    kept: KeptFacts, g: Geometry, direction: LabelOrientation | None = None
) -> tuple[str, bool]:
    box = content_box(g, 1)
    v = cell_variant(kept, direction, box.w / 100, box.h / 100, g)
    return v.id, v.cell_turned


# the cells of the mockup (spec 5.4), hundredths of a millimetre
A4_24: Final = (7000, 3600)
LETTER_30: Final = (6670, 2540)
A4_40: Final = (4570, 2540)
A4_65: Final = (3810, 2120)
A4_189: Final = (2540, 1000)
PORTRAIT: Final = (6350, 8890)

MOCKUP_CELLS: Final = [
    ("a4_24_kept", A4_24, KeptStyle.KEPT, "kept_cell_3"),
    ("a4_24_headline", A4_24, KeptStyle.HEADLINE, "headline_cell"),
    ("a4_24_kind_bar", A4_24, KeptStyle.KIND_BAR, "kind_bar_cell"),
    ("letter_30", LETTER_30, KeptStyle.KEPT, "kept_cell_3"),
    ("a4_40", A4_40, KeptStyle.KEPT, "kept_cell_3"),
    ("a4_65", A4_65, KeptStyle.KEPT, "kept_cell_2"),
    ("a4_189", A4_189, KeptStyle.KEPT, "qr_and_code"),
    ("portrait_tower", PORTRAIT, KeptStyle.TOWER, "tower_cell"),
]

KINDS: Final[dict[str, dict[str, Any]]] = {
    "thing": {},
    "container": {
        "kind": "container",
        "name": "Crate",
        "brand_model": "Acme Box 22",
        "place_path": (),
    },
    "place": {"kind": "place", "name": "Shelf 2", "place_path": ("Basement", "Workshop")},
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(("name", "cell", "style", "variant_id"), MOCKUP_CELLS)
def test_the_mockup_cells_draw_their_variant_and_the_qr_decodes(
    name: str, cell: tuple[int, int], style: KeptStyle, variant_id: str, kind: str
) -> None:
    g = geometry(*cell)
    kept = facts(**KINDS[kind], style=style)
    image = draw(kept, g)
    box = content_box(g, 1)
    assert variant_of(kept, g) == (variant_id, False), name
    assert image.mode == "1"
    assert image.size == (round(box.w / 100 / 25.4 * DPI), round(box.h / 100 / 25.4 * DPI))
    assert decode(image) == [ADDRESS]
    assert image.convert("L").getextrema() == (0, 255)  # not blank


@pytest.mark.parametrize("worst", ["wide_letters", "one_long_word", "emoji", "right_to_left"])
@pytest.mark.parametrize(("name", "cell", "style", "variant_id"), MOCKUP_CELLS)
def test_a_worst_case_name_never_breaks_the_cell(
    name: str, cell: tuple[int, int], style: KeptStyle, variant_id: str, worst: str
) -> None:
    from tests.unit.services.kept_label.conftest import WORST_NAMES

    g = geometry(*cell)
    kept = facts(name=WORST_NAMES[worst], style=style, place_path=("A" * 60,) * 4)
    image = draw(kept, g)
    assert image.size == (
        round(content_box(g, 1).w / 100 / 25.4 * DPI),
        round(content_box(g, 1).h / 100 / 25.4 * DPI),
    )
    assert decode(image) == [ADDRESS]


def test_the_qr_never_shrinks_for_a_long_name() -> None:
    g = geometry(*A4_24)
    short = draw(facts(name="Drill"), g)
    long = draw(facts(name="W" * 60), g)
    edge = short.height  # the QR column of both is the same bitmap
    left = (0, 0, round(edge * 0.4), edge)
    assert short.crop(left).tobytes() == long.crop(left).tobytes()


def test_a_cell_without_qr_draws_text_only_and_needs_no_web_address() -> None:
    g = geometry(*A4_24)
    kept = facts()
    with_qr = draw(kept, g)
    text_only = draw(kept, g, allow_qr=False)
    assert decode(text_only) == []
    assert text_only.size == with_qr.size
    assert text_only.tobytes() != with_qr.tobytes()
    assert text_only.convert("L").getextrema() == (0, 255)  # the text is there
    # a payload given on a type that cannot draw a code is not drawn either
    box = content_box(g, 1)
    assert (
        render_kept_cell(
            kept, ADDRESS, box.w / 100, box.h / 100, DPI, None, allow_qr=False, geometry=g
        ).tobytes()
        == text_only.tobytes()
    )


@pytest.mark.parametrize("style", [KeptStyle.KEPT, KeptStyle.HEADLINE, KeptStyle.KIND_BAR])
def test_every_variant_draws_without_a_qr(style: KeptStyle) -> None:
    image = draw(facts(style=style), geometry(*A4_24), allow_qr=False)
    assert decode(image) == []


def test_the_tower_and_the_asn_cell_draw_without_a_qr() -> None:
    assert decode(draw(facts(style=KeptStyle.TOWER), geometry(*PORTRAIT), allow_qr=False)) == []
    asn = draw(facts(), geometry(*A4_189), allow_qr=False)
    assert asn.convert("L").getextrema() == (0, 255)


def test_a_cell_below_10_mm_has_no_variant() -> None:
    g = geometry(2540, 900)
    box = content_box(g, 1)
    with pytest.raises(VariantUnavailable):
        render_kept_cell(
            facts(),
            ADDRESS,
            box.w / 100,
            box.h / 100,
            DPI,
            None,
            allow_qr=True,
            geometry=g,
        )


def test_the_variant_follows_the_cell_not_a_name() -> None:
    assert variant_of(facts(), geometry(5000, 3000)) == ("kept_cell_3", False)
    assert variant_of(facts(), geometry(5000, 2300)) == ("kept_cell_2", False)
    assert variant_of(facts(), geometry(3700, 3000)) == ("qr_and_code", False)


def test_a_rounded_cell_picks_the_variant_of_the_cell_not_of_its_smaller_box() -> None:
    big_radius = 1000  # 10 mm: the inset grows to 4.2 mm per side
    two = geometry(3810, 2120, big_radius)
    box = content_box(two, 1)
    assert box.h < 1400  # the box alone would say "under 21 mm"
    assert variant_of(facts(), two) == ("kept_cell_2", False)
    # just below 25 mm: two lines whatever the radius, never three
    for radius in (None, 0, 500, 1000):
        assert variant_of(facts(), geometry(6000, 2490, radius))[0] == "kept_cell_2"
        assert variant_of(facts(), geometry(6000, 2500, radius))[0] == "kept_cell_3"
    # the bare box (no geometry) is judged as the box plus the base inset: the rounded cell
    # would fall to the QR-and-code variant
    bare = cell_variant(facts(), None, box.w / 100, box.h / 100, None)
    assert bare.id == "qr_and_code"
    assert draw(facts(), two).size == (
        round(box.w / 100 / 25.4 * DPI),
        round(box.h / 100 / 25.4 * DPI),
    )


def test_without_geometry_the_box_plus_the_base_inset_is_the_cell() -> None:
    v = cell_variant(facts(), None, 48.0, 28.0, None)  # a 50 x 30 cell
    assert v.id == "kept_cell_3"


def test_across_in_a_portrait_cell_draws_a_side_by_side_label_turned() -> None:
    g = geometry(*PORTRAIT)
    kept = facts()
    assert variant_of(kept, g, ACROSS) == ("kept_cell_3", True)
    turned = draw(kept, g, ACROSS)
    assert turned.size == draw(kept, g, None).size  # the content box of the cell
    assert decode(turned) == [ADDRESS]
    # exactly the upright label of the swapped cell, turned clockwise into the cell
    swapped = draw(kept, geometry(PORTRAIT[1], PORTRAIT[0]), ALONG)
    assert turned.tobytes() == swapped.transpose(TURN).tobytes()
    # and it is a different picture from the unturned cell
    assert turned.tobytes() != draw(kept, g, ALONG).tobytes()


def test_automatic_tower_in_a_portrait_cell_draws_the_tower_unturned_and_across_turns_it() -> None:
    g = geometry(*PORTRAIT)
    kept = facts(style=KeptStyle.TOWER)
    for direction in (None, ALONG):
        assert variant_of(kept, g, direction) == ("tower_cell", False)
    unturned = draw(kept, g, None)
    assert decode(unturned) == [ADDRESS]
    turned = draw(kept, g, ACROSS)
    box = content_box(g, 1)
    v = cell_variant(kept, ACROSS, box.w / 100, box.h / 100, g)
    assert (v.id, v.cell_turned, v.fallback_from) == ("kept_cell_3", True, KeptStyle.TOWER)
    assert decode(turned) == [ADDRESS]
    assert turned.tobytes() != unturned.tobytes()


def test_across_in_a_70x36_cell_draws_qr_and_code_turned_and_the_tower_falls_back() -> None:
    g = geometry(*A4_24)
    kept = facts()
    assert variant_of(kept, g, ACROSS) == ("qr_and_code", True)
    turned = draw(kept, g, ACROSS)
    assert decode(turned) == [ADDRESS]
    assert turned.size == draw(kept, g).size
    tower = facts(style=KeptStyle.TOWER)
    box = content_box(g, 1)
    v = cell_variant(tower, ACROSS, box.w / 100, box.h / 100, g)
    assert v.fallback_from is KeptStyle.TOWER and v.id == "qr_and_code" and v.cell_turned
    assert decode(draw(tower, g, ACROSS)) == [ADDRESS]


def test_the_facts_orientation_is_the_default_direction() -> None:
    g = geometry(*A4_24)
    assert draw(facts(orientation=ACROSS), g).tobytes() == draw(facts(), g, ACROSS).tobytes()


def test_the_kept_label_does_not_hit_the_fractions_table() -> None:
    g = geometry(*A4_24)
    box = content_box(g, 1)
    cell = RasterCellRenderer().render(
        box_w_mm=box.w / 100,
        box_h_mm=box.h / 100,
        dpi=DPI,
        content_type=ContentType.KEPT_LABEL,
        data=data(facts()),
        geometry=g,
    )
    assert decode(cell.image) == [ADDRESS]


def test_the_raster_renderer_refuses_a_cell_below_10_mm_as_a_label_size_mismatch() -> None:
    from app.printer_backends.exceptions import ContentTypeDataMismatchError

    g = geometry(2540, 900)
    box = content_box(g, 1)
    with pytest.raises(ContentTypeDataMismatchError) as info:
        RasterCellRenderer().render(
            box_w_mm=box.w / 100,
            box_h_mm=box.h / 100,
            dpi=DPI,
            content_type=ContentType.KEPT_LABEL,
            data=data(facts()),
            geometry=g,
        )
    assert info.value.missing_fields == ("label_size",)


def test_a_kept_label_without_facts_is_refused() -> None:
    from app.printer_backends.exceptions import ContentTypeDataMismatchError

    with pytest.raises(ContentTypeDataMismatchError):
        RasterCellRenderer().render(
            box_w_mm=60,
            box_h_mm=30,
            dpi=DPI,
            content_type=ContentType.KEPT_LABEL,
            data=LabelData(source_app="kept", qr_payload=ADDRESS),
        )


def test_a_symbol_the_cell_cannot_hold_is_refused_never_shrunk() -> None:
    from app.sheets.cell_render import QrDoesNotFitError

    g = geometry(*A4_24)
    box = content_box(g, 1)
    with pytest.raises(QrDoesNotFitError):
        render_kept_cell(
            facts(),
            "https://kept.example.invalid/l/" + "x" * 3000,
            box.w / 100,
            box.h / 100,
            DPI,
            None,
            allow_qr=True,
            geometry=g,
        )


@pytest.mark.parametrize("dpi", [150, 300, 600])
def test_the_cell_draws_at_every_job_resolution(dpi: int) -> None:
    g = geometry(*A4_24)
    image = draw(facts(), g, dpi=dpi)
    assert decode(image) == [ADDRESS]


# ---------------------------------------------------------------------------- Classic (M11)

CLASSIC: Final = KeptStyle.CLASSIC
ITEMS: Final = {
    "container": (
        {"kind": "container", "name": "Cable box", "brand_model": "Acme CB-14", "place_path": ()},
        ("Cable box", "Acme CB-14", "Kept K7D-2QX"),
        "container",
    ),
    "place": (
        {"kind": "place", "name": "Büro", "place_path": ("UG", "Büro")},
        ("Büro", "UG › Büro", "Kept K7D-2QX"),  # noqa: RUF001
        "place",
    ),
    "thing": (
        {"name": "Cordless drill", "place_path": ("UG", "Büro")},
        ("Cordless drill", "In Büro", "Kept K7D-2QX"),
        "thing",
    ),
    "loose_thing": (
        {"name": "Cordless drill", "place_path": ()},
        ("Cordless drill", "", "Kept K7D-2QX"),
        "thing",
    ),
}
FITTED: Final = {
    ("qr_three_lines", 3): "qr_three_lines",
    ("qr_three_lines", 2): "qr_two_lines",
    ("qr_two_lines", 3): "qr_two_lines",
    ("qr_two_lines", 2): "qr_two_lines",
    ("qr_one_line", 3): "qr_one_line",
    ("qr_one_line", 2): "qr_one_line",
    ("qr_only", 3): "qr_only",
    ("qr_only", 2): "qr_only",
}


def classic_facts(item: str, wanted: str | None, **more: Any) -> KeptFacts:
    block = ClassicLayout(content_type=wanted) if wanted else None  # type: ignore[arg-type]
    return facts(**{**ITEMS[item][0], **more}, style=CLASSIC, classic=block)


def rc2_sheet_cell(
    item: str, wanted: str, g: Geometry, *, allow_qr: bool = True, dpi: int = DPI
) -> Image.Image:
    """The rc.2 sheet cell's image (:func:`rc2_sheet_flags` has its flags too)."""
    return rc2_sheet_flags(item, wanted, g, allow_qr=allow_qr, dpi=dpi)[0]


def rc2_sheet_flags(
    item: str, wanted: str, g: Geometry, *, allow_qr: bool = True, dpi: int = DPI
) -> tuple[Image.Image, bool, bool]:
    """What the rc.2 sheet drew: the frozen line mapping through the generic cell layout, the
    content type mapped for the sheet type, no preset, no turn."""
    _, lines, _kind = ITEMS[item]
    present = [x for x in lines if x]
    fitted = rc2.fit_content_type(wanted, lines)  # frozen reference of the rc.2 fitting
    assert fitted == FITTED[(wanted, len(present))]  # hand-written table agrees
    fields = rc2.LineMap().apply(lines)
    label = LabelData(source_app="kept", qr_payload=ADDRESS if allow_qr else None, **fields)
    shown, mapped = map_content_type(ContentType(fitted), allow_qr)
    box = content_box(g, 1)
    cell = DEFAULT_CELL_RENDERER.render(
        box_w_mm=box.w / 100, box_h_mm=box.h / 100, dpi=dpi, content_type=shown, data=label
    )
    return cell.image, cell.truncated, mapped


@pytest.mark.parametrize("cell", [A4_24, LETTER_30, A4_40, A4_65, A4_189, PORTRAIT])
@pytest.mark.parametrize("wanted", ["qr_three_lines", "qr_two_lines", "qr_one_line", "qr_only"])
@pytest.mark.parametrize("item", ITEMS)
def test_a_classic_cell_is_the_rc2_cell(item: str, wanted: str, cell: tuple[int, int]) -> None:
    g = geometry(*cell)
    drawn = draw(classic_facts(item, wanted), g)
    want = rc2_sheet_cell(item, wanted, g)
    assert drawn.size == want.size
    assert drawn.tobytes() == want.tobytes()
    assert decode(drawn) == [ADDRESS]


@pytest.mark.parametrize("item", ITEMS)
def test_a_classic_cell_without_a_stored_content_type_is_the_rc2_default(item: str) -> None:
    g = geometry(*A4_24)
    assert (
        draw(classic_facts(item, None), g).tobytes()
        == rc2_sheet_cell(item, "qr_three_lines", g).tobytes()
    )


@pytest.mark.parametrize("item", ITEMS)
def test_a_classic_cell_on_a_sheet_without_qr_is_the_rc2_text_cell(item: str) -> None:
    g = geometry(*A4_24)
    drawn = draw(classic_facts(item, "qr_three_lines"), g, allow_qr=False)
    want = rc2_sheet_cell(item, "qr_three_lines", g, allow_qr=False)
    assert drawn.tobytes() == want.tobytes()
    assert decode(drawn) == []


@pytest.mark.parametrize("direction", [ACROSS, ALONG, None])
def test_a_classic_cell_ignores_across(direction: LabelOrientation | None) -> None:
    g = geometry(*PORTRAIT)
    kept = classic_facts("thing", "qr_three_lines")
    plain = draw(kept, g, None)
    drawn = draw(kept, g, direction)
    assert drawn.tobytes() == plain.tobytes()
    assert drawn.tobytes() == rc2_sheet_cell("thing", "qr_three_lines", g).tobytes()
    box = content_box(g, 1)
    v = cell_variant(kept, direction, box.w / 100, box.h / 100, g)
    assert v.id == "classic_cell" and not v.cell_turned
    assert v.direction_note == ("classic_cell_is_not_turned" if direction is ACROSS else None)


def test_a_classic_cell_has_no_kept_threshold_the_cells_own_fit_decides() -> None:
    # 22 x 9.5 mm: below the 10 mm of the Kept variants, a Classic cell still draws
    g = geometry(2200, 950)
    box = content_box(g, 1)
    assert variant_of(classic_facts("thing", "qr_only"), g) == ("classic_cell", False)
    image = draw(classic_facts("thing", "qr_only"), g)
    assert image.size[0] > 0 and box.h > 0
    assert decode(image) == [ADDRESS]
    with pytest.raises(VariantUnavailable):
        draw(facts(), g)


def test_a_classic_cell_draws_undrawable_characters_as_a_question_mark() -> None:
    g = geometry(*A4_24)
    emoji = draw(classic_facts("thing", None, name="Tool box \N{TOOLBOX}"), g)
    plain = draw(classic_facts("thing", None, name="Tool box ?"), g)
    assert emoji.tobytes() == plain.tobytes()


def _kept_flags(kept: KeptFacts, g: Geometry, *, allow_qr: bool = True) -> tuple[bool, bool]:
    """``(truncated, mapped)`` as the sheet pipeline reads them for a Kept item."""
    box = content_box(g, 1)
    cell = RasterCellRenderer().render(
        box_w_mm=box.w / 100,
        box_h_mm=box.h / 100,
        dpi=DPI,
        content_type=ContentType.KEPT_LABEL,
        data=data(kept, qr_payload=ADDRESS if allow_qr else None),
        geometry=g,
    )
    return cell.truncated, map_content_type(ContentType.KEPT_LABEL, allow_qr)[1]


@pytest.mark.parametrize("allow_qr", [True, False])
@pytest.mark.parametrize("cell", [A4_24, A4_40, A4_65, A4_189])
@pytest.mark.parametrize("name", ["Cordless drill", "W" * 60, "Akkuschrauber-Set mit zwei Akkus"])
def test_a_classic_cell_reports_what_rc2_reported(
    name: str, cell: tuple[int, int], allow_qr: bool
) -> None:
    """``truncated`` (text shortened) and ``mapped`` ("drawn as text, no QR on this sheet") are
    rc.2's, from the frozen reference."""
    g = geometry(*cell)
    ITEMS["_long"] = (
        {"name": name, "place_path": ("UG", "Büro")},
        rc2.rc2_lines(
            "thing", name=name, brand=None, model=None, place_path=("UG", "Büro"), code=CODE
        ),
        "thing",
    )
    try:
        _, want_truncated, want_mapped = rc2_sheet_flags(
            "_long", "qr_three_lines", g, allow_qr=allow_qr
        )
    finally:
        del ITEMS["_long"]
    kept = classic_facts("thing", "qr_three_lines", name=name)
    assert _kept_flags(kept, g, allow_qr=allow_qr) == (want_truncated, want_mapped)
    assert want_mapped is (not allow_qr)


def test_the_classic_flag_cases_are_not_vacuous() -> None:
    g = geometry(*A4_65)
    assert _kept_flags(classic_facts("thing", "qr_three_lines", name="W" * 60), g)[0] is True
    assert _kept_flags(classic_facts("thing", "qr_three_lines", name="Drill"), g)[0] is False


@pytest.mark.parametrize(("name", "cell", "style", "variant_id"), MOCKUP_CELLS)
def test_a_kept_cell_reports_truncated_when_a_line_is_cut(
    name: str, cell: tuple[int, int], style: KeptStyle, variant_id: str
) -> None:
    g = geometry(*cell)
    short = facts(name="Drill", place_path=("Kept", "Shelf"), style=style)
    long = facts(name="W" * 60, place_path=("A" * 60,) * 4, style=style)
    assert _kept_flags(short, g)[0] is False, name
    # the ASN cell has no name or path to shorten: its code always fits
    assert _kept_flags(long, g)[0] is (variant_id != "qr_and_code"), name


@pytest.mark.parametrize("style", [KeptStyle.KEPT, KeptStyle.HEADLINE, KeptStyle.KIND_BAR])
def test_every_kept_cell_is_mapped_on_a_sheet_without_a_qr_code(style: KeptStyle) -> None:
    g = geometry(*A4_24)
    kept = facts(style=style)
    assert _kept_flags(kept, g, allow_qr=False)[1] is True
    assert _kept_flags(kept, g, allow_qr=True)[1] is False


def test_the_189_up_cell_is_exempt_from_the_sheets_qr_module_floor() -> None:
    """Spec 5.4 draws the A4 189-up ASN size with the QR and code variant at 2 dots per module
    (300 dpi), below ``sheet_min_module_px`` (the spool layouts' 0.25 mm floor): marginal by
    decision (print-feasibility.md), accepted by the check and drawn."""
    from app.sheets.cell_render import qr_version, sheet_min_module_px

    g = geometry(*A4_189)
    box = content_box(g, 1)
    modules = 17 + 4 * (qr_version(ADDRESS) or 0) + 8  # symbol plus four quiet modules a side
    dots = round(box.h / 100 / 25.4 * DPI) // modules
    assert dots < sheet_min_module_px(DPI)
    assert variant_of(facts(), g) == ("qr_and_code", False)
    assert decode(draw(facts(), g)) == [ADDRESS]
