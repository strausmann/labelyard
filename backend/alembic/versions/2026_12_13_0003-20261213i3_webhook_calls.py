# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Webhook call log: ``webhook_calls`` (P3, migration M-c)

Revision ID: 20261213i3
Revises: 20261213i2
Create Date: 2026-12-13 00:03:00.000000

One row per call to a hub webhook (spec 9.3, M17). ``settlements`` (B47) and ``replay_of`` (F21,
used by the replay of Task 28) are nullable columns of this migration so no later one is needed.
Neither id list nor ``replay_of`` has a foreign key: retention deletes records, and a line or job
may be gone when a record is read.

Way back: drops the table. No data to restore; a 1.8.x image does not know it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261213i3"
down_revision: str | Sequence[str] | None = "20261213i2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "webhook_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("route", sa.String(length=32), nullable=False),
        sa.Column("integration", sa.String(length=32), nullable=True),
        sa.Column("rule_id", sa.Uuid(), nullable=True),
        sa.Column("source_ip", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=200), nullable=True),
        sa.Column("authenticated", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("key_id", sa.Uuid(), nullable=True),
        sa.Column("key_name", sa.String(length=200), nullable=True),
        sa.Column("content_type", sa.String(length=128), nullable=True),
        sa.Column("body_bytes", sa.Integer(), nullable=True),
        sa.Column("body_size_class", sa.String(length=16), nullable=True),
        sa.Column("query", sa.String(length=512), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("payload_truncated", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("dropped_fields", sa.Integer(), server_default="0", nullable=False),
        sa.Column("redacted_paths", sa.JSON(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=True),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("inbox_item_ids", sa.JSON(), nullable=False),
        sa.Column("job_ids", sa.JSON(), nullable=False),
        sa.Column("response_body", sa.Text(), nullable=True),
        sa.Column("settlements", sa.JSON(), nullable=True),
        sa.Column("replay_of", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_webhook_calls_received_at", "webhook_calls", ["received_at"])
    op.create_index(
        "ix_webhook_calls_authenticated_received_at",
        "webhook_calls",
        ["authenticated", "received_at"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_webhook_calls_authenticated_received_at", table_name="webhook_calls")
    op.drop_index("ix_webhook_calls_received_at", table_name="webhook_calls")
    op.drop_table("webhook_calls")
