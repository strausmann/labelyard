# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Paperless ASN labels: connections, series, reservations and ``sheets.asn`` (1.9.0 P4, #151)

Revision ID: 20261222p1
Revises: 20261223s1
Create Date: 2026-12-24 00:01:00.000000

Adds ``paperless_connections`` (additional Paperless instances; the connection ``default`` has no
row), ``asn_series`` (a range never ends above 4294967295, the largest ASN of Paperless),
``asn_prefix_confirmations`` (one row per connection: the prefix and the ``address_key`` of the
address it was confirmed for) and ``asn_reservations`` (primary key ``(connection_id, number)``; a
composite foreign key ``(series_id, connection_id)`` onto the series, so a reservation always
carries the connection of its series), and the column ``sheets.asn`` (not null, default false:
every sheet of an earlier release is not an ASN sheet).

The file is dated after its parent (``20261223s1``), so a listing by name shows the parent first;
the revision id is unchanged, and Alembic chains by ``down_revision`` anyway.

``sheets`` is **not** rebuilt. SQLite adds and drops a plain column with a constant default in
place, so the foreign keys that point at ``sheets``, its indexes and its check constraints are
never touched and no row is copied (a table rebuild with foreign keys on drops the parent first).

Way back: drops the column and the four tables. The reservations go with them, so a hub that
returns to this revision forgets which numbers it printed; a 1.8.x image ignores the tables and
the column.

The migration is **frozen**: it imports nothing from ``app``.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261222p1"
down_revision: str | Sequence[str] | None = "20261223s1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MAX_ASN = 4294967295


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "paperless_connections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("token", sa.String(), nullable=False),
        sa.Column("timeout", sa.Float(), nullable=False),
        sa.Column("prefix", sa.String(), nullable=False),
        sa.Column("stale_days", sa.Integer(), nullable=False),
        sa.CheckConstraint("token LIKE 'v1.%'", name="ck_paperless_connections_sealed"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )

    op.create_table(
        "asn_series",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("marker", sa.String(), server_default="", nullable=False),
        sa.Column("range_from", sa.Integer(), nullable=False),
        sa.Column("range_to", sa.Integer(), nullable=False),
        sa.Column("padding", sa.Integer(), nullable=False),
        sa.CheckConstraint("range_from <= range_to", name="ck_asn_series_range_order"),
        sa.CheckConstraint("range_from >= 1", name="ck_asn_series_range_start"),
        sa.CheckConstraint(f"range_to <= {_MAX_ASN}", name="ck_asn_series_range_end"),
        sa.CheckConstraint("padding BETWEEN 3 AND 10", name="ck_asn_series_padding"),
        sa.CheckConstraint(
            "length(marker) <= 8 AND marker NOT GLOB '*[^A-Z]*'", name="ck_asn_series_marker"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "connection_id", name="uq_asn_series_id_connection"),
    )
    op.create_index("ix_asn_series_connection", "asn_series", ["connection_id"])

    op.create_table(
        "asn_prefix_confirmations",
        sa.Column("connection_id", sa.String(), nullable=False),
        sa.Column("prefix", sa.String(), nullable=False),
        sa.Column("address_key", sa.String(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("connection_id"),
    )

    op.create_table(
        "asn_reservations",
        sa.Column("connection_id", sa.String(), nullable=False),
        sa.Column("number", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("series_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(), server_default="pending", nullable=False),
        sa.Column("sheet_id", sa.Uuid(), nullable=True),
        sa.Column("sheet_code", sa.String(), nullable=True),
        sa.Column("cell_no", sa.Integer(), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state_changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_confirmed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.CheckConstraint(
            "state IN ('pending','printed','seen','lost','released')",
            name="ck_asn_reservations_state",
        ),
        sa.CheckConstraint(f"number BETWEEN 1 AND {_MAX_ASN}", name="ck_asn_reservations_number"),
        sa.ForeignKeyConstraint(
            ["series_id", "connection_id"],
            ["asn_series.id", "asn_series.connection_id"],
            name="fk_asn_reservations_series",
        ),
        sa.PrimaryKeyConstraint("connection_id", "number"),
    )
    op.create_index("ix_asn_reservations_series", "asn_reservations", ["series_id"])
    op.create_index("ix_asn_reservations_sheet_cell", "asn_reservations", ["sheet_id", "cell_no"])
    op.create_index("ix_asn_reservations_job", "asn_reservations", ["job_id"])

    # In place, not through ``batch_alter_table``: no rebuild of ``sheets`` (see the docstring).
    op.add_column(
        "sheets", sa.Column("asn", sa.Boolean(), server_default=sa.false(), nullable=False)
    )


def downgrade() -> None:
    """Downgrade schema: the column and the four tables go, the reservations with them."""
    op.drop_column("sheets", "asn")

    op.drop_index("ix_asn_reservations_job", table_name="asn_reservations")
    op.drop_index("ix_asn_reservations_sheet_cell", table_name="asn_reservations")
    op.drop_index("ix_asn_reservations_series", table_name="asn_reservations")
    op.drop_table("asn_reservations")
    op.drop_table("asn_prefix_confirmations")
    op.drop_index("ix_asn_series_connection", table_name="asn_series")
    op.drop_table("asn_series")
    op.drop_table("paperless_connections")
