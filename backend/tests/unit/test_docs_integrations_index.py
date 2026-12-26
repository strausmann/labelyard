# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The integrations overview names every registered integration, in both languages."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.integrations.capabilities import CAPABILITIES

pytestmark = pytest.mark.repo_guard

DOCS = Path(__file__).resolve().parents[3] / "website/src/content/docs"
INDEXES = {"en": DOCS / "integrations/index.md", "de": DOCS / "de/integrations/index.md"}
#: Integrations whose page is named differently from the integration itself.
PAGE_SLUGS = {"snipeit": "snipe-it"}


@pytest.mark.parametrize("lang", sorted(INDEXES))
@pytest.mark.parametrize("name", sorted(CAPABILITIES))
def test_integration_index_lists_every_registered_integration(lang: str, name: str) -> None:
    prefix = "/de" if lang == "de" else ""
    link = f"]({prefix}/integrations/{PAGE_SLUGS.get(name, name)}/)"
    assert link in INDEXES[lang].read_text(encoding="utf-8")
