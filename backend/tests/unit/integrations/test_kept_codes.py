# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The identifier forms of Kept: the 6-character short code, its links and the id forms."""

from __future__ import annotations

import pytest
from app.integrations.kept.codes import (
    KeptRef,
    canonical_form,
    fold_short_code,
    parse_reference,
    printed_code,
)

THING = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a10"


@pytest.mark.parametrize(
    "text",
    [
        "7KQ-4MZ",
        "7kq-4mz",
        "7kq4mz",
        " 7KQ 4MZ ",
        "7KQ\u20114MZ",  # the non-breaking hyphen a printed code is split with
        "7KQ\u20134MZ",  # an en dash from a copied report
        "https://kept.example.invalid/l/7KQ-4MZ",
        "http://other.example.invalid/sub/l/7kq4mz/",
        "/l/7KQ4MZ",
        "/l/7KQ%E2%80%914MZ",
    ],
)
def test_fold_accepts_hyphen_case_and_links(text: str) -> None:
    assert fold_short_code(text) == "7KQ4MZ"


def test_fold_maps_the_look_alike_letters_onto_the_alphabet() -> None:
    # Crockford: O is 0, I and L are 1 (the alphabet has none of I, L, O, U).
    assert fold_short_code("ab1lo0") == "AB1100"
    assert fold_short_code("OILOIL") == "011011"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "7KQ4M",  # five characters
        "7KQ4MZZ",  # seven characters
        "7KQ4MU",  # U is not in the alphabet
        "7KQ_4M",
        "7KQ.4M",
        "7KQ 4M!",
        "https://kept.example.invalid/l/7KQ4M",
        "https://kept.example.invalid/x/7KQ4MZ",  # not the label path
        "ftp://kept.example.invalid/l/7KQ4MZ",
        f"/t/{THING}",  # a thing link carries no short code
        "7KQ4MZ" * 400,
    ],
)
def test_fold_rejects_wrong_length_and_bad_characters(text: str) -> None:
    assert fold_short_code(text) is None


def test_printed_code_is_three_and_three_with_an_ascii_hyphen() -> None:
    assert printed_code("7KQ4MZ") == "7KQ-4MZ"


def test_reference_forms() -> None:
    assert parse_reference("7kq-4mz") == KeptRef("code", "7KQ4MZ")
    assert parse_reference("https://k.example.invalid/l/7KQ4MZ") == KeptRef("code", "7KQ4MZ")
    assert parse_reference(f"/t/{THING.upper()}") == KeptRef("thing", THING)
    assert parse_reference(f"https://k.example.invalid/t/{THING}/") == KeptRef("thing", THING)
    assert parse_reference(THING) == KeptRef("thing", THING)
    assert parse_reference(f"/p/{THING}") == KeptRef("place", THING)
    assert parse_reference(f"place:{THING}") == KeptRef("place", THING)
    assert parse_reference("loc:12") is None
    assert parse_reference("not a kept thing") is None


def test_canonical_form_is_kind_qualified_where_uuids_collide() -> None:
    # A thing id and a place id are both UUIDs: the place one carries its kind.
    assert canonical_form(KeptRef("code", "7KQ4MZ")) == "7KQ4MZ"
    assert canonical_form(KeptRef("thing", THING)) == THING
    assert canonical_form(KeptRef("place", THING)) == f"place:{THING}"


def test_a_code_keeps_its_leading_zeros() -> None:
    # An all-digit code is still a code, not a number: dropping zeros would name another item.
    assert fold_short_code("007123") == "007123"
    assert fold_short_code("7123") is None
