# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept's "Try again" is a new print, never a resume (Kept's web app keeps an ``Idempotency-Key``
only when it got no answer at all, so after any answer a retry is a new delivery id).

A text that promises Try again "prints only what is missing" sends a person to print everything
twice. This guard reads every place that tells operators what Try again does.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.repo_guard

ROOT = Path(__file__).resolve().parents[3]
FILES = [
    "website/src/content/docs/integrations/kept.md",
    "website/src/content/docs/de/integrations/kept.md",
    "website/src/content/docs/integrations/webhooks.md",
    "website/src/content/docs/de/integrations/webhooks.md",
    "frontend/src/features/settings/webhooklog/words.ts",
    "backend/app/api/routes/kept_label.py",
    "backend/app/integrations/kept/README.md",
    "docs/superpowers/specs/2026-12-15-p5a-kept-webhook-design.md",
]
RESUME = r"(only (what is|the) missing|only the missing|nur,? was fehlt|prints only)"
PROMISE = re.compile(
    rf"Try again[^.\n]{{0,120}}{RESUME}|{RESUME}[^.\n]{{0,120}}Try again", re.IGNORECASE
)


def test_no_text_promises_that_try_again_prints_only_what_is_missing() -> None:
    found = []
    for name in FILES:
        text = (ROOT / name).read_text(encoding="utf-8")
        found += [f"{name}: {m.group(0)}" for m in PROMISE.finditer(text)]
    assert not found, "Try again is a new print:\n" + "\n".join(found)


def test_the_guard_sees_the_old_promise() -> None:
    assert PROMISE.search("Then use Try again in Kept: it prints only what is missing.")
    assert PROMISE.search("Kept's Try again prints only the missing units")
    assert not PROMISE.search("Try again sends the label again as a new print.")
