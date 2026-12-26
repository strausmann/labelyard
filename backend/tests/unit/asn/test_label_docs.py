# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN page states what the label design refuses (1.9.0 P4, #151, review 28a, I2).

A label that does not fit the cell is refused before anything is reserved, with a code of its own
per reason. A refusal that the page does not name is one a person cannot act on. The page exists in
two languages; both are checked, and so is the table that the frontend reads the codes from.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.asn.errors import ERRORS
from app.asn.job import JOB_ERROR_CODES
from app.asn.labels import REFUSAL_CODES

pytestmark = pytest.mark.repo_guard

REPO = Path(__file__).resolve().parents[4]
PAGES = {
    "en": REPO / "website/src/content/docs/using/asn-labels.mdx",
    "de": REPO / "website/src/content/docs/de/using/asn-labels.mdx",
}


def test_every_refusal_reason_has_a_registered_422_code_with_a_text_of_its_own() -> None:
    assert set(REFUSAL_CODES) == {"qr", "text"}
    texts = set()
    for code in REFUSAL_CODES.values():
        status, text = ERRORS[code]
        assert status == 422
        texts.add(text)
    assert len(texts) == 2  # the two reasons are told apart


@pytest.mark.parametrize("language", sorted(PAGES))
def test_the_page_names_both_refusal_codes_and_the_prefix_reach(language: str) -> None:
    text = PAGES[language].read_text(encoding="utf-8")
    for code in REFUSAL_CODES.values():
        assert f"`{code}`" in text, (language, code)
    assert "25.4 x 10" in text or "25,4 x 10" in text  # the cell the reach is stated for
    assert "LABELYARD_PDF_FONT" in text  # the font override and the widest digit


FRONTEND_TABLE = REPO / "frontend/src/features/sheets/errors.ts"


@pytest.mark.parametrize("language", sorted(PAGES))
def test_the_page_names_every_refusal_of_the_job(language: str) -> None:
    """Task 28b1: a refusal the page does not name is one a person cannot act on."""
    text = PAGES[language].read_text(encoding="utf-8")
    for code in JOB_ERROR_CODES:
        assert f"`{code}`" in text, (language, code)


def test_every_refusal_of_the_job_is_registered_and_in_the_frontend_table() -> None:
    table = FRONTEND_TABLE.read_text(encoding="utf-8")
    for code in JOB_ERROR_CODES:
        assert code in ERRORS, code
        assert f'case "{code}":' in table, code


def test_the_api_reference_lists_every_refusal_the_preview_and_the_job_can_give() -> None:
    """Review of 28b2, M3: a code the route can answer but its OpenAPI entry does not list is one a
    client reading the reference never learns about. ``asn_number_taken`` and ``asn_series_changed``
    are the retry's (``POST /jobs/{id}/retry``); the preview gives the refusals of the numbers and
    of the sheet, the job all of the others."""
    from app.api.routes import asn as routes

    retry_only = {"asn_number_taken", "asn_series_changed"}
    assert set(JOB_ERROR_CODES) - retry_only <= set(routes._JOB_CODES)
    from_the_preview = {
        "asn_count_above_room",
        "asn_series_exhausted",
        "asn_series_short",
        "asn_sheet_full",
        "asn_sheet_not_usable",
    }
    assert from_the_preview <= set(routes._PREVIEW_CODES)


def test_the_notes_of_the_refusals_name_every_field_their_detail_carries() -> None:
    from app.api.routes import asn as routes

    notes = routes._DETAIL_NOTES
    assert {"fill", "room"} <= {word for text in notes.values() for word in _words(text)}
    assert set(notes) == {"asn_count_above_room", "asn_series_exhausted", "asn_series_short"}


def _words(text: str) -> set[str]:
    return {part.strip("`.,") for part in text.split() if part.startswith("`")}


def test_the_refusal_texts_of_the_job_name_no_value_and_no_promised_length() -> None:
    for code in JOB_ERROR_CODES:
        text = ERRORS[code][1]
        assert not any(ch.isdigit() for ch in text), code
