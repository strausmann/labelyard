# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The compressed number list of the ASN preview (spec 10.1)."""

from __future__ import annotations

import pytest
from app.asn.ranges import compress

D = "\u2013"  # the en dash between the ends of a range


def _c(numbers: list[int], *, marker: str = "", open_from: int | None = None) -> str:
    return compress(numbers, prefix="ASN", marker=marker, padding=5, open_from=open_from)


def test_compress_examples() -> None:
    assert _c([107, 112, 118, 119, 120, 121]) == f"ASN00107, 00112, 00118{D}00121"


def test_compress_with_a_marker_names_prefix_and_marker_once() -> None:
    assert _c([20107, 20112, 20118, 20119, 20120], marker="GEM") == (
        f"ASN-GEM-20107, 20112, 20118{D}20120"
    )


def test_compress_with_open_tail_says_then_from_00461() -> None:
    assert _c([107, 112, 118, 119, 120, 121], open_from=461) == (
        f"ASN00107, 00112, 00118{D}00121, then from 00461"
    )


def test_compress_single_and_empty() -> None:
    assert _c([107]) == "ASN00107"
    assert _c([]) == ""


def test_an_open_tail_alone_names_the_prefix() -> None:
    assert _c([], open_from=461) == "from ASN00461"
    assert _c([], open_from=461, marker="GEM") == "from ASN-GEM-00461"


def test_two_neighbours_are_listed_and_three_are_a_range() -> None:
    assert _c([5, 6]) == "ASN00005, 00006"
    assert _c([5, 6, 7]) == f"ASN00005{D}00007"


def test_the_input_order_and_duplicates_do_not_matter() -> None:
    assert _c([121, 107, 119, 118, 120, 112, 107]) == f"ASN00107, 00112, 00118{D}00121"


def test_a_range_at_the_start_keeps_the_prefix_once() -> None:
    assert _c([1, 2, 3, 4, 9]) == f"ASN00001{D}00004, 00009"


@pytest.mark.parametrize("bad", [[0], [-5, 3], [107, 0]])
def test_a_number_below_one_is_refused(bad: list[int]) -> None:
    with pytest.raises(ValueError, match="number"):
        _c(bad)


def test_an_open_tail_below_one_is_refused() -> None:
    with pytest.raises(ValueError, match="number"):
        _c([1], open_from=0)


def test_a_huge_list_of_one_run_is_one_range() -> None:
    assert _c(list(range(1, 50_001))) == f"ASN00001{D}50000"
