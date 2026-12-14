# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Refresh and accept: ``inbox_refreshes`` and ``inbox_refresh_items`` (P3, migration M-d)

Revision ID: 20261213i4
Revises: 20261213i3
Create Date: 2026-12-13 00:04:00.000000

One row per "Refresh data" run (spec 6.6, 8.5) and, per looked-up line, its version at refresh
time, its status and the candidate snapshot of a changed line. Rows live 15 minutes and are deleted
at expiry. ``item_id`` has no foreign key: a line may leave the inbox while a refresh lives.

Way back: drops both tables. No data to restore; a refresh is a transient answer and a 1.8.x
image does not know it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261213i4"
down_revision: str | Sequence[str] | None = "20261213i3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "inbox_refreshes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_inbox_refreshes_expires_at", "inbox_refreshes", ["expires_at"])
    op.create_table(
        "inbox_refresh_items",
        sa.Column("refresh_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("item_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("candidate", sa.JSON(), nullable=True),
        sa.CheckConstraint(
            "status IN ('changed','unchanged','unavailable','deleted','no_source')",
            name="ck_inbox_refresh_items_status",
        ),
        sa.ForeignKeyConstraint(["refresh_id"], ["inbox_refreshes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("refresh_id", "item_id"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("inbox_refresh_items")
    op.drop_index("ix_inbox_refreshes_expires_at", table_name="inbox_refreshes")
    op.drop_table("inbox_refreshes")
