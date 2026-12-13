# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The 1.8.x Grocy label target logic, frozen as the oracle of the golden-table test (P3 F20).

A verbatim copy of ``resolve_grocy_target`` and ``resolve_grocy_sheet_type`` from
``app/api/routes/grocy_label.py`` (1.8.x behaviour), plus the content type read. It lives in the
tests so production code never imports it; the golden test compares what the migrated default
and rules resolve to against this.
"""

from __future__ import annotations

from typing import Any

from app.settings_store.registry import (
    GROCY_LABEL_DEFAULT_PRINTER_KEY,
    GROCY_LABEL_DEFAULT_SHEET_TYPE_KEY,
    grocy_label_content_type_key,
    grocy_label_printer_key,
    grocy_label_sheet_type_key,
)


def resolve_grocy_target(settings: Any, label_type: str) -> str | None:
    for key in (grocy_label_printer_key(label_type), GROCY_LABEL_DEFAULT_PRINTER_KEY):
        slug = str(settings.get(key) or "").strip()
        if slug:
            return slug
    return None


def resolve_grocy_sheet_type(settings: Any, label_type: str) -> str | None:
    own = str(settings.get(grocy_label_printer_key(label_type)) or "").strip()
    key = grocy_label_sheet_type_key(label_type) if own else GROCY_LABEL_DEFAULT_SHEET_TYPE_KEY
    return str(settings.get(key) or "").strip() or None


def legacy_content_type(settings: Any, label_type: str) -> str:
    return str(settings.get(grocy_label_content_type_key(label_type)))
