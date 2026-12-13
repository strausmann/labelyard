# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Central print rule set: ``integration_print_defaults`` and ``print_rules`` (P3, migration M-b)

Revision ID: 20261213i2
Revises: 20261213i1
Create Date: 2026-12-13 00:02:00.000000

``integration_print_defaults.decision`` is nullable (null: the preset default applies, the row
only carries the list's ``version``). ``print_rules`` has a unique ``(integration, position)``;
the service writes a reorder in two phases so the constraint holds at every statement.

The Grocy data step (spec 14.2) is added to this revision by the migration task that follows.

Way back: drops both tables. No data to restore; a 1.8.x image does not know them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261213i2"
down_revision: str | Sequence[str] | None = "20261213i1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "integration_print_defaults",
        sa.Column("integration", sa.String(length=32), nullable=False),
        sa.Column("decision", sa.JSON(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("integration"),
    )
    op.create_table(
        "print_rules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("integration", sa.String(length=32), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("conditions", sa.JSON(), nullable=False),
        sa.Column("outcome", sa.JSON(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("position >= 0", name="ck_print_rules_position"),
        sa.CheckConstraint("source IN ('user','migration','preset')", name="ck_print_rules_source"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("integration", "position", name="uq_print_rules_integration_position"),
    )


def downgrade() -> None:
    """Downgrade schema: no data to restore; a 1.8.x image does not know the tables."""
    op.drop_table("print_rules")
    op.drop_table("integration_print_defaults")
