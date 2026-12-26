# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Paperless connection page states what the code limits and promises (review findings 3, 11).

The limits (connections, series) and the promise of the address check live in code, in the spec
and in the pages for the operator. The pages must not drift from the code: a limit the page does
not name is a refusal the person cannot foresee, and a promise the code does not keep is worse.

Every form the page says is folded is a row of one table below, and each row is checked both ways:
the key really folds it, and the page (both languages) names it in the words of the row. A form
the key stops folding, or a form the page names that the key never folded, fails here.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.asn.connections import MAX_CONNECTIONS, address_key
from app.asn.series import MAX_SERIES_PER_CONNECTION

pytestmark = pytest.mark.repo_guard

REPO = Path(__file__).resolve().parents[4]
PAGES = {
    "en": REPO / "website/src/content/docs/integrations/paperless.mdx",
    "de": REPO / "website/src/content/docs/de/integrations/paperless.mdx",
}
ADR = REPO / "docs/decisions/0083-paperless-connections-and-asn-series.md"
SPEC = REPO / "docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md"

# (form, one spelling, the other spelling, words of the page in English, words in German)
FOLDED = [
    (
        "scheme",
        "http://p.example.invalid",
        "https://p.example.invalid",
        "the scheme (`http` or `https`)",
        "das Schema (`http` oder `https`)",
    ),
    (
        "host case",
        "https://P.Example.INVALID",
        "https://p.example.invalid",
        "the case of the host name",
        "Groß- und Kleinschreibung des Hostnamens",
    ),
    (
        "trailing dot",
        "https://p.example.invalid.",
        "https://p.example.invalid",
        "a trailing dot after the host name",
        "einen Punkt am Ende des Hostnamens",
    ),
    (
        "IPv6 spelling",
        "https://[::1]",
        "https://[0:0:0:0:0:0:0:1]",
        "the spelling of an IPv6 address",
        "die Schreibweise einer IPv6-Adresse",
    ),
    (
        "IDNA",
        "https://bücher.example.invalid",
        "https://xn--bcher-kva.example.invalid",
        "against its `xn--` form",
        "gegen seine `xn--`-Form",
    ),
    (
        "IPv4 spelling",
        "http://127.1",
        "http://127.0.0.1",
        "`127.1`, `2130706433` and `0x7f.0.0.1` are `127.0.0.1`",
        "`127.1`, `2130706433` und `0x7f.0.0.1` sind `127.0.0.1`",
    ),
    (
        "IPv4-mapped IPv6",
        "https://[::ffff:127.0.0.1]",
        "https://127.0.0.1",
        "an IPv4-mapped IPv6 address",
        "eine IPv4-abgebildete IPv6-Adresse",
    ),
    (
        "default port of the scheme",
        "http://p.example.invalid:80",
        "http://p.example.invalid",
        "the default port of the scheme",
        "den Standardport des Schemas",
    ),
    (
        "percent-encoded letters",
        "https://p.example.invalid/%64oc",
        "https://p.example.invalid/doc",
        "percent-encoded letters and digits in the path",
        "prozentkodierte Buchstaben und Ziffern im Pfad",
    ),
    (
        "dot segments",
        "https://p.example.invalid/x/../doc",
        "https://p.example.invalid/doc",
        "`/./` and `/../`",
        "`/./` und `/../`",
    ),
    (
        "trailing slash",
        "https://p.example.invalid/doc/",
        "https://p.example.invalid/doc",
        "a trailing slash",
        "einen Schrägstrich am Ende",
    ),
    (
        "trailing /api",
        "https://p.example.invalid/doc/api",
        "https://p.example.invalid/doc",
        "a trailing `/api`",
        "ein angehängtes `/api`",
    ),
]

# (form, one spelling, the other spelling, words of the page in English, words in German)
NOT_FOLDED = [
    (
        "a port that is the default of the other scheme",
        "https://p.example.invalid:80",
        "https://p.example.invalid",
        "`https://host:80` is another place than `https://host`",
        "`https://host:80` ist eine andere Stelle als `https://host`",
    ),
    (
        "another DNS name or an IP address of the same host",
        "https://paperless.example.invalid",
        "https://192.0.2.7",
        "another DNS name or an IP address leads to the same Paperless",
        "ein anderer DNS-Name oder eine IP-Adresse zum selben Paperless führt",
    ),
]


def _page(lang: str) -> str:
    return PAGES[lang].read_text(encoding="utf-8")


def _words(row: tuple[str, str, str, str, str], lang: str) -> str:
    return row[3] if lang == "en" else row[4]


@pytest.mark.parametrize("lang", sorted(PAGES))
def test_the_page_names_both_limits(lang: str) -> None:
    text = _page(lang)
    assert f"{MAX_CONNECTIONS} connections" in text or f"{MAX_CONNECTIONS} Verbindungen" in text
    assert f"{MAX_SERIES_PER_CONNECTION} series" in text or (
        f"{MAX_SERIES_PER_CONNECTION} Serien" in text
    )


@pytest.mark.parametrize("row", FOLDED, ids=[r[0] for r in FOLDED])
def test_a_form_the_page_says_is_ignored_is_one_address_for_the_key(
    row: tuple[str, str, str, str, str],
) -> None:
    _form, one, other, _en, _de = row
    assert address_key(one) is not None
    assert address_key(one) == address_key(other)


@pytest.mark.parametrize("row", NOT_FOLDED, ids=[r[0] for r in NOT_FOLDED])
def test_a_form_the_page_says_is_not_folded_is_another_address_for_the_key(
    row: tuple[str, str, str, str, str],
) -> None:
    _form, one, other, _en, _de = row
    assert address_key(one) != address_key(other)


@pytest.mark.parametrize("lang", sorted(PAGES))
@pytest.mark.parametrize("row", FOLDED + NOT_FOLDED, ids=[r[0] for r in FOLDED + NOT_FOLDED])
def test_the_page_names_each_form_in_the_words_of_the_table(
    lang: str, row: tuple[str, str, str, str, str]
) -> None:
    assert _words(row, lang) in _page(lang)


@pytest.mark.parametrize("lang", sorted(PAGES))
def test_the_page_names_no_other_ignored_form_than_the_table_lists(lang: str) -> None:
    """The list of ignored forms has five bullets, and every row of the table is in them."""
    text = _page(lang)
    marker = (
        "ignoriert, wie sie geschrieben sind:"
        if lang == "de"
        else "it ignores how they are written:"
    )
    start = text.index("- ", text.index(marker))
    end = text.index("\n\n", start)
    bullets = [line for line in text[start:end].splitlines() if line.startswith("- ")]
    assert len(bullets) == 5  # scheme and case, dot/IPv6/IDNA, IPv4 forms, default port, path forms
    listed = " ".join(bullets)
    for row in FOLDED:
        assert _words(row, lang) in listed, row[0]


DOCS = REPO / "website/src/content/docs"

#: Pages that must say that a downgrade or a restored backup forgets printed numbers.
FORGETTING = [
    ("admin/upgrades/to-1-9-0.md", "every record of a printed or lost ASN number"),
    (
        "de/admin/upgrades/to-1-9-0.md",
        "jeden Vermerk über eine gedruckte oder verlorene ASN-Nummer",
    ),
    ("admin/backups.md", "can be printed again"),
    ("de/admin/backups.md", "kann noch einmal gedruckt werden"),
]


@pytest.mark.parametrize(("page", "words"), FORGETTING, ids=[p for p, _ in FORGETTING])
def test_the_page_says_that_printed_numbers_are_forgotten(page: str, words: str) -> None:
    assert words in (DOCS / page).read_text(encoding="utf-8")


def test_the_spec_promises_what_the_code_does() -> None:
    text = SPEC.read_text(encoding="utf-8")
    section = text[text.index("### 10.7 ") : text.index("### 10.8 ")]
    for promised in (
        "IDNA",
        "IPv6",
        "inet_aton",
        "IPv4-mapped",
        "own scheme",
        "`/%61pi`",
        "dot segments",
        "percent-escapes",
        "60 s",
        "cancelled",
        "Aliases of one host",
        "`address_shared`",
    ):
        assert promised in section, promised


def test_the_adr_keeps_to_one_decision_and_points_to_the_spec() -> None:
    """ADR rule 6 of ``adr-regeln.md``: one decision, about a screen long, details in the spec."""
    text = ADR.read_text(encoding="utf-8")
    decision = text[text.index("## Decision") : text.index("## Context")]
    numbered = [line for line in decision.splitlines() if line[:2] in ("1.", "2.", "3.", "4.")]
    assert len(numbered) == 3
    assert "section 10.7" in text
    assert "aliases" in text.lower()
    assert len(text.splitlines()) <= 70
