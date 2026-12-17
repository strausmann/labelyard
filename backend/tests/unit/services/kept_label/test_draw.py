# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The drawing blocks of the Kept labels (1.9.0 P5b, #551, plan Task 5)."""

from __future__ import annotations

import pytest
from app.printer_backends.exceptions import QrPayloadTooLongError
from app.services.kept_label import draw

from tests.unit.services.kept_label.conftest import (
    ADDRESS,
    CODE,
    assert_whole_dots,
    decode,
    ink_box,
)

FACE = draw.font(draw.Face.NAME, 43)


def test_the_qr_symbol_has_exactly_the_asked_dots_per_module() -> None:
    qr = draw.build_qr(ADDRESS, 8, quiet_across=4, quiet_along=2)
    assert qr.size == (29 * 8, 29 * 8)
    assert_whole_dots(qr, (0, 0, *qr.size), 8)
    assert decode(qr) == [ADDRESS]


def test_a_payload_beyond_the_box_is_refused() -> None:
    with pytest.raises(QrPayloadTooLongError):
        draw.build_qr(ADDRESS + "/" + "x" * 60, 8, quiet_across=4, quiet_along=2)


def test_the_bare_code_qr_is_version_1_at_the_asked_dots() -> None:
    bare = draw.build_code_qr(CODE, 2)
    assert (bare.modules, bare.module_px) == (21, 2)
    assert decode(bare.image) == [CODE]


def test_wrap_breaks_at_spaces_and_ends_the_last_line_in_an_ellipsis() -> None:
    width = 300
    text = "Cordless drill with two batteries and a case for the workshop shelf"
    lines = draw.wrap(text, FACE, width, 2)
    assert len(lines) == 2 and lines[-1].endswith("…")
    assert all(FACE.getlength(line) <= width for line in lines)


def test_wrap_keeps_a_text_that_fits_whole() -> None:
    assert draw.wrap("Drill", FACE, 300, 2) == ["Drill"]


def test_the_ellipsis_alone_when_not_even_one_letter_fits() -> None:
    assert draw.ellipsize("Drill", FACE, 1) == "…"


def test_the_text_of_a_huge_name_is_bounded_before_measuring() -> None:
    lines = draw.wrap("ab " * 5000, FACE, 300, 2)
    assert len(lines) == 2 and lines[-1].endswith("…")


def test_finish_gives_a_one_bit_image() -> None:
    qr = draw.build_qr(ADDRESS, 6, quiet_across=4, quiet_along=2)
    assert draw.finish(qr).mode == "1" and ink_box(qr)


def test_invisible_format_characters_are_dropped_not_substituted() -> None:
    for invisible in ("​", "⁠", "‎", "‏", "‍", "️", "︎"):
        assert draw.printable(f"a{invisible}b", FACE) == "ab"


def test_an_emoji_zwj_sequence_is_one_question_mark() -> None:
    family = "\U0001f468‍\U0001f469‍\U0001f467️"
    assert draw.printable(f"x{family}y", FACE) == "x?y"
