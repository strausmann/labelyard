# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The API key a print inbox line was parked with (1.9.0)

Revision ID: 20261226a1
Revises: 20261222p1
Create Date: 2026-12-26 00:01:00.000000

Adds ``inbox_items.created_by_key_id`` (nullable, no foreign key): one key holds only a share of
the inbox, counted over the lines it parked. Lines that exist stay NULL and count for nobody.
The column is added and dropped in place; no row is copied.

Way back: drops the column. A 1.8.x image ignores it.

The migration is **frozen**: it imports nothing from ``app``.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261226a1"
down_revision: str | Sequence[str] | None = "20261222p1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("inbox_items", sa.Column("created_by_key_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("inbox_items", "created_by_key_id")
