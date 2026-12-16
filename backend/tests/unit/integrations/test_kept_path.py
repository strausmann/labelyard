# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""fit_path: a place path cut at the front (1.9.0 P5b, #551, ADR 0091)."""

from __future__ import annotations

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
    out = fit_path(["Werkstattregal Nummer 2"], chars, 10)
    assert out.startswith("…")
    assert out.endswith("Nummer 2"[-5:])
    assert len(out) <= 10


def test_an_empty_path_is_empty() -> None:
    assert fit_path([], chars, 10) == ""
