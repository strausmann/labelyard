# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Server-side print inbox: the inbox tables and ``jobs.data_source`` (P3, migration M-a)

Revision ID: 20261213i1
Revises: 20261203s1
Create Date: 2026-12-13 00:01:00.000000

Adds ``inbox_items``, ``inbox_images``, ``inbox_idempotency`` and ``inbox_state`` (seeded with one
row, ``revision = 0``) and the nullable ``jobs.data_source`` (``fresh|stored|snapshot|
snapshot_fallback``, check constraint). Existing jobs keep ``data_source`` null.

``jobs`` is rebuilt through ``op.batch_alter_table`` (SQLite cannot add or drop a column that a
check constraint names). SQLAlchemy cannot reflect expression indexes, so the rebuild would lose
``ix_jobs_page_sheet`` and ``ix_jobs_printer_kind_created``; both are created again afterwards
(same text as migrations 20261108a1 and 20261115a1).

Way back: drops the four tables and the column. No data to restore; a 1.8.x image ignores the
tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261213i1"
down_revision: str | Sequence[str] | None = "20261203s1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SHEET_EXPR = "CASE WHEN json_valid(payload) THEN json_extract(payload, '$.detail.sheet_id') END"
_KIND_EXPR = "CASE WHEN json_valid(payload) THEN json_extract(payload, '$.kind') END"
_DATA_SOURCE_CHECK = (
    "data_source IS NULL OR data_source IN ('fresh','stored','snapshot','snapshot_fallback')"
)


def _recreate_expression_indexes() -> None:
    op.execute(f"CREATE INDEX IF NOT EXISTS ix_jobs_page_sheet ON jobs ({_SHEET_EXPR})")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_jobs_printer_kind_created "
        f"ON jobs (printer_id, ({_KIND_EXPR}), created_at)"
    )


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "inbox_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("source_app", sa.String(length=32), nullable=False),
        sa.Column("item_ref", sa.String(length=120), nullable=True),
        sa.Column("refreshable", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("layout", sa.JSON(), nullable=True),
        sa.Column("snapshot", sa.JSON(), nullable=True),
        sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot_complete", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("snapshot_hash", sa.String(), nullable=False),
        sa.Column("image_id", sa.Uuid(), nullable=True),
        sa.Column("medium_key", sa.String(length=64), nullable=True),
        sa.Column("copies", sa.Integer(), nullable=False),
        sa.Column("cut", sa.String(), server_default="printer_default", nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(length=8), nullable=False),
        sa.Column("origin_detail", sa.String(length=64), nullable=True),
        sa.Column("origin_rule_id", sa.Uuid(), nullable=True),
        sa.Column("intended_printer_id", sa.Uuid(), nullable=True),
        sa.Column("claim_id", sa.Uuid(), nullable=True),
        sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expiry_warned_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('label','image')", name="ck_inbox_items_kind"),
        sa.CheckConstraint("origin IN ('ui','webhook','api')", name="ck_inbox_items_origin"),
        sa.CheckConstraint("copies BETWEEN 1 AND 10", name="ck_inbox_items_copies"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_inbox_items_created_at", "inbox_items", ["created_at"])
    op.create_index("ix_inbox_items_expires_at", "inbox_items", ["expires_at"])
    op.create_index("ix_inbox_items_source_ref", "inbox_items", ["source_app", "item_ref"])

    op.create_table(
        "inbox_images",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("mime", sa.String(length=16), nullable=False),
        sa.Column("width_px", sa.Integer(), nullable=False),
        sa.Column("height_px", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.CheckConstraint("mime IN ('image/png','image/jpeg')", name="ck_inbox_images_mime"),
        sa.ForeignKeyConstraint(["item_id"], ["inbox_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_inbox_images_item_id", "inbox_images", ["item_id"], unique=True)

    op.create_table(
        "inbox_idempotency",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scope_key", sa.String(), nullable=False),
        sa.Column("request_hash", sa.String(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=True),
        sa.Column("outcome", sa.String(length=8), nullable=False),
        sa.Column("job_ids", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("final_state", sa.String(), nullable=True),
        sa.CheckConstraint(
            "outcome IN ('parked','merged','printed')", name="ck_inbox_idempotency_outcome"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope_key"),
    )

    inbox_state = op.create_table(
        "inbox_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_inbox_state_single_row"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.bulk_insert(inbox_state, [{"id": 1, "revision": 0}])

    with op.batch_alter_table("jobs") as batch:
        batch.add_column(sa.Column("data_source", sa.String(), nullable=True))
        batch.create_check_constraint("ck_jobs_data_source", _DATA_SOURCE_CHECK)
    _recreate_expression_indexes()


def downgrade() -> None:
    """Downgrade schema: no data to restore; a 1.8.x image ignores the tables."""
    with op.batch_alter_table("jobs") as batch:
        batch.drop_constraint("ck_jobs_data_source", type_="check")
        batch.drop_column("data_source")
    _recreate_expression_indexes()

    op.drop_table("inbox_state")
    op.drop_table("inbox_idempotency")
    op.drop_index("ix_inbox_images_item_id", table_name="inbox_images")
    op.drop_table("inbox_images")
    op.drop_index("ix_inbox_items_source_ref", table_name="inbox_items")
    op.drop_index("ix_inbox_items_expires_at", table_name="inbox_items")
    op.drop_index("ix_inbox_items_created_at", table_name="inbox_items")
    op.drop_table("inbox_items")
