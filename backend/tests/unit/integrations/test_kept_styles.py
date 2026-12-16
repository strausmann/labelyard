# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept style table and the automatic variant choice (1.9.0 P5b, #551): pure, table-driven."""

from __future__ import annotations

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

    assert vid(KeptStyle.KEPT, ALONG, ql(62)) == "kept_large"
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


def test_a_style_without_a_form_falls_back_inside_the_direction() -> None:
    tower = resolve_variant(KeptStyle.TOWER, ALONG, "thing", ql(62))
    assert tower.id == "kept_large"
    assert tower.fallback_from is KeptStyle.TOWER
    assert tower.style is KeptStyle.KEPT

    name_first = resolve_variant(KeptStyle.NAME_FIRST, None, "thing", ql(62))
    assert name_first.id == "headline"
    assert name_first.fallback_from is KeptStyle.NAME_FIRST

    bar = resolve_variant(KeptStyle.KIND_BAR, ALONG, "thing", ql(29))
    assert bar.id == "kept_ql29"
    assert bar.fallback_from is KeptStyle.KIND_BAR

    exact = resolve_variant(KeptStyle.KEPT, ALONG, "thing", ql(62))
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
    assert available_directions(KeptStyle.KEPT, ql(62)) == {ALONG: None, ACROSS: None}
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
    assert printed_code("K7D-2QX".replace("-", "")) == "K7D-2QX"


def test_no_variant_breaks_the_print_rules() -> None:
    for medium, style, direction, kind in itertools.product(
        TAPES + CELLS, KeptStyle, DIRECTIONS, KINDS
    ):
        v = resolve_variant(style, direction, kind, medium)
        assert v.min_text_mm >= 2.5, v.id
        if v.qr == "address" and v.module_dots is not None:
            assert v.module_dots >= 2, (v.id, medium)
        if v.qr == "short_code":
            assert v.module_dots is not None and v.module_dots >= 1, v.id
        if v.qr != "none" and medium.kind == "pt":
            assert v.module_dots is not None
        if medium.kind == "pt" and medium.width_mm is not None and medium.width_mm <= 9:
            assert v.lines <= 1, (v.id, medium)
            if medium.width_mm <= 9:
                assert v.qr != "address", (v.id, medium)
        if medium.kind == "pt" and medium.width_mm is not None and medium.width_mm >= 12:
            assert v.qr == "address" or v.qr == "none"
        # a stacked tape label needs the printable width: only 18 mm and wider
        if medium.kind == "pt" and v.arrangement == "stacked":
            assert medium.width_mm is not None and medium.width_mm >= 18, v.id
