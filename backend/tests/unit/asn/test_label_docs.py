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
from app.asn.labels import REFUSAL_CODES

pytestmark = pytest.mark.repo_guard

REPO = Path(__file__).resolve().parents[4]
PAGES = {
    "en": REPO / "website/src/content/docs/using/asn-labels.md",
    "de": REPO / "website/src/content/docs/de/using/asn-labels.md",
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
