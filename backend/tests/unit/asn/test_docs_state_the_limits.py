# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Paperless connection page states what the code limits and promises (review findings 3, 11).

The limits (connections, series) and the promise of the address check live in code, in ADR 0083
and in the pages for the operator. The pages must not drift from the code: a limit the page does
not name is a refusal the person cannot foresee, and a promise the code does not keep is worse.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.asn.connections import MAX_CONNECTIONS
from app.asn.series import MAX_SERIES_PER_CONNECTION

pytestmark = pytest.mark.repo_guard

REPO = Path(__file__).resolve().parents[4]
PAGES = {
    "en": REPO / "website/src/content/docs/integrations/paperless.md",
    "de": REPO / "website/src/content/docs/de/integrations/paperless.md",
}
ADR = REPO / "docs/decisions/0083-paperless-connections-and-asn-series.md"


@pytest.mark.parametrize("lang", sorted(PAGES))
def test_the_page_names_both_limits(lang: str) -> None:
    text = PAGES[lang].read_text(encoding="utf-8")
    assert f"{MAX_CONNECTIONS} connections" in text or f"{MAX_CONNECTIONS} Verbindungen" in text
    assert f"{MAX_SERIES_PER_CONNECTION} series" in text or (
        f"{MAX_SERIES_PER_CONNECTION} Serien" in text
    )


@pytest.mark.parametrize("lang", sorted(PAGES))
def test_the_page_says_what_the_address_check_cannot_tell(lang: str) -> None:
    """Aliases of one host stay undetectable: the page says so, in the words of the code."""
    text = PAGES[lang].read_text(encoding="utf-8").lower()
    assert "another dns name" in text or "anderer dns-name" in text or "dns-name" in text
    assert "trailing dot" in text or "punkt am ende" in text
    assert "scheme" in text or "schema" in text


def test_the_adr_promises_what_the_code_does() -> None:
    text = ADR.read_text(encoding="utf-8")
    for promised in ("host", "default port", "percent", "dot segment", "IDNA", "IPv6"):
        assert promised in text, promised
    assert "aliases" in text.lower()
