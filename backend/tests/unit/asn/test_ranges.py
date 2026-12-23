# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The number list of the ASN preview as typed runs (spec 10.1).

The backend hands out *runs of neighbouring numbers* and an open tail, never a sentence: the
display text ("ASN00107, 00112, 00118-00121, then from 00461", and its German form) is composed by
the frontend, which can translate it (Lingui). The examples of the old text form live here as runs.
"""

from __future__ import annotations

import dataclasses

import pytest
from app.asn.ranges import NumberRun, NumberRuns, number_runs


def _r(*runs: tuple[int, int], open_from: int | None = None) -> NumberRuns:
    return NumberRuns(
        runs=tuple(NumberRun(first, last) for first, last in runs), open_from=open_from
    )


def test_the_example_list_is_three_runs() -> None:
    # ASN00107, 00112, 00118-00121 (the frontend writes the text)
    assert number_runs([107, 112, 118, 119, 120, 121]) == _r((107, 107), (112, 112), (118, 121))


def test_an_open_tail_is_a_field_of_its_own() -> None:
    # ... , then from 00461
    assert number_runs([107, 112, 118, 119, 120, 121], open_from=461) == _r(
        (107, 107), (112, 112), (118, 121), open_from=461
    )


def test_a_single_number_and_an_empty_list() -> None:
    assert number_runs([107]) == _r((107, 107))
    assert number_runs([]) == _r()


def test_an_open_tail_alone_has_no_run() -> None:
    # from ASN00461
    assert number_runs([], open_from=461) == _r(open_from=461)


def test_neighbours_are_one_run_whatever_their_count() -> None:
    # The backend does not decide how two or three neighbours are written: that is presentation.
    assert number_runs([5, 6]) == _r((5, 6))
    assert number_runs([5, 6, 7]) == _r((5, 7))
    assert number_runs([1, 2, 3, 4, 9]) == _r((1, 4), (9, 9))


def test_the_input_order_and_duplicates_do_not_matter() -> None:
    assert number_runs([121, 107, 119, 118, 120, 112, 107]) == _r(
        (107, 107), (112, 112), (118, 121)
    )


def test_a_huge_list_of_one_run_is_one_run() -> None:
    assert number_runs(list(range(1, 50_001))) == _r((1, 50_000))


def test_a_run_knows_its_size() -> None:
    assert NumberRun(118, 121).size == 4
    assert NumberRun(7, 7).size == 1


def test_a_run_and_the_list_are_frozen_values() -> None:
    run = NumberRun(1, 2)
    with pytest.raises(dataclasses.FrozenInstanceError):
        run.last = 5  # type: ignore[misc]
    runs = number_runs([1, 2])
    with pytest.raises(dataclasses.FrozenInstanceError):
        runs.open_from = 9  # type: ignore[misc]
    assert isinstance(runs.runs, tuple)  # not a list a caller could grow


@pytest.mark.parametrize("bad", [[0], [-5, 3], [107, 0], [4_294_967_296]])
def test_a_number_outside_one_to_the_paperless_maximum_is_refused(bad: list[int]) -> None:
    with pytest.raises(ValueError, match="number"):
        number_runs(bad)


@pytest.mark.parametrize("bad", [[True], ["5"], [1.5], [None]])
def test_a_number_that_is_not_an_integer_is_refused(bad: list[object]) -> None:
    with pytest.raises(TypeError):
        number_runs(bad)  # type: ignore[arg-type]


def test_an_open_tail_below_one_is_refused() -> None:
    with pytest.raises(ValueError, match="number"):
        number_runs([1], open_from=0)


@pytest.mark.parametrize("open_from", [121, 120, 50, 1])
def test_an_open_tail_must_lie_above_the_last_run(open_from: int) -> None:
    # "and then everything from here on" below or inside the list says the opposite of the list.
    with pytest.raises(ValueError, match="open_from"):
        number_runs([107, 118, 119, 120, 121], open_from=open_from)


def test_an_open_tail_directly_above_the_last_run_is_fine() -> None:
    assert number_runs([107, 108], open_from=109).open_from == 109


def test_a_run_must_be_ordered_and_inside_the_asn_space() -> None:
    with pytest.raises(ValueError, match="number"):
        NumberRun(5, 4)
    with pytest.raises(ValueError, match="number"):
        NumberRun(0, 4)
