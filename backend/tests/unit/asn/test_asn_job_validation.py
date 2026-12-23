# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The pure part of the ASN job: the list of numbers the person saw (1.9.0 P4, #151, Task 28,
spec 10.2).

The job validates ``previewed`` before it makes any request to Paperless, so a forged list costs
nothing: every item an integer from 1 to 4294967295, inside the series range, no duplicate, at most
1000 numbers, at most the cells to fill. A bad list is the fixed 422 ``asn_previewed_invalid``,
never a ``ValueError`` and never a 500. Every number is invented.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.asn.errors import AsnApiError
from app.asn.job import MAX_PREVIEWED, validate_previewed

RNG = (20001, 20999)


def test_a_good_list_comes_back_as_it_was_given() -> None:
    assert validate_previewed([20001, 20003, 20002], RNG, cells=10) == [20001, 20003, 20002]


def test_the_edges_of_the_range_are_inside_it() -> None:
    assert validate_previewed([RNG[0], RNG[1]], RNG, cells=2) == [RNG[0], RNG[1]]


def test_the_largest_list_is_a_thousand_numbers() -> None:
    numbers = list(range(20001, 20001 + MAX_PREVIEWED))
    assert validate_previewed(numbers, (20001, 29999), cells=MAX_PREVIEWED) == numbers
    assert MAX_PREVIEWED == 1000


@pytest.mark.parametrize(
    ("raw", "why"),
    [
        (None, "no list"),
        ("20001", "a text is no list"),
        ({"20001": 1}, "a map is no list"),
        ([], "an empty list prints nothing"),
        (["20001"], "a text item"),
        ([20001.0], "a float, also one that is whole"),
        ([20001.5], "a fraction"),
        ([True], "a bool is no number"),
        ([None], "a null"),
        ([[20001]], "a nested list"),
        ([0], "below 1"),
        ([-5], "negative"),
        ([20000], "just below the range"),
        ([21000], "just above the range"),
        ([4294967296], "above the number space of Paperless"),
        ([20001, 20001], "a duplicate"),
        ([20001, 20002, 20001], "a duplicate that is not next to its twin"),
        (list(range(20001, 20001 + MAX_PREVIEWED + 1)), "1001 numbers"),
    ],
)
def test_a_bad_list_is_the_fixed_422_and_never_a_value_error(raw: Any, why: str) -> None:
    with pytest.raises(AsnApiError) as refused:
        validate_previewed(raw, RNG, cells=2000)
    assert refused.value.code == "asn_previewed_invalid", why
    assert refused.value.status == 422, why
    assert refused.value.field == "previewed", why


def test_more_numbers_than_cells_is_refused() -> None:
    with pytest.raises(AsnApiError) as refused:
        validate_previewed([20001, 20002, 20003], RNG, cells=2)
    assert refused.value.code == "asn_previewed_invalid"


def test_the_refusal_names_no_value_the_caller_sent() -> None:
    with pytest.raises(AsnApiError) as refused:
        validate_previewed(["tok-canary-invented"], RNG, cells=2)
    http = refused.value.to_http()
    assert "canary" not in repr(http.detail)


def test_a_range_wider_than_the_number_space_is_not_a_reason_to_accept_zero() -> None:
    with pytest.raises(AsnApiError):
        validate_previewed([0], (0, 100), cells=5)
