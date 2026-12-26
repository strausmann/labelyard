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
    "en": REPO / "website/src/content/docs/using/asn-labels.mdx",
    "de": REPO / "website/src/content/docs/de/using/asn-labels.mdx",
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


@pytest.mark.parametrize("language", sorted(PAGES))
def test_the_page_tells_a_prefix_the_hub_cannot_write_and_what_the_check_forgets(
    language: str,
) -> None:
    text = PAGES[language].read_text(encoding="utf-8")
    for word in ("mismatch_kind", "not_writable"):
        assert f"`{word}`" in text, (language, word)
    exact = {"en": "character for character", "de": "Zeichen für Zeichen"}[language]
    assert exact in text  # review N4: the comparison is exact
    # review M2: the one gap that is left open is named, not hidden
    assert {"en": "no check", "de": "keine Prüfung"}[language] in text


def _description(path_end: str) -> str:
    from app.api.routes.asn import router

    found = [
        route.description
        for route in router.routes
        if getattr(route, "path", "").endswith(path_end) and hasattr(route, "description")
    ]
    assert len(found) == 1, path_end
    return str(found[0])


def test_the_routes_say_what_they_store_and_what_a_check_deletes() -> None:
    confirmation = _description("/prefix-confirmation")
    assert "stores nothing" in confirmation and "`match`" in confirmation  # review I2
    check = _description("/prefix-check")
    assert "deletes" in check and "idempotent" in check  # review I2: a GET that writes says so
    assert "`mismatch_kind`" in check and "`not_writable`" in check  # review I1
    assert "`asn_busy`" in check  # review M3
    assert "does not poll" in check or "do not poll" in check  # review N2
