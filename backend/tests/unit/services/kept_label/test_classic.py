# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Classic style: the 1.9.0-rc.2 label as a sixth style (spec M11, plan Task 8b).

The expected images come from hand-written rc.2 inputs (the fitted content type written in the
table, never computed) and from the frozen copy of the rc.2 line mapping (``rc2_reference``),
never from today's helpers.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

import pytest
from app.integrations.kept.label import (
    CLASSIC_DEFAULT,
    KeptDefaults,
    apply_kept_layout,
    build_kept_facts,
    build_kept_label,
    kept_lines,
)
from app.integrations.kept.lines import classic_lines
from app.integrations.kept.styles import (
    Medium,
    available_directions,
    has_kept_variants,
    resolve_variant,
)
from app.printer_backends.exceptions import UnsupportedTapeError
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import ClassicLayout, KeptFacts, LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.services.kept_label import (
    kept_label_direction,
    render_kept,
    render_kept_label,
    render_plain,
)
from app.services.layout_engine import LayoutEngine
from app.sheets.cell_label import CELL_LABEL_MAX_BYTES, cell_label_record, label_bytes
from PIL import Image
from pydantic import ValidationError

from tests.unit.services.kept_label import rc2_reference as rc2
from tests.unit.services.kept_label.conftest import (
    ADDRESS,
    CODE,
    WORST_NAMES,
    data,
    decode,
    facts,
)

ENGINE = LayoutEngine()
CLASSIC: Final = KeptStyle.CLASSIC
ALONG: Final = LabelOrientation.ALONG
ACROSS: Final = LabelOrientation.ACROSS
PRINTED: Final = "Kept K7D-2QX"
THREE: Final = "qr_three_lines"
TWO: Final = "qr_two_lines"
ONE: Final = "qr_one_line"
ONLY: Final = "qr_only"
CONTENT_TYPES: Final = (THREE, TWO, ONE, ONLY)
PRESETS: Final = ("compact", "small_qr", "standard")


@dataclass(frozen=True)
class Item:
    """An invented item: its facts and, written out by hand, what rc.2 printed for it."""

    changes: dict[str, Any]
    primary: str
    title: str | None
    secondary: tuple[str, ...]
    fitted: dict[str, str]  # wanted content type -> the type rc.2 drew (written, not computed)


_SAME: Final = {THREE: THREE, TWO: TWO, ONE: ONE, ONLY: ONLY}
ITEMS: Final[dict[str, Item]] = {
    "container": Item(
        {"kind": "container", "name": "Cable box", "brand_model": "Acme CB-14", "place_path": ()},
        "Cable box",
        "Acme CB-14",
        (PRINTED,),
        _SAME,
    ),
    "place": Item(
        {"kind": "place", "name": "Büro", "place_path": ("UG", "Büro")},
        "Büro",
        "UG › Büro",  # noqa: RUF001
        (PRINTED,),
        _SAME,
    ),
    "thing": Item(
        {"name": "Cordless drill", "place_path": ("UG", "Büro")},
        "Cordless drill",
        "In Büro",
        (PRINTED,),
        _SAME,
    ),
    # A thing outside any place has no line 2: rc.2 collapsed the lines upward and drew two.
    "loose_thing": Item(
        {"name": "Cordless drill", "place_path": ()},
        "Cordless drill",
        PRINTED,
        (),
        {THREE: TWO, TWO: TWO, ONE: ONE, ONLY: ONLY},
    ),
}

QL62: Final = Medium("ql", width_mm=62)
QL102: Final = Medium("ql", width_mm=102)
QL29: Final = Medium("ql", width_mm=29)


def pt(width: int) -> Medium:
    return Medium("pt", width_mm=width)


def classic_facts(
    item: str,
    wanted: str | None = THREE,
    preset: str | None = None,
    orientation: LabelOrientation | None = None,
    **more: Any,
) -> KeptFacts:
    block = ClassicLayout(content_type=wanted, layout_preset=preset) if wanted else None  # type: ignore[arg-type]
    return facts(
        **{**ITEMS[item].changes, **more}, style=CLASSIC, orientation=orientation, classic=block
    )


def expected(
    tape: int,
    item: str,
    wanted: str,
    orientation: LabelOrientation | None,
    preset: str | None,
) -> Image.Image:
    """The rc.2 image from the hand-written literals through the generic layout."""
    spec = ITEMS[item]
    label = LabelData(
        source_app="kept",
        qr_payload=ADDRESS,
        primary_id=spec.primary,
        title=spec.title,
        secondary=spec.secondary,
    )
    across_tape = tape in (62, 102)
    # Only QL 102 follows a stored direction: on QL 62 a Kept label is never printed along.
    return ENGINE.render(
        tape,
        ContentType(spec.fitted[wanted]),
        label,
        orientation=orientation if tape == 102 else None,
        preset=QlLayoutPreset(preset) if (preset and across_tape) else None,
    )


def classic_image(tape: int, kept: KeptFacts) -> Image.Image:
    return ENGINE.render(tape, ContentType.KEPT_LABEL, data(kept))


@pytest.mark.parametrize("orientation", [None, ACROSS, ALONG], ids=["auto", "across", "along"])
@pytest.mark.parametrize("wanted", CONTENT_TYPES)
@pytest.mark.parametrize("tape", [62, 102, 24, 18, 12])
@pytest.mark.parametrize("item", ITEMS)
def test_classic_is_byte_identical_to_the_rc2_label_from_hand_written_inputs(
    item: str, tape: int, wanted: str, orientation: LabelOrientation | None
) -> None:
    drawn = classic_image(tape, classic_facts(item, wanted, orientation=orientation))
    want = expected(tape, item, wanted, orientation, None)
    assert drawn.size == want.size
    assert drawn.tobytes() == want.tobytes()
    # The address QR is on every medium Classic draws, 12 mm included (decision: stop if not).
    assert decode(drawn) == [ADDRESS]
    if tape == 62 or (tape == 102 and orientation is not ALONG):
        assert drawn.width == {62: 696, 102: 1164}[tape]


@pytest.mark.parametrize("preset", PRESETS)
@pytest.mark.parametrize("orientation", [None, ACROSS, ALONG], ids=["auto", "across", "along"])
@pytest.mark.parametrize("tape", [62, 102])
@pytest.mark.parametrize("item", ITEMS)
def test_classic_follows_the_stored_preset(
    item: str, tape: int, orientation: LabelOrientation | None, preset: str
) -> None:
    drawn = classic_image(tape, classic_facts(item, THREE, preset, orientation))
    want = expected(tape, item, THREE, orientation, preset)
    assert drawn.tobytes() == want.tobytes()
    assert decode(drawn) == [ADDRESS]


@pytest.mark.parametrize("orientation", [None, ACROSS, ALONG])
def test_an_item_without_classic_layout_prints_the_p4_default(
    orientation: LabelOrientation | None,
) -> None:
    kept = classic_facts("thing", None, orientation=orientation)
    assert kept.classic is None
    drawn = classic_image(62, kept)
    assert drawn.tobytes() == expected(62, "thing", THREE, orientation, None).tobytes()
    assert drawn.width == 696


def test_classic_on_ql_62_follows_the_stored_orientation_and_preset() -> None:
    def vid(orientation: LabelOrientation | None) -> str:
        return resolve_variant(CLASSIC, orientation, "thing", QL62).id

    assert vid(None) == "classic"  # rc.2: across
    assert vid(ACROSS) == "classic"
    assert vid(ALONG) == "classic"  # never along the 62 mm roll
    compact = classic_image(62, classic_facts("thing", THREE, "compact"))
    small = classic_image(62, classic_facts("thing", THREE, "small_qr"))
    standard = classic_image(62, classic_facts("thing", THREE, "standard"))
    assert len({compact.tobytes(), small.tobytes(), standard.tobytes()}) == 3
    automatic = classic_image(62, classic_facts("thing", THREE, None, None))
    for stored in (ACROSS, ALONG):
        drawn = classic_image(62, classic_facts("thing", THREE, None, stored))
        assert (drawn.width, drawn.tobytes()) == (696, automatic.tobytes())
    stored_along = data(classic_facts("thing", THREE, None, ALONG))
    assert kept_label_direction(62, stored_along) is ACROSS
    assert resolve_variant(CLASSIC, ALONG, "thing", QL62).direction_note == "ql62_across_only"
    for variant in (resolve_variant(CLASSIC, d, "thing", QL62) for d in (None, ACROSS, ALONG)):
        assert variant.fallback_from is None and variant.qr == "address"
        assert variant.module_dots is None and variant.arrangement == "side_by_side"


@pytest.mark.parametrize("kind", ["container", "place", "thing"])
@pytest.mark.parametrize("direction", [None, ALONG, ACROSS])
def test_classic_on_ql_29_falls_back_and_says_so(
    kind: Any, direction: LabelOrientation | None
) -> None:
    variant = resolve_variant(CLASSIC, direction, kind, QL29)
    asked = resolve_variant(KeptStyle.KEPT, direction, kind, QL29)
    assert variant.fallback_from is CLASSIC
    assert not variant.id.startswith("classic")
    assert (variant.id, variant.style) == (asked.id, asked.style)
    # The engine has no QL 29 geometry for the generic path: drawing must not raise.
    item = {"container": "container", "place": "place", "thing": "thing"}[kind]
    drawn = classic_image(29, classic_facts(item, THREE, None, direction))
    kept_style = facts(**{**ITEMS[item].changes}, style=KeptStyle.KEPT, orientation=direction)
    assert drawn.tobytes() == classic_image(29, kept_style).tobytes()


@pytest.mark.parametrize("width", [12, 18, 24])
def test_classic_on_p_touch_12_18_24_is_not_a_fallback(width: int) -> None:
    for direction in (None, ALONG, ACROSS):
        variant = resolve_variant(CLASSIC, direction, "thing", pt(width))
        assert (variant.id, variant.style) == ("classic_tape", CLASSIC)
        assert variant.fallback_from is None
        assert variant.direction is ALONG and variant.qr == "address"
    assert resolve_variant(CLASSIC, ACROSS, "thing", pt(width)).direction_note == (
        "tape_has_no_across_layout"
    )
    assert resolve_variant(CLASSIC, ALONG, "thing", pt(width)).direction_note is None


def test_classic_on_ql_102_is_the_generic_label_not_a_kept_variant() -> None:
    assert not has_kept_variants(QL102)
    from app.integrations.kept.styles import VariantUnavailable

    with pytest.raises(VariantUnavailable):
        resolve_variant(CLASSIC, None, "thing", QL102)
    kept = classic_facts("thing", THREE, "standard", ACROSS)
    ref = rc2.rc2_label(
        102,
        "thing",
        name="Cordless drill",
        place_path=("UG", "Büro"),
        code=CODE,
        qr=ADDRESS,
        preset=QlLayoutPreset.STANDARD,
        orientation=ACROSS,
    )
    assert classic_image(102, kept).tobytes() == ref.tobytes()
    assert kept_label_direction(102, data(kept)) is ACROSS
    along = classic_facts("thing", THREE, None, ALONG)
    assert kept_label_direction(102, data(along)) is ALONG
    assert kept_label_direction(102, data(classic_facts("thing", THREE))) is ACROSS


@pytest.mark.parametrize(
    ("width", "variant_id", "qr"),
    [
        (9, "kept_tape_9_short", "short_code"),
        (6, "one_line_short_6", "short_code"),
        (4, "text_only_3_5", "none"),
    ],
)
def test_classic_on_9_6_and_3_5_mm_tape_falls_back_to_the_kept_style(
    width: int, variant_id: str, qr: str
) -> None:
    for direction in (None, ALONG, ACROSS):
        variant = resolve_variant(CLASSIC, direction, "thing", pt(width))
        assert variant.fallback_from is CLASSIC
        assert (variant.id, variant.qr) == (variant_id, qr)
        assert variant.style is KeptStyle.KEPT or variant.style is KeptStyle.NAME_FIRST
    image = classic_image(width, classic_facts("thing", THREE))
    if qr == "short_code":
        assert decode(image) == [CODE]  # the bare code, never the address
    elif qr == "none":
        assert decode(image) == []
    assert ADDRESS not in decode(image)


@pytest.mark.parametrize("item", ITEMS)
def test_across_on_a_p_touch_tape_draws_along_and_says_so(item: str) -> None:
    kept = classic_facts(item, THREE, None, ACROSS)
    variant = resolve_variant(CLASSIC, ACROSS, kept.kind, pt(24))
    assert variant.direction_note == "tape_has_no_across_layout"
    assert kept_label_direction(24, data(kept)) is ALONG
    ref = rc2.rc2_label(
        24,
        kept.kind,
        name=kept.name,
        model=kept.brand_model,  # "Acme CB-14": nothing for the rc.2 rules to clean
        place_path=kept.place_path,
        code=CODE,
        qr=ADDRESS,
    )
    drawn = classic_image(24, kept)  # never UnsupportedTapeError, unlike rc.2
    assert drawn.tobytes() == ref.tobytes()
    assert drawn.tobytes() == classic_image(24, classic_facts(item, THREE, None, None)).tobytes()


def test_classic_available_directions_are_pinned() -> None:
    assert available_directions(CLASSIC, QL62) == {ALONG: "ql62_across_only", ACROSS: None}
    for width in (12, 18, 24):
        assert available_directions(CLASSIC, pt(width)) == {
            ALONG: None,
            ACROSS: "tape_has_no_across_layout",
        }
    cell = Medium("cell", cell_w_hmm=7000, cell_h_hmm=3600)
    assert available_directions(CLASSIC, cell) == {
        ALONG: None,
        ACROSS: "classic_cell_is_not_turned",
    }
    cell_variant = resolve_variant(CLASSIC, ACROSS, "thing", cell)
    assert (cell_variant.id, cell_variant.cell_turned) == ("classic_cell", False)
    assert cell_variant.direction_note == "classic_cell_is_not_turned"
    assert resolve_variant(CLASSIC, None, "thing", cell).direction_note is None
    # No Kept threshold: a small cell is the cell's own fit check, not refused here.
    tiny = Medium("cell", cell_w_hmm=2540, cell_h_hmm=800)
    assert resolve_variant(CLASSIC, None, "thing", tiny).id == "classic_cell"


@pytest.mark.parametrize("kind", ["container", "place", "thing"])
def test_classic_is_offered_for_every_kind(kind: Any) -> None:
    for medium in (QL62, pt(24), pt(18), pt(12)):
        assert resolve_variant(CLASSIC, None, kind, medium).id.startswith("classic")


def test_a_classic_thing_keeps_line_2_in_last_step_and_the_other_styles_the_full_path() -> None:
    kept = classic_facts("thing")
    assert classic_lines(kept) == ("Cordless drill", "In Büro", PRINTED)
    full = kept_lines(
        "thing", name=kept.name, brand=None, model=None, place_path=kept.place_path, code=CODE
    )
    assert full[1] == "UG › Büro"  # noqa: RUF001
    loose = classic_facts("loose_thing")
    assert classic_lines(loose) == ("Cordless drill", "", PRINTED)


def test_classic_lines_do_not_clean_a_container_twice() -> None:
    kept = build_kept_facts(
        "container",
        name="Parts",
        brand=None,
        model="Box Box Box 7",
        place_path=(),
        code=CODE,
        style=CLASSIC,
        orientation=None,
    )
    ref = rc2.container_lines("Parts", None, "Box Box Box 7", CODE)
    assert ref[1] == "Box 7"  # rc.2 cleaned once on the model and once on the joined text
    assert classic_lines(kept) == ref


@pytest.mark.parametrize("tape", [62, 24])
@pytest.mark.parametrize("kind", ["container", "place", "thing"])
# Emoji and Arabic names are not here: by ruling Classic substitutes "?" for them where rc.2
# printed an empty box (test_classic_never_prints_empty_boxes...); identity holds where legible.
@pytest.mark.parametrize(
    "name", ["Cordless drill", "Büro", WORST_NAMES["wide_letters"], WORST_NAMES["one_long_word"]]
)
def test_classic_matches_the_frozen_rc2_mapping_over_the_name_grid(
    name: str, kind: Any, tape: int
) -> None:
    kept = build_kept_facts(
        kind,
        name=name,
        brand="Acme" if kind == "container" else None,
        model="Box CB-14 (14 x 18 cm)" if kind == "container" else None,
        place_path=("UG", name),
        code=CODE,
        style=CLASSIC,
        orientation=None,
    )
    ref = rc2.rc2_label(
        tape,
        kind,
        name=kept.name,
        brand="Acme" if kind == "container" else None,
        model="Box CB-14 (14 x 18 cm)" if kind == "container" else None,
        place_path=kept.place_path,
        code=CODE,
        qr=ADDRESS,
    )
    assert classic_image(tape, kept).tobytes() == ref.tobytes()


def test_the_engine_passes_orientation_and_preset_to_the_generic_render() -> None:
    seen: list[tuple[Any, ...]] = []

    def last() -> tuple[Any, ...]:
        return seen[-1]

    def spy(
        content_type: ContentType,
        generic: LabelData,
        orientation: LabelOrientation | None,
        preset: QlLayoutPreset | None,
    ) -> Image.Image:
        seen.append((content_type, orientation, preset))
        return Image.new("1", (10, 10), 1)

    classic = classic_facts("thing", TWO, "standard", ALONG)
    render_kept(102, classic, data(classic), spy)
    assert last() == (ContentType.QR_TWO_LINES, ALONG, QlLayoutPreset.STANDARD)
    # QL 62: a stored along is never drawn
    render_kept(62, classic, data(classic), spy)
    assert last() == (ContentType.QR_TWO_LINES, None, QlLayoutPreset.STANDARD)
    # tape without an across layout: the generic default, whatever is stored
    across = classic_facts("thing", THREE, None, ACROSS)
    render_kept(24, across, data(across), spy)
    assert last() == (ContentType.QR_THREE_LINES, None, QlLayoutPreset.COMPACT)
    # a non-Classic plain label has neither
    plain = facts(style=KeptStyle.KEPT)
    render_kept(102, plain, data(plain), spy)
    assert last()[1:] == (None, None)
    render_plain(plain, data(plain), spy)
    assert last()[1:] == (None, None)


@pytest.mark.parametrize("medium", [QL62, pt(24), pt(12)])
def test_render_kept_label_refuses_a_classic_variant_directly(medium: Medium) -> None:
    with pytest.raises(AssertionError, match="classic is drawn by render_kept"):
        render_kept_label(classic_facts("thing"), ADDRESS, medium)
    # where Classic falls back, the Kept variant is drawn as for the Kept style
    assert render_kept_label(classic_facts("thing"), ADDRESS, QL29).variant.fallback_from is CLASSIC


def test_ql_38_50_54_keep_refusing_with_unsupported_tape() -> None:
    for tape in (38, 50, 54):
        with pytest.raises(UnsupportedTapeError):
            classic_image(tape, classic_facts("thing"))


def test_classic_facts_are_bounded_and_unknown_content_types_are_refused() -> None:
    with pytest.raises(ValidationError):
        ClassicLayout(content_type="qr_with_listing")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ClassicLayout(content_type=THREE, layout_preset="huge")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ClassicLayout(content_type=THREE, extra=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        facts(style=KeptStyle.KEPT, classic=ClassicLayout(content_type=THREE))
    with pytest.raises(ValidationError):
        facts(style=CLASSIC, classic={"content_type": "bogus"})
    assert facts(style=CLASSIC, classic=None).classic is None


@pytest.mark.parametrize("kind", ["container", "place", "thing"])
@pytest.mark.parametrize("char", ["ü", "日", "\U0001f600"], ids=["2byte", "3byte", "4byte"])
def test_the_worst_case_facts_with_classic_fit_the_cell_label_cap(kind: Any, char: str) -> None:
    name = char * 60
    kept = build_kept_facts(
        kind,
        name=name * 3,
        brand=char * 80,
        model=char * 80,
        place_path=[char * 60] * 12,
        code=CODE,
        style=CLASSIC,
        orientation=ACROSS,
        classic=ClassicLayout(content_type=THREE, layout_preset="standard"),
    )
    lines = kept_lines(
        kind,
        name=name * 3,
        brand=char * 80,
        model=char * 80,
        place_path=[char * 60] * 12,
        code=CODE,
    )
    raw = build_kept_label(
        kind, lines, qr_payload="https://kept.example.invalid/l/" + CODE, kept=kept
    )
    label = LabelData(source_app="kept", **raw.model_dump())
    record = cell_label_record(
        source="kept",
        purpose=lines[0],
        ref=CODE,
        content_type="kept_label",
        label_data=label.model_dump(mode="json"),
        allow_qr=True,
    )
    assert label_bytes(record) <= CELL_LABEL_MAX_BYTES


def test_apply_kept_layout_fills_classic_from_the_layout_the_defaults_or_drops_it() -> None:
    base = facts(style=KeptStyle.KEPT)
    defaults = KeptDefaults(
        KeptStyle.TOWER, None, ClassicLayout(content_type=TWO, layout_preset="small_qr")
    )
    # 1. a classic layout with its own block; a missing preset takes the defaults'
    own = apply_kept_layout(
        base,
        {"kind": "kept_style", "style": "classic", "classic": {"content_type": ONE}},
        defaults,
    )
    assert own.style is CLASSIC
    assert own.classic == ClassicLayout(content_type=ONE, layout_preset="small_qr")
    full = apply_kept_layout(
        base,
        {
            "kind": "kept_style",
            "style": "classic",
            "classic": {"content_type": ONE, "layout_preset": "standard"},
        },
        defaults,
    )
    assert full.classic == ClassicLayout(content_type=ONE, layout_preset="standard")
    # 2. a classic layout without a block takes the defaults'
    bare = apply_kept_layout(base, {"kind": "kept_style", "style": "classic"}, defaults)
    assert bare.classic == defaults.classic
    # 3. no layout and a Classic default: the defaults'
    classic_default = KeptDefaults(CLASSIC, ALONG, ClassicLayout(content_type=TWO))
    none_layout = apply_kept_layout(base, None, classic_default)
    assert (none_layout.style, none_layout.orientation) == (CLASSIC, ALONG)
    assert none_layout.classic == ClassicLayout(content_type=TWO)
    # 4. any other style drops it, in the layout and in the defaults
    dropped = apply_kept_layout(own, {"kind": "kept_style", "style": "tower"}, defaults)
    assert dropped.classic is None and dropped.style is KeptStyle.TOWER
    assert apply_kept_layout(own, None, defaults).classic is None
    # a classic block that is not valid leaves the facts as they are
    assert (
        apply_kept_layout(
            base,
            {"kind": "kept_style", "style": "classic", "classic": {"content_type": "x"}},
            defaults,
        )
        == base
    )
    # the default of the defaults is the rc.2 one
    assert KeptDefaults(KeptStyle.KEPT, None).classic == CLASSIC_DEFAULT
    assert ClassicLayout(content_type=THREE, layout_preset="compact") == CLASSIC_DEFAULT


def test_classic_variants_carry_the_address_and_no_module_size() -> None:
    cell = Medium("cell", cell_w_hmm=7000, cell_h_hmm=3600)
    for medium, direction in itertools.product(
        (QL62, pt(24), pt(18), pt(12), cell), (None, ALONG, ACROSS)
    ):
        variant = resolve_variant(CLASSIC, direction, "thing", medium)
        assert variant.qr == "address" and variant.module_dots is None, variant.id


_Callback = Callable[..., Image.Image]


@pytest.mark.parametrize(
    ("tape", "name", "shown"),
    [
        (62, "Tool box \N{TOOLBOX}", "Tool box ?"),
        (24, "Tool box \N{TOOLBOX}", "Tool box ?"),
        # Plex Mono (the QL name line) has no Arabic; DejaVu (tape) has, so tape keeps it
        (62, "صندوق الأدوات", "? ?"),
        (62, "Drill\u200b bit\ufe0f", "Drill bit"),
        (24, "Drill\u200b bit\ufe0f", "Drill bit"),
    ],
    ids=["emoji-62", "emoji-24", "arabic-62", "invisible-62", "invisible-24"],
)
def test_classic_never_prints_empty_boxes_for_characters_the_font_lacks(
    tape: int, name: str, shown: str
) -> None:
    """Ruling (controller, 2026-12-17): same ``draw.printable`` substitution as the other styles.
    The label equals the one drawn from the already substituted text (a ``?`` is a glyph, a box is
    not), and differs from rc.2, which printed the box."""
    kept = classic_facts("thing", name=name)
    # facts clean invisible characters themselves; the substituted name is the reference input
    drawn = classic_image(tape, kept)
    substituted = classic_image(tape, classic_facts("thing", name=shown))
    assert drawn.tobytes() == substituted.tobytes()
    if "?" in shown:
        rc2_box = rc2.rc2_label(
            tape,
            "thing",
            name=name,
            place_path=("UG", "Büro"),
            code=CODE,
            qr=ADDRESS,
        )
        assert drawn.tobytes() != rc2_box.tobytes()


#: Text rc.2 printed legibly in the face that draws it: it must stay byte-identical (a coverage
#: check against the wrong face turned these into "?").
LEGIBLE_NAMES: Final = {
    "cyrillic": "Ящик для инструментов",
    "greek": "Εργαλεία γκαράζ",
    "vietnamese": "Hộp đựng dụng cụ",
}


@pytest.mark.parametrize("tape", [62, 24, 12])
@pytest.mark.parametrize("kind", ["container", "place", "thing"])
@pytest.mark.parametrize("name", LEGIBLE_NAMES.values(), ids=LEGIBLE_NAMES.keys())
def test_classic_keeps_text_rc2_printed_legibly_in_the_face_that_draws_it(
    name: str, kind: Any, tape: int
) -> None:
    if tape == 62 and name == LEGIBLE_NAMES["greek"]:
        pytest.skip("Plex Mono (the QL name line) has no Greek: rc.2 printed boxes, see below")
    kept = build_kept_facts(
        kind,
        name=name,
        brand=None,
        model=None,
        place_path=("UG", name if tape != 62 else "Büro"),
        code=CODE,
        style=CLASSIC,
        orientation=None,
    )
    ref = rc2.rc2_label(
        tape,
        kind,
        name=kept.name,
        place_path=kept.place_path,
        code=CODE,
        qr=ADDRESS,
    )
    assert classic_image(tape, kept).tobytes() == ref.tobytes()


@pytest.mark.parametrize("tape", [24, 12])
def test_classic_keeps_dejavu_symbols_on_p_touch_tape(tape: int) -> None:
    name = "Box \u2192 \u2713"
    kept = classic_facts("loose_thing", name=name)
    ref = rc2.rc2_label(tape, "thing", name=name, code=CODE, qr=ADDRESS)
    assert classic_image(tape, kept).tobytes() == ref.tobytes()


def test_classic_checks_each_line_against_the_face_that_draws_it() -> None:
    from app.services.kept_label.plain import classic_request

    name = "Ящик \U0001f9f0"
    kept = classic_facts("thing", name=name)
    for tape in (62, 24):
        request = classic_request(kept, data(kept), tape)
        assert request.data.primary_id == "Ящик ?"


def test_greek_on_the_ql_name_line_is_substituted_because_plex_mono_lacks_it() -> None:
    from app.services.kept_label.plain import classic_request

    kept = classic_facts("thing", name=LEGIBLE_NAMES["greek"])
    assert classic_request(kept, data(kept), 62).data.primary_id == "? ?"
    assert classic_request(kept, data(kept), 24).data.primary_id == LEGIBLE_NAMES["greek"]
