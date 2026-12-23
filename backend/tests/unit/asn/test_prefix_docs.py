# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN page states what the prefix check does (1.9.0 P4, #151, Task 29).

The badge, the confirmation and its three refusals live in code and on the user page, in two
languages. A refusal or a state the page does not name is one a person cannot foresee.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.asn.errors import ERRORS

pytestmark = pytest.mark.repo_guard

REPO = Path(__file__).resolve().parents[4]
PAGES = {
    "en": REPO / "website/src/content/docs/using/asn-labels.md",
    "de": REPO / "website/src/content/docs/de/using/asn-labels.md",
}
CODES = ("asn_prefix_changed", "asn_prefix_mismatch", "asn_prefix_unconfirmed")
STATES = ("match", "mismatch", "cannot_be_checked")
ROUTES = ("prefix-check", "prefix-confirmation")


@pytest.mark.parametrize("language", sorted(PAGES))
def test_the_page_names_the_codes_the_states_and_the_routes_of_the_prefix_check(
    language: str,
) -> None:
    text = PAGES[language].read_text(encoding="utf-8")
    for code in CODES:
        assert code in ERRORS
        assert f"`{code}`" in text, (language, code)
    for word in (*STATES, *ROUTES):
        assert f"`{word}`" in text or f"/{word}" in text, (language, word)
