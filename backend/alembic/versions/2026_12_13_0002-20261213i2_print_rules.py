# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Central print rule set: ``integration_print_defaults`` and ``print_rules`` (P3, migration M-b)

Revision ID: 20261213i2
Revises: 20261213i1
Create Date: 2026-12-13 00:02:00.000000

``integration_print_defaults.decision`` is nullable (null: the preset default applies, the row
only carries the list's ``version``). ``print_rules`` has a unique ``(integration, position)``;
the service writes a reorder in two phases so the constraint holds at every statement.

The Grocy data step (spec 14.2, D1) copies the stored ``integrations.grocy.label.*`` settings into
the integration default plus one rule per label type that behaves differently, so an upgraded
installation prints what it printed before. It is idempotent (it writes nothing once the
integration has a default row or any rule) and imports nothing from ``app``: the logic below is a
frozen copy of ``app.inbox.legacy_grocy.plan`` and a test pins the two to the same rows. The old
settings are not touched.

Way back: drops both tables. No data to restore; a 1.8.x image does not know them, and it keeps
reading the old settings, which stay. The data step's downgrade is a documented no-op.
"""

import json
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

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
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("1"), nullable=False),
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
    migrate_grocy_label_settings(op.get_bind())


# --- Grocy data step (frozen copy of app.inbox.legacy_grocy.plan; no import from app.*) -------

_PREFIX = "integrations.grocy.label."
_TYPES = ("product", "stock_entry", "chore", "battery", "recipe")
_CONTENT_TYPES = ("qr_only", "qr_one_line", "qr_two_lines", "qr_three_lines")
_DEFAULT_CONTENT_TYPE = "qr_two_lines"


def _slug(read: Callable[[str], Any], key: str) -> str | None:
    value = read(key)
    return value.strip() or None if isinstance(value, str) else None


def _content_type(read: Callable[[str], Any], label_type: str) -> str:
    value = read(f"{_PREFIX}{label_type}.content_type")
    if isinstance(value, str) and value.strip() in _CONTENT_TYPES:
        return value.strip()
    return "qr_three_lines" if label_type == "stock_entry" else _DEFAULT_CONTENT_TYPE


def _decision(printer: str | None, sheet_type: str | None, content_type: str) -> dict[str, Any]:
    return {
        "target": "print_now",
        "printer": printer,
        "sheet_type": sheet_type,
        "layout": {"kind": "content_type", "content_type": content_type},
        "cut": "printer_default",
        "copies": 1,
    }


def _plan(
    read: Callable[[str], Any],
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]] | None:
    keys = [f"{_PREFIX}printer", f"{_PREFIX}sheet_type"]
    for label_type in _TYPES:
        keys += [
            f"{_PREFIX}{label_type}.{field}" for field in ("content_type", "printer", "sheet_type")
        ]
    if read(f"{_PREFIX}enabled") is not True and not any(read(k) is not None for k in keys):
        return None
    printer = _slug(read, f"{_PREFIX}printer")
    sheet_type = _slug(read, f"{_PREFIX}sheet_type")
    rules: list[tuple[str, dict[str, Any]]] = []
    for label_type in _TYPES:
        own = _slug(read, f"{_PREFIX}{label_type}.printer")
        own_sheet = _slug(read, f"{_PREFIX}{label_type}.sheet_type") if own else None
        target = (own, own_sheet) if own else (printer, sheet_type)
        content_type = _content_type(read, label_type)
        if target == (printer, sheet_type) and content_type == _DEFAULT_CONTENT_TYPE:
            continue
        rules.append((label_type, _decision(own, own_sheet, content_type)))
    return _decision(printer, sheet_type, _DEFAULT_CONTENT_TYPE), rules


def migrate_grocy_label_settings(bind: sa.engine.Connection) -> None:
    """Write the Grocy default and rules from the stored label settings; a no-op when done."""
    defaults = sa.table("integration_print_defaults", sa.column("integration"))
    rule_table = sa.table("print_rules", sa.column("integration"))
    taken = (
        bind.execute(
            sa.select(sa.func.count())
            .select_from(defaults)
            .where(defaults.c.integration == "grocy")
        ).scalar_one()
        + bind.execute(
            sa.select(sa.func.count())
            .select_from(rule_table)
            .where(rule_table.c.integration == "grocy")
        ).scalar_one()
    )
    if taken:
        return
    rows = bind.execute(
        sa.text("SELECT key, value_json FROM app_settings WHERE key LIKE :prefix"),
        {"prefix": f"{_PREFIX}%"},
    ).all()
    stored: dict[str, Any] = {}
    for key, value_json in rows:
        try:
            value = json.loads(value_json) if value_json is not None else None
        except ValueError:
            continue
        if value is not None:
            stored[str(key)] = value
    legacy = _plan(stored.get)
    if legacy is None:
        return
    default, rules = legacy
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
    bind.execute(
        sa.text(
            "INSERT INTO integration_print_defaults (integration, decision, version, updated_at)"
            " VALUES ('grocy', :decision, 1, :now)"
        ).bindparams(sa.bindparam("decision", type_=sa.JSON())),
        {"decision": default, "now": now},
    )
    for position, (label_type, decision) in enumerate(rules):
        bind.execute(
            sa.text(
                "INSERT INTO print_rules (id, integration, position, name, enabled, conditions,"
                " outcome, source, version, created_at, updated_at) VALUES (:id, 'grocy',"
                " :position, NULL, 1, :conditions, :outcome, 'migration', 1, :now, :now)"
            ).bindparams(
                sa.bindparam("conditions", type_=sa.JSON()),
                sa.bindparam("outcome", type_=sa.JSON()),
            ),
            {
                "id": uuid.uuid4().hex,
                "position": position,
                "conditions": [{"property": "label_type", "op": "is", "value": label_type}],
                "outcome": {"kind": "print", "decisions": [decision]},
                "now": now,
            },
        )


def downgrade() -> None:
    """Downgrade schema: no data to restore; a 1.8.x image does not know the tables.

    The Grocy data step needs no undo: it never touched the old settings, which 1.8.x still reads.
    """
    op.drop_table("print_rules")
    op.drop_table("integration_print_defaults")
