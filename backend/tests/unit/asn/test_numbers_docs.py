# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN page states what the numbers API does (1.9.0 P4, #151, Task 27).

The state table, the wait of the long read, the stale days and the error codes live in code, in the
spec and in the user page. A row the page does not show, or a figure that differs from the code, is
a refusal or a wait the person cannot foresee. The page exists in two languages; both are checked.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.asn import service
from app.asn.errors import ERRORS
from app.models.asn import ASN_RESERVATION_STATES
from app.settings_store.registry import PAPERLESS_ASN_STALE_DAYS_KEY, SETTINGS

pytestmark = pytest.mark.repo_guard

REPO = Path(__file__).resolve().parents[4]
PAGES = {
    "en": REPO / "website/src/content/docs/using/asn-labels.mdx",
    "de": REPO / "website/src/content/docs/de/using/asn-labels.mdx",
}
SPEC = REPO / "docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md"
#: The codes the numbers routes answer; each is in the table of ``app.asn.errors`` and on the page.
CODES = (
    "asn_busy",
    "asn_number_not_found",
    "asn_number_state_conflict",
    "asn_release_needs_confirmation",
    "asn_too_many_documents",
    "integration_lookup_failed",
)


@pytest.mark.parametrize("language", sorted(PAGES))
def test_the_page_has_a_row_for_every_state_in_the_table_of_lost_and_release(
    language: str,
) -> None:
    text = PAGES[language].read_text(encoding="utf-8")
    rows = {
        line.split("|")[1].strip().lower() for line in text.splitlines() if line.startswith("| ")
    }
    for state in ASN_RESERVATION_STATES:
        assert state in rows, (language, state)  # one row of the table of what each state answers


@pytest.mark.parametrize("language", sorted(PAGES))
def test_the_page_names_the_codes_the_routes_answer(language: str) -> None:
    text = PAGES[language].read_text(encoding="utf-8")
    for code in CODES:
        assert code in ERRORS
        assert f"`{code}`" in text, (language, code)


def test_the_page_states_the_wait_and_the_stale_days_of_the_code() -> None:
    wait = int(service.ASN_READ_WAIT_S)
    days = SETTINGS[PAPERLESS_ASN_STALE_DAYS_KEY].default
    for language, path in PAGES.items():
        text = path.read_text(encoding="utf-8")
        assert f"{wait} " in text, (language, "the wait of the long read")
        assert f"{days} " in text, (language, "the stale days")


def test_the_spec_says_the_outcome_rule_holds_per_page_job() -> None:
    text = SPEC.read_text(encoding="utf-8")
    assert "The rule holds **per page job**" in text
    assert "keeps **all** its numbers" not in text  # the sentence that said otherwise
