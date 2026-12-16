# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""fit_path: a place path cut at the front (1.9.0 P5b, #551, ADR 0091)."""

from __future__ import annotations

import unicodedata

from app.integrations.kept.path import fit_path

STEPS = ["UG", "Büro", "Regal 2", "Fach 3"]


def chars(text: str) -> int:
    return len(text)


def test_a_path_that_fits_is_joined_whole() -> None:
    assert fit_path(STEPS, chars, 100) == "UG \u203a Büro \u203a Regal 2 \u203a Fach 3"


def test_fit_path_cuts_at_the_front_and_keeps_the_last_steps() -> None:
    assert fit_path(STEPS, chars, 24) == "… \u203a Regal 2 \u203a Fach 3"
    assert fit_path(STEPS, chars, 14) == "… \u203a Fach 3"


def test_fit_path_last_two_steps() -> None:
    assert fit_path(STEPS, chars, 100, last_steps=2) == "… \u203a Regal 2 \u203a Fach 3"
    assert fit_path(["Büro", "Regal"], chars, 100, last_steps=2) == "Büro \u203a Regal"


def test_fit_path_never_returns_more_than_max_width() -> None:
    def wide(text: str) -> int:
        return sum(3 if ch == "W" else 1 for ch in text)

    names = ["WWWW", "WW", "Regal", "WWWWWWWW"]
    for width in range(0, 60):
        assert wide(fit_path(names, wide, width)) <= width
        assert wide(fit_path(names, wide, width, last_steps=2)) <= width


def test_a_single_step_longer_than_the_line_is_cut_inside_the_step() -> None:
    assert fit_path(["Werkstattregal Nummer 2"], chars, 10) == "\u2026Nummer 2"


def test_last_steps_zero_leaves_only_the_ellipsis() -> None:
    assert fit_path(STEPS, chars, 100, last_steps=0) == "\u2026"


def test_last_steps_larger_than_the_path_changes_nothing() -> None:
    assert fit_path(["UG", "B\u00fcro"], chars, 100, last_steps=5) == "UG \u203a B\u00fcro"


def test_blank_steps_are_left_out() -> None:
    assert fit_path(["", "  ", "A"], chars, 9) == "A"


def test_a_too_wide_step_with_last_steps_is_cut_inside() -> None:
    out = fit_path(["UG", "Werkstattregal Nummer 2"], chars, 10, last_steps=1)
    assert out == "\u2026Nummer 2"


def test_the_cut_inside_a_step_never_starts_with_half_a_character() -> None:
    # "e" + combining acute, then a family emoji joined by ZWJ: a slice may start inside either.
    step = "Regal e\u0301\U0001f468\u200d\U0001f469\u200d\U0001f467"
    for width in range(1, len(step)):
        out = fit_path([step], chars, width)
        tail = out[1:]
        assert not tail or (
            unicodedata.combining(tail[0]) == 0 and tail[0] not in "\u200d\ufe0e\ufe0f"
        )
        assert len(out) <= width


def test_an_empty_path_is_empty() -> None:
    assert fit_path([], chars, 10) == ""
