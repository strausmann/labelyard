# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The layout rule of a line imported from the browser's old local cart (P3 spec 8.4).

This is the backend copy of the frontend's ``spoolLineContentType`` rule
(``frontend/src/features/lookup/apps.ts``): a Spoolman line whose stored content type is not a
spool label is a Classic spool line (stored before #503). Beyond that rule, a value that is no
content type at all is dropped to the app's default: Classic for Spoolman, ``qr_two_lines`` for
every other app (the frontend's ``DEFAULT_CONTENT_TYPE``). A test pins the constants below against
the frontend source, so a change on one side without the other fails there.
"""

from __future__ import annotations

from typing import Final

from app.inbox.layouts import validate_layout
from app.schemas.content_type import ContentType

SPOOLMAN_APP: Final = "spoolman"
DEFAULT_CONTENT_TYPE: Final = ContentType.QR_TWO_LINES
SPOOL_CLASSIC: Final = ContentType.SPOOL_CLASSIC
SPOOL_LABELS: Final[frozenset[ContentType]] = frozenset(
    {
        ContentType.SPOOL_CLASSIC,
        ContentType.SPOOL_TOWER,
        ContentType.SPOOL_SWATCH,
        ContentType.SPOOL_LINE,
        ContentType.SPOOL_TWO_LINES,
        ContentType.SPOOL_BASIC,
    }
)


def legacy_content_type(app: str, content_type: str) -> ContentType:
    """The content type an imported line gets."""
    try:
        known = ContentType(content_type)
    except ValueError:
        return SPOOL_CLASSIC if app == SPOOLMAN_APP else DEFAULT_CONTENT_TYPE
    if app == SPOOLMAN_APP and known not in SPOOL_LABELS:
        return SPOOL_CLASSIC
    return known


def legacy_layout(app: str, content_type: str) -> dict[str, str]:
    """The tagged layout of an imported line (always valid)."""
    return validate_layout(
        {"kind": "content_type", "content_type": legacy_content_type(app, content_type).value}
    )
