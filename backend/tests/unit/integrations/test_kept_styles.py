# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept style table and the automatic variant choice (1.9.0 P5b, #551): pure, table-driven."""

from __future__ import annotations

import dataclasses
import itertools

import pytest
from app.integrations.kept.codes import printed_code
from app.integrations.kept.lines import Kind
from app.integrations.kept.styles import (
    KeptStyle,
    Medium,
    VariantUnavailable,
    available_directions,
    effective_direction,
    has_kept_variants,
    resolve_variant,
)
from app.schemas.label_layout import LabelOrientation

ACROSS = LabelOrientation.ACROSS
ALONG = LabelOrientation.ALONG
KINDS: tuple[Kind, ...] = ("container", "place", "thing")


def ql(width: int) -> Medium:
    return Medium("ql", width, None, None)


def pt(width: int) -> Medium:
    return Medium("pt", width, None, None)


def cell(w_mm: float, h_mm: float) -> Medium:
    return Medium("cell", None, round(w_mm * 100), round(h_mm * 100))


TAPES = [ql(62), ql(29), pt(24), pt(18), pt(12), pt(9), pt(6), pt(4)]
CELLS = [
    cell(70, 36),
    cell(66.7, 25.4),
    cell(45.7, 25.4),
    cell(38.1, 21.2),
    cell(25.4, 10),
    cell(63.5, 88.9),
]
DIRECTIONS = [None, ALONG, ACROSS]


def test_every_medium_resolves_for_every_style_direction_and_kind() -> None:
    for medium, style, direction, kind in itertools.product(
        TAPES + CELLS, KeptStyle, DIRECTIONS, KINDS
    ):
        variant = resolve_variant(style, direction, kind, medium)
        assert variant.id


def test_the_rows_of_spec_5_2_are_pinned_by_id() -> None:
    def vid(style: KeptStyle, direction: LabelOrientation | None, medium: Medium) -> str:
        return resolve_variant(style, direction, "thing", medium).id

    assert vid(KeptStyle.KEPT, None, ql(62)) == "kept_compact"
    assert vid(KeptStyle.KEPT, ACROSS, ql(62)) == "kept_stacked"
    assert vid(KeptStyle.HEADLINE, None, ql(62)) == "headline"
    assert vid(KeptStyle.HEADLINE, ACROSS, ql(62)) == "headline_stacked"
    assert vid(KeptStyle.KIND_BAR, None, ql(62)) == "kind_bar"
    assert vid(KeptStyle.KIND_BAR, ACROSS, ql(62)) == "kind_bar_stacked"
    assert vid(KeptStyle.TOWER, ACROSS, ql(62)) == "tower"
    assert vid(KeptStyle.KEPT, ALONG, ql(29)) == "kept_ql29"
    assert vid(KeptStyle.NAME_FIRST, ALONG, ql(29)) == "name_first_ql29"
    assert vid(KeptStyle.TOWER, ACROSS, ql(29)) == "tower_ql29"
    assert vid(KeptStyle.KEPT, ALONG, pt(24)) == "kept_tape"
    assert vid(KeptStyle.NAME_FIRST, ALONG, pt(18)) == "name_first_tape"
    assert vid(KeptStyle.KEPT, ACROSS, pt(24)) == "kept_stacked_tape"
    assert vid(KeptStyle.NAME_FIRST, ACROSS, pt(18)) == "name_first_stacked_tape"
    assert vid(KeptStyle.KIND_BAR, ACROSS, pt(24)) == "kind_bar_stacked_tape"
    assert vid(KeptStyle.TOWER, ACROSS, pt(24)) == "tower_tape"
    assert vid(KeptStyle.KEPT, ALONG, pt(12)) == "kept_tape_12"
    assert vid(KeptStyle.KEPT, ALONG, pt(9)) == "kept_tape_9_short"
    assert vid(KeptStyle.NAME_FIRST, ALONG, pt(9)) == "text_only_9"
    assert vid(KeptStyle.KEPT, ALONG, pt(6)) == "one_line_short_6"
    assert vid(KeptStyle.KEPT, ALONG, pt(4)) == "text_only_3_5"
    assert vid(KeptStyle.HEADLINE, ALONG, cell(70, 36)) == "headline_cell"
    assert vid(KeptStyle.KIND_BAR, ALONG, cell(70, 36)) == "kind_bar_cell"
    assert vid(KeptStyle.TOWER, ALONG, cell(63.5, 88.9)) == "tower_cell"


@pytest.mark.parametrize("medium", [ql(62), ql(29), pt(24), pt(18)])
def test_the_tower_stays_the_tower_when_along_is_asked_and_says_why(medium: Medium) -> None:
    """Where the medium has a Tower, a stored ``along`` draws it across with the reason, never
    another style (Codex on #555)."""
    automatic = resolve_variant(KeptStyle.TOWER, None, "thing", medium)
    along = resolve_variant(KeptStyle.TOWER, ALONG, "thing", medium)
    assert along == dataclasses.replace(automatic, direction_note="tower_is_stacked")
    assert effective_direction(KeptStyle.TOWER, ALONG, medium) is ACROSS
    assert available_directions(KeptStyle.TOWER, medium)[ALONG] == "tower_is_stacked"


def test_a_style_without_a_form_falls_back_inside_the_direction() -> None:
    name_first = resolve_variant(KeptStyle.NAME_FIRST, None, "thing", ql(62))
    assert name_first.id == "headline"
    assert name_first.fallback_from is KeptStyle.NAME_FIRST

    bar = resolve_variant(KeptStyle.KIND_BAR, ALONG, "thing", ql(29))
    assert bar.id == "kept_ql29"
    assert bar.fallback_from is KeptStyle.KIND_BAR

    stacked = resolve_variant(KeptStyle.NAME_FIRST, ACROSS, "thing", ql(62))
    assert stacked.id == "headline_stacked"
    assert stacked.fallback_from is KeptStyle.NAME_FIRST

    exact = resolve_variant(KeptStyle.KEPT, ALONG, "thing", ql(29))
    assert exact.fallback_from is None


def test_a_direction_without_any_variant_uses_the_other_direction_and_says_so() -> None:
    variant = resolve_variant(KeptStyle.KEPT, ACROSS, "thing", pt(12))
    assert variant.id == "kept_tape_12"
    assert variant.direction is ALONG
    assert variant.direction_note == "tape_too_narrow_for_across"

    ql29 = resolve_variant(KeptStyle.KEPT, ACROSS, "thing", ql(29))
    assert ql29.id == "kept_ql29"
    assert ql29.direction_note == "ql29_across_tower_only"

    plain = resolve_variant(KeptStyle.KEPT, ALONG, "thing", pt(12))
    assert plain.direction_note is None


def test_tower_is_across_also_with_automatic_on_rolls_and_tape() -> None:
    for medium in (ql(62), ql(29), pt(24), pt(18)):
        variant = resolve_variant(KeptStyle.TOWER, None, "thing", medium)
        assert variant.id.startswith("tower")
        assert variant.arrangement == "stacked"
        assert variant.direction is ACROSS
        assert effective_direction(KeptStyle.TOWER, None, medium) is ACROSS
    narrow = resolve_variant(KeptStyle.TOWER, None, "thing", pt(12))
    assert narrow.style is KeptStyle.KEPT
    assert narrow.arrangement == "side_by_side"
    assert narrow.fallback_from is KeptStyle.TOWER


def test_automatic_on_ql_62_is_the_approved_compact_label() -> None:
    variant = resolve_variant(KeptStyle.KEPT, None, "container", ql(62))
    assert variant.id == "kept_compact"
    assert variant.direction is ACROSS
    assert effective_direction(KeptStyle.KEPT, None, ql(62)) is ACROSS
    for medium in (ql(29), pt(24), pt(9), cell(70, 36)):
        assert effective_direction(KeptStyle.KEPT, None, medium) is ALONG


def test_ql_102_and_other_roll_widths_have_no_kept_variants() -> None:
    for width in (102, 38, 50, 54):
        assert not has_kept_variants(ql(width))
        with pytest.raises(VariantUnavailable):
            effective_direction(KeptStyle.KEPT, None, ql(width))
        with pytest.raises(VariantUnavailable):
            resolve_variant(KeptStyle.KEPT, None, "thing", ql(width))
    for medium in (ql(62), ql(29), pt(24), pt(4), cell(70, 36)):
        assert has_kept_variants(medium)


def test_qr_content_follows_the_tape_width() -> None:
    def qr(width: int) -> str:
        return resolve_variant(KeptStyle.KEPT, ALONG, "thing", pt(width)).qr

    assert qr(9) == "short_code"
    assert qr(6) == "short_code"
    for width in (12, 18, 24):
        assert qr(width) == "address"
    assert qr(4) == "none"
    assert resolve_variant(KeptStyle.NAME_FIRST, ALONG, "thing", pt(9)).qr == "none"
    for medium in (ql(62), ql(29), cell(70, 36), cell(25.4, 10)):
        assert resolve_variant(KeptStyle.KEPT, None, "thing", medium).qr == "address"


def test_available_directions_name_the_reason() -> None:
    assert available_directions(KeptStyle.KEPT, ql(62)) == {
        ALONG: "ql62_across_only",
        ACROSS: None,
    }
    assert available_directions(KeptStyle.KEPT, ql(29))[ACROSS] == "ql29_across_tower_only"
    assert available_directions(KeptStyle.TOWER, ql(29))[ACROSS] is None
    assert available_directions(KeptStyle.KEPT, pt(12))[ACROSS] == "tape_too_narrow_for_across"
    assert available_directions(KeptStyle.KEPT, pt(24)) == {ALONG: None, ACROSS: None}
    assert available_directions(KeptStyle.TOWER, ql(62))[ALONG] == "tower_is_stacked"
    assert available_directions(KeptStyle.TOWER, cell(63.5, 88.9)) == {ALONG: None, ACROSS: None}
    assert available_directions(KeptStyle.KEPT, ql(102))[ALONG] == "no_kept_variants"
    assert available_directions(KeptStyle.KEPT, cell(25.4, 5))[ACROSS] == "cell_too_small"


def test_cell_thresholds_are_cell_sizes() -> None:
    def vid(w: float, h: float) -> tuple[str, int]:
        v = resolve_variant(KeptStyle.KEPT, ALONG, "thing", cell(w, h))
        return v.id, v.lines

    assert vid(66.7, 25.4)[1] == 3
    assert vid(45.7, 25.4)[1] == 3
    assert vid(38.1, 21.2)[1] == 2
    assert vid(70, 24.9)[1] == 2
    assert vid(70, 25.0)[1] == 3
    assert vid(25.4, 10) == ("qr_and_code", 1)
    assert vid(37.9, 30)[0] == "qr_and_code"
    with pytest.raises(VariantUnavailable):
        resolve_variant(KeptStyle.KEPT, ALONG, "thing", cell(25.4, 9.9))
    with pytest.raises(VariantUnavailable):
        resolve_variant(KeptStyle.KEPT, None, "thing", cell(9.9, 30))


def test_across_in_a_70x36_cell_gives_qr_and_code_and_the_tower_falls_back() -> None:
    kept = resolve_variant(KeptStyle.KEPT, ACROSS, "thing", cell(70, 36))
    assert kept.id == "qr_and_code"
    assert kept.cell_turned is True
    tower = resolve_variant(KeptStyle.TOWER, ACROSS, "thing", cell(70, 36))
    assert tower.style is KeptStyle.KEPT
    assert tower.id == "qr_and_code"
    assert tower.fallback_from is KeptStyle.TOWER


def test_automatic_tower_in_a_63_5_x_88_9_cell_draws_tower_cell_unturned() -> None:
    for direction in (None, ALONG):
        variant = resolve_variant(KeptStyle.TOWER, direction, "thing", cell(63.5, 88.9))
        assert variant.id == "tower_cell"
        assert variant.cell_turned is False
        assert variant.fallback_from is None
        assert variant.arrangement == "stacked"
    assert effective_direction(KeptStyle.TOWER, None, cell(63.5, 88.9)) is ALONG


def test_explicit_across_in_the_same_cell_turns_it_and_the_tower_falls_back() -> None:
    variant = resolve_variant(KeptStyle.TOWER, ACROSS, "thing", cell(63.5, 88.9))
    assert variant.cell_turned is True
    assert variant.style is KeptStyle.KEPT
    assert variant.fallback_from is KeptStyle.TOWER
    assert variant.direction is ACROSS
    assert variant.lines == 3
    assert effective_direction(KeptStyle.TOWER, ACROSS, cell(63.5, 88.9)) is ACROSS


def test_across_in_a_portrait_cell_turns_a_side_by_side_label() -> None:
    variant = resolve_variant(KeptStyle.KEPT, ACROSS, "thing", cell(63.5, 88.9))
    assert variant.cell_turned is True
    assert variant.arrangement == "side_by_side"
    assert variant.lines == 3
    unturned = resolve_variant(KeptStyle.KEPT, None, "thing", cell(63.5, 88.9))
    assert unturned.cell_turned is False


def test_printed_code_groups_three_and_three_like_kept_and_never_uses_u2011() -> None:
    assert printed_code("K7D2QX") == "K7D-2QX"
    assert chr(0x2011) not in printed_code("K7D2QX")
    assert printed_code("AB") == "AB"
    assert printed_code("ABCDEFG") == "ABCDEFG"


def test_a_container_on_12_mm_tape_has_three_lines_like_a_thing_in_both_styles() -> None:
    for style in (KeptStyle.KEPT, KeptStyle.NAME_FIRST):
        assert resolve_variant(style, ALONG, "container", pt(12)).lines == 3
        assert resolve_variant(style, ALONG, "thing", pt(12)).lines == 3
    assert resolve_variant(KeptStyle.NAME_FIRST, ALONG, "thing", ql(29)).lines == 3
    assert resolve_variant(KeptStyle.KEPT, ALONG, "thing", pt(9)).lines == 2
    assert resolve_variant(KeptStyle.NAME_FIRST, ALONG, "thing", pt(9)).lines == 2
    assert resolve_variant(KeptStyle.KEPT, ALONG, "thing", pt(6)).lines == 1
    assert resolve_variant(KeptStyle.KEPT, ALONG, "container", pt(24)).lines == 3


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("style", list(KeptStyle))
def test_along_on_ql_62_is_the_automatic_form_of_the_style_with_a_note(
    style: KeptStyle, kind: Kind
) -> None:
    """A Kept label is never printed along the 62 mm roll (printed 2026-12-25): a stored or
    asked ``along`` draws what Automatic draws and says why."""
    automatic = resolve_variant(style, None, kind, ql(62))
    along = resolve_variant(style, ALONG, kind, ql(62))
    assert automatic.direction_note is None
    assert automatic.direction is ACROSS
    reason = "tower_is_stacked" if style is KeptStyle.TOWER else "ql62_across_only"
    assert along == dataclasses.replace(automatic, direction_note=reason)
    assert effective_direction(style, ALONG, ql(62)) is ACROSS
    assert available_directions(style, ql(62))[ALONG] == reason
    assert available_directions(style, ql(62))[ACROSS] is None


@pytest.mark.parametrize("style", [KeptStyle.KEPT, KeptStyle.CLASSIC])
def test_along_stays_where_it_means_something(style: KeptStyle) -> None:
    for medium in (ql(29), pt(24), pt(18), pt(12), cell(70, 36)):
        variant = resolve_variant(style, ALONG, "thing", medium)
        assert variant.direction is ALONG, (medium, style)
        assert variant.direction_note is None, (medium, style)
        assert available_directions(style, medium)[ALONG] is None


def test_the_resolved_direction_is_the_effective_direction() -> None:
    for medium, style, direction, kind in itertools.product(
        TAPES + CELLS, KeptStyle, DIRECTIONS, KINDS
    ):
        variant = resolve_variant(style, direction, kind, medium)
        assert variant.direction is effective_direction(style, direction, medium)


def test_an_available_direction_resolves_to_itself_without_a_note() -> None:
    for medium, style in itertools.product(TAPES + CELLS, KeptStyle):
        for wanted, reason in available_directions(style, medium).items():
            if reason is not None:
                continue
            variant = resolve_variant(style, wanted, "thing", medium)
            assert variant.direction is wanted, (medium, style, wanted)
            assert variant.direction_note is None, (medium, style, wanted)


def test_no_variant_breaks_the_print_rules() -> None:
    for medium, style, direction, kind in itertools.product(
        TAPES + CELLS, KeptStyle, DIRECTIONS, KINDS
    ):
        v = resolve_variant(style, direction, kind, medium)
        if v.id.startswith("classic"):
            # the generic layout decides the module size, as in rc.2 (the narrow tapes and QL 29
            # fall back to the Kept style and are checked below)
            assert v.module_dots is None, v.id
            continue
        if medium.kind == "cell":
            # the renderer fits the module size to the cell box (Task 9)
            assert v.module_dots is None, v.id
            continue
        if v.qr == "address":
            assert v.module_dots is not None and v.module_dots >= 2, (v.id, medium)
        if v.qr == "short_code":
            assert v.module_dots is not None and v.module_dots >= 1, v.id
        if v.qr == "none":
            assert v.module_dots is None, v.id
        if medium.kind == "pt":
            assert medium.width_mm is not None
            if medium.width_mm <= 9:
                assert v.qr != "address", (v.id, medium)
                assert v.lines <= (2 if medium.width_mm == 9 else 1), (v.id, medium)
            if v.arrangement == "stacked":
                assert medium.width_mm >= 18, v.id


def test_the_lines_and_module_sizes_of_the_stacked_bar_and_tower_forms_are_pinned() -> None:
    """``lines`` is what the renderers draw: code, name and path (the Kind bar's code sits in
    its bar), the QR code at the module size of the table (spec 5.2)."""
    rows = [
        ("kept_stacked", KeptStyle.KEPT, ql(62), ACROSS, 12),
        ("kind_bar", KeptStyle.KIND_BAR, ql(62), None, 6),
        ("kind_bar_stacked", KeptStyle.KIND_BAR, ql(62), ACROSS, 10),
        ("tower", KeptStyle.TOWER, ql(62), None, 12),
        ("tower_ql29", KeptStyle.TOWER, ql(29), None, 8),
        ("kept_stacked_tape", KeptStyle.KEPT, pt(24), ACROSS, 4),
        ("kept_stacked_tape", KeptStyle.KEPT, pt(18), ACROSS, 3),
        ("kind_bar_stacked_tape", KeptStyle.KIND_BAR, pt(24), ACROSS, 4),
        ("tower_tape", KeptStyle.TOWER, pt(18), None, 3),
    ]
    for variant_id, style, medium, direction, dots in rows:
        v = resolve_variant(style, direction, "thing", medium)
        assert (v.id, v.lines, v.qr, v.module_dots) == (variant_id, 3, "address", dots)
        assert v.arrangement == ("side_by_side" if v.id == "kind_bar" else "stacked")


def test_a_12_mm_width_is_p_touch_tape_even_though_the_ql_has_a_12_mm_roll() -> None:
    """The tape width carries no printer family, so the QL 12 mm DK roll draws the P-touch 12 mm
    forms, as every generic layout does (#381); spec section 3 and the learnings say so."""
    from app.integrations.kept.styles import QL_ROLL_WIDTHS, medium_for_tape

    assert 12 not in QL_ROLL_WIDTHS
    assert medium_for_tape(12).kind == "pt"
