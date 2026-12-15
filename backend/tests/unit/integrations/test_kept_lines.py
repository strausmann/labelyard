# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The line rules of the Kept labels (1.9.0 P4, #173): pure functions, table-driven.

Every name, brand and code is invented.
"""

from __future__ import annotations

import pytest
from app.integrations.kept.lines import (
    LINE_MAX,
    LineMap,
    clean_name_line,
    container_lines,
    line_map,
    place_lines,
    thing_lines,
)

# (name, brand, model, code, expected lines). The first rows are the examples of #173.
CONTAINER_TABLE = [
    (
        "BOX-022-001",
        "IKEA",
        "SAMLA 22 l",
        "7KQ4MZ",
        ("BOX-022-001", "IKEA SAMLA 22 l", "Kept 7KQ-4MZ"),
    ),
    (
        "BOX-022-002",
        "IKEA",
        "Box SAMLA 22 l",
        "7KQ4MZ",
        ("BOX-022-002", "IKEA SAMLA 22 l", "Kept 7KQ-4MZ"),
    ),
    (
        "BOX-014",
        "Acme",
        "Stackbox 14 (14 \u00d7 18 \u00d7 10 cm)",
        "7KQ4MZ",
        ("BOX-014", "Acme Stackbox 14", "Kept 7KQ-4MZ"),
    ),
    ("BOX-1", None, "Stackbox", "7KQ4MZ", ("BOX-1", "Stackbox", "Kept 7KQ-4MZ")),
    ("BOX-2", "Acme", None, "7KQ4MZ", ("BOX-2", "Acme", "Kept 7KQ-4MZ")),
    ("BOX-3", None, None, "7KQ4MZ", ("BOX-3", "", "Kept 7KQ-4MZ")),
    ("BOX-4", "Acme", "Lid", None, ("BOX-4", "Acme Lid", "")),
]


@pytest.mark.parametrize(("name", "brand", "model", "code", "expected"), CONTAINER_TABLE)
def test_container_lines_table(
    name: str, brand: str | None, model: str | None, code: str | None, expected: tuple[str, ...]
) -> None:
    assert container_lines(name, brand, model, code) == expected


def test_container_code_hyphen_is_ascii() -> None:
    line = container_lines("B", None, None, "7KQ4MZ")[2]
    assert line == "Kept 7KQ-4MZ"
    assert line.isascii()


@pytest.mark.parametrize(
    "text",
    [
        "Cables (14 x 18 x 10 cm)",
        "Cables (14 \u00d7 18 \u00d7 10 cm)",
        "Cables (14x18x10cm)",
        "Cables (14\u00d718\u00d710 cm)",
        "Cables (140 x 180 x 100 mm)",
        "Cables (14,5 x 18.5 x 10 cm)",
        "Cables (14 X 18 cm)",
        "Cables   (14 x 18 x 10 cm)  ",
    ],
)
def test_dimension_suffix_variants(text: str) -> None:
    assert clean_name_line(text) == "Cables"


def test_dimension_in_the_middle_or_without_brackets_is_kept() -> None:
    assert clean_name_line("Cables (14 x 18 cm) blue") == "Cables (14 x 18 cm) blue"
    assert clean_name_line("Cables 14 x 18 cm") == "Cables 14 x 18 cm"
    assert clean_name_line("Cables (spare)") == "Cables (spare)"


def test_leading_box_dropped() -> None:
    assert clean_name_line("Box Cables") == "Cables"
    assert clean_name_line("box  Cables") == "Cables"
    assert clean_name_line("BOX Cables (14 x 18 x 10 cm)") == "Cables"


@pytest.mark.parametrize("text", ["Cables", "Boxer Shorts", "Boxes", "Mailbox Key", "", "  "])
def test_name_without_box_prefix_kept(text: str) -> None:
    assert clean_name_line(text) == text.strip()


def test_nothing_is_dropped_down_to_an_empty_line() -> None:
    assert clean_name_line("Box") == "Box"
    assert clean_name_line("(14 x 18 cm)") == "(14 x 18 cm)"
    assert clean_name_line("Box (14 x 18 cm)") == "Box"


def test_place_lines() -> None:
    assert place_lines("Shelf B", "Garage \u203a Workshop", "3PD8RX") == (
        "Shelf B",
        "Garage \u203a Workshop",
        "Kept 3PD-8RX",
    )
    assert place_lines("Garage", None, None) == ("Garage", "", "")


def test_thing_lines_show_place_path() -> None:
    assert thing_lines("Cordless Drill", "Acme DR-18", "Garage \u203a Shelf 2", "9ABCDE") == (
        "Cordless Drill",
        "Acme DR-18",
        "Garage \u203a Shelf 2",
    )
    assert thing_lines("Thing", None, None, None) == ("Thing", "", "")


def test_label_text_bounded() -> None:
    long = "W" * 5000
    for lines in (
        container_lines(long, long, long, "7KQ4MZ"),
        place_lines(long, long, "7KQ4MZ"),
        thing_lines(long, long, long, "7KQ4MZ"),
    ):
        assert all(len(line) <= LINE_MAX for line in lines)
        assert lines[0].startswith("W")


def test_line_map_per_kind_names_the_label_fields() -> None:
    for kind in ("container", "place", "thing"):
        m = line_map(kind)
        assert isinstance(m, LineMap)
        assert m.content_type == "qr_three_lines"
        # Line 1 is the large one of the renderer, line 3 the small one.
        assert m.apply(("one", "two", "three")) == {
            "primary_id": "one",
            "title": "two",
            "secondary": ("three",),
        }


def test_line_map_leaves_empty_lines_out() -> None:
    assert line_map("thing").apply(("one", "", "")) == {
        "primary_id": "one",
        "title": None,
        "secondary": (),
    }
