# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept inbox lines: one reference per item, the folded short code (1.9.0 P4)

Revision ID: 20261223s1
Revises: 20261216k1
Create Date: 2026-12-23 00:01:00.000000

Before this release a Kept line was stored under whatever the caller typed: ``place:<uuid>`` from
a search row, ``/t/<uuid>`` or ``/l/<code>`` from a link, a lower-case or hyphenated code from a
scan. The same item then became two lines. New adds store the folded short code
(``StoredRefPlugin``); this revision gives the lines parked earlier the same reference, so a new
add of the item merges into them.

The reference becomes ``snapshot["kept"]["code"]`` of the line itself, upper case, when that is a
valid short code (Crockford base32 of six characters). A line without a code (a thing whose short
ID is still pending, an incomplete snapshot, a snapshot of an older release) stays as it is. No
network, no lookup. Running it again changes nothing. Lines that are duplicates already stay
duplicates: merging them would add up copies somebody did not ask for.

The migration is **frozen**: it imports nothing from ``app``.

Way back: nothing to do. The new reference is a form the earlier release accepts as well (it
looks the line's item up by its code).
"""

import json
import re
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261223s1"
down_revision: str | Sequence[str] | None = "20261216k1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SHORT_CODE = re.compile(r"[0-9A-HJKMNP-TV-Z]{6}")


def _code_of(snapshot: Any) -> str | None:
    """The short code a stored snapshot carries, upper case, or ``None``."""
    if isinstance(snapshot, str):
        try:
            snapshot = json.loads(snapshot)
        except ValueError:
            return None
    kept = snapshot.get("kept") if isinstance(snapshot, dict) else None
    code = kept.get("code") if isinstance(kept, dict) else None
    if not isinstance(code, str):
        return None
    folded = code.upper()
    return folded if _SHORT_CODE.fullmatch(folded) else None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, item_ref, snapshot FROM inbox_items"
            " WHERE kind = 'label' AND source_app = 'kept'"
        )
    ).fetchall()
    for row_id, item_ref, snapshot in rows:
        code = _code_of(snapshot)
        if code is not None and code != item_ref:
            bind.execute(
                sa.text("UPDATE inbox_items SET item_ref = :ref WHERE id = :id"),
                {"ref": code, "id": row_id},
            )


def downgrade() -> None:
    """Downgrade schema: nothing to undo, the code is a reference the earlier release reads too."""
