# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The text of an ASN label (spec 10.1, 10.7): instance prefix, optional marker, padded number."""

from __future__ import annotations

import pytest
from app.asn.text import MAX_NUMBER, asn_text


def test_text_starts_with_instance_prefix() -> None:
    assert asn_text("ASN", "", 107, 5).startswith("ASN")
    assert asn_text("ASN", "GEM", 20107, 5).startswith("ASN")
    assert asn_text("BOX", "GEM", 20107, 5).startswith("BOX")


def test_text_with_marker_is_prefix_marker_hyphen_padded_number() -> None:
    assert asn_text("ASN", "GEM", 20107, 5) == "ASN-GEM-20107"
    assert asn_text("ASN", "GEM", 7, 5) == "ASN-GEM-00007"


def test_text_without_marker_is_prefix_padded_number() -> None:
    assert asn_text("ASN", "", 107, 5) == "ASN00107"


def test_a_number_wider_than_the_padding_is_not_cut() -> None:
    assert asn_text("ASN", "", 1234567, 5) == "ASN1234567"


def test_a_digit_in_the_instance_prefix_is_allowed() -> None:
    # Paperless strips the prefix by length before it removes the non-digits (spec 10.1).
    assert asn_text("A5N", "", 107, 5) == "A5N00107"


@pytest.mark.parametrize("marker", ["G3M", "3", "GEM2", "20"])
def test_asn_text_refuses_a_marker_with_a_digit(marker: str) -> None:
    # The user-facing check is Task 24's `asn_marker_has_digits`; the function guards its input.
    with pytest.raises(ValueError, match="marker"):
        asn_text("ASN", marker, 107, 5)


@pytest.mark.parametrize("marker", ["G-M", "GE M", "GÉM", "ABCDEFGHI"])
def test_asn_text_refuses_a_marker_that_is_not_up_to_eight_letters(marker: str) -> None:
    with pytest.raises(ValueError, match="marker"):
        asn_text("ASN", marker, 107, 5)


def test_the_marker_message_says_ascii_letters() -> None:
    # The rule is ASCII only (``É`` is a letter, but Paperless' parser and the CHECK are ASCII).
    with pytest.raises(ValueError, match="ASCII letters"):
        asn_text("ASN", "GÉM", 107, 5)


def test_an_empty_prefix_is_refused() -> None:
    with pytest.raises(ValueError, match="prefix"):
        asn_text("", "", 107, 5)


@pytest.mark.parametrize("number", [0, -1, -107, MAX_NUMBER + 1])
def test_a_number_outside_one_to_the_paperless_maximum_is_refused(number: int) -> None:
    with pytest.raises(ValueError, match="number"):
        asn_text("ASN", "", number, 5)


def test_the_largest_number_is_accepted() -> None:
    assert asn_text("ASN", "", MAX_NUMBER, 10) == "ASN4294967295"


@pytest.mark.parametrize("padding", [0, 2, 11, -3])
def test_padding_outside_three_to_ten_is_refused(padding: int) -> None:
    with pytest.raises(ValueError, match="padding"):
        asn_text("ASN", "", 107, padding)
