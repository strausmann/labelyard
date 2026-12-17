# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept label style: the per-kind keys become style + direction + Classic values (P5b, D80)

Revision ID: 20261216k1
Revises: 20261213i4
Create Date: 2026-12-16 00:01:00.000000

1.9.0-rc.2 stored, for each kind of Kept item, ``integrations.kept.label.<kind>.content_type``,
``.layout_preset`` and ``.orientation``. P5b makes the label a *style* and a *direction*; the rc.2
label lives on as the style ``classic``, whose two values are the renamed keys
``.classic_content_type`` and ``.classic_layout_preset`` (spec 9.2, M11).

**An update changes no printed label.** An install that had the Kept integration configured is
every install with any trace of it: an ``integrations.kept.*`` or ``webhooks.kept_label.*``
settings row, a print rule or an integration default of source ``kept``, or an inbox line of
source ``kept``. For each of the three kinds it gets style ``classic`` with the stored content
type, preset and direction (the rc.2 defaults ``qr_three_lines``, ``compact`` and ``across`` where
nothing was stored); an install without any trace is fresh and gets no rows (style ``kept``,
direction ``auto``). The Kept rules and the Kept default are rewritten from
``{"kind": "content_type", "content_type": X}`` to
``{"kind": "kept_style", "style": "classic", "classic": {"content_type": X}}``. Where no Kept
default is stored (no row, or a row that only carries the version) the rc.2 preset is stored as
that default: rc.2 printed ``qr_three_lines`` for a delivery that matched no rule, whatever the
kind's content type said, while the P5b preset names no layout and would print the kind's type.
Inbox lines keep the layout and the fields they were created with.

The migration carries its **own frozen copy** of this mapping and imports nothing from ``app``; a
test pins it to the table in the spec.

Way back: ``classic_content_type`` and ``classic_layout_preset`` become ``content_type`` and
``layout_preset`` again, ``style`` is dropped, a stored direction ``auto`` is dropped (the
1.9.0-rc.2 key does not know it), and the Kept rule and default layouts of style Classic become
``content_type`` layouts again (any other style becomes ``qr_three_lines``), as do the layouts of
the parked Kept lines (rc.2 reads ``layout["content_type"]`` of every one).
"""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261216k1"
down_revision: str | Sequence[str] | None = "20261213i4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# --- the frozen mapping (no import from app.*) -------------------------------------------------

_KINDS = ("container", "place", "thing")
_PREFIX = "integrations.kept.label."
_CONTENT_TYPES = ("qr_three_lines", "qr_two_lines", "qr_one_line", "qr_only")
_PRESETS = ("compact", "small_qr", "standard")
_DEFAULT_CONTENT_TYPE = "qr_three_lines"
_DEFAULT_PRESET = "compact"
_DEFAULT_ORIENTATION = "across"
_ORIENTATIONS = ("across", "along")


def _key(kind: str, field: str) -> str:
    return f"{_PREFIX}{kind}.{field}"


def classic_rows(stored: dict[str, Any]) -> dict[str, Any]:
    """The settings rows a configured install gets, from the stored ``stored`` (key to value).

    Pure: the old ``content_type`` and ``layout_preset`` rows become the ``classic_*`` keys and
    are listed under ``None`` (to delete); ``style`` is ``classic``; ``orientation`` is kept
    where it was ``across`` or ``along``, else the rc.2 default ``across``. A value the key does
    not accept is replaced by the default, as the settings reader would.
    """
    rows: dict[str, Any] = {}
    for kind in _KINDS:
        # The old key wins; where it is gone (rows already migrated) the Classic key is the
        # stored value, so a re-run keeps what an earlier run wrote.
        content_type = stored.get(_key(kind, "content_type"))
        if content_type not in _CONTENT_TYPES:
            content_type = stored.get(_key(kind, "classic_content_type"))
        preset = stored.get(_key(kind, "layout_preset"))
        if preset not in _PRESETS:
            preset = stored.get(_key(kind, "classic_layout_preset"))
        orientation = stored.get(_key(kind, "orientation"))
        rows[_key(kind, "style")] = "classic"
        rows[_key(kind, "classic_content_type")] = (
            content_type if content_type in _CONTENT_TYPES else _DEFAULT_CONTENT_TYPE
        )
        rows[_key(kind, "classic_layout_preset")] = (
            preset if preset in _PRESETS else _DEFAULT_PRESET
        )
        rows[_key(kind, "orientation")] = (
            orientation if orientation in _ORIENTATIONS else _DEFAULT_ORIENTATION
        )
        rows[_key(kind, "content_type")] = None
        rows[_key(kind, "layout_preset")] = None
    return rows


def classic_layout(layout: Any) -> Any:
    """A stored ``content_type`` layout as the ``kept_style`` Classic layout; others as they are."""
    if not isinstance(layout, dict) or layout.get("kind") != "content_type":
        return layout
    classic: dict[str, Any] = {"content_type": layout.get("content_type")}
    out: dict[str, Any] = {"kind": "kept_style", "style": "classic", "classic": classic}
    if layout.get("orientation") in _ORIENTATIONS:
        out["orientation"] = layout["orientation"]
    return out


def content_type_layout(layout: Any) -> Any:
    """The way back: a ``kept_style`` layout as the rc.2 ``content_type`` layout."""
    if not isinstance(layout, dict) or layout.get("kind") != "kept_style":
        return layout
    classic = layout.get("classic")
    value = classic.get("content_type") if isinstance(classic, dict) else None
    value = value if value in _CONTENT_TYPES else _DEFAULT_CONTENT_TYPE
    if layout.get("style") != "classic":
        value = _DEFAULT_CONTENT_TYPE
    return {"kind": "content_type", "content_type": value}


def _map_decision(decision: Any, convert: Any) -> Any:
    if not isinstance(decision, dict):
        return decision
    return {**decision, "layout": convert(decision.get("layout"))}


def _map_outcome(outcome: Any, convert: Any) -> Any:
    if not isinstance(outcome, dict) or outcome.get("kind") != "print":
        return outcome
    decisions = outcome.get("decisions")
    if not isinstance(decisions, list):
        return outcome
    return {**outcome, "decisions": [_map_decision(d, convert) for d in decisions]}


# --- database access ---------------------------------------------------------------------------


def _stored_settings(bind: sa.engine.Connection) -> dict[str, Any]:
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
    return stored


def _count(bind: sa.engine.Connection, sql: str) -> int:
    return int(bind.execute(sa.text(sql)).scalar_one())


def kept_is_configured(bind: sa.engine.Connection) -> bool:
    """Any trace of the Kept integration (see the module docstring)."""
    checks = (
        "SELECT count(*) FROM app_settings WHERE key LIKE 'integrations.kept.%'"
        " OR key LIKE 'webhooks.kept\\_label.%' ESCAPE '\\'",
        "SELECT count(*) FROM print_rules WHERE integration = 'kept'",
        "SELECT count(*) FROM integration_print_defaults WHERE integration = 'kept'",
        "SELECT count(*) FROM inbox_items WHERE source_app = 'kept'",
    )
    return any(_count(bind, sql) for sql in checks)


def _write(bind: sa.engine.Connection, rows: dict[str, Any]) -> None:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
    for key, value in rows.items():
        if value is None:
            bind.execute(sa.text("DELETE FROM app_settings WHERE key = :key"), {"key": key})
            continue
        bind.execute(
            sa.text(
                "INSERT INTO app_settings (key, value_json, updated_at) VALUES (:key, :value, :now)"
                " ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json,"
                " updated_at = excluded.updated_at"
            ),
            {"key": key, "value": json.dumps(value), "now": now},
        )


def _rewrite_decisions(bind: sa.engine.Connection, convert: Any) -> None:
    rules = bind.execute(sa.text("SELECT id, outcome FROM print_rules WHERE integration = 'kept'"))
    for rule_id, outcome in rules.all():
        old = json.loads(outcome) if isinstance(outcome, str) else outcome
        new = _map_outcome(old, convert)
        if new != old:
            bind.execute(
                sa.text("UPDATE print_rules SET outcome = :outcome WHERE id = :id").bindparams(
                    sa.bindparam("outcome", type_=sa.JSON())
                ),
                {"outcome": new, "id": rule_id},
            )
    default = bind.execute(
        sa.text("SELECT decision FROM integration_print_defaults WHERE integration = 'kept'")
    ).first()
    if default is not None and default[0] is not None:
        old = json.loads(default[0]) if isinstance(default[0], str) else default[0]
        new = _map_decision(old, convert)
        if new != old:
            bind.execute(
                sa.text(
                    "UPDATE integration_print_defaults SET decision = :decision"
                    " WHERE integration = 'kept'"
                ).bindparams(sa.bindparam("decision", type_=sa.JSON())),
                {"decision": new},
            )


def rc2_preset_decision() -> dict[str, Any]:
    """The rc.2 preset default of the Kept source, as the stored Classic decision."""
    return {
        "target": "inbox",
        "printer": None,
        "sheet_type": None,
        "layout": classic_layout({"kind": "content_type", "content_type": _DEFAULT_CONTENT_TYPE}),
        "cut": "printer_default",
        "copies": 1,
    }


def _store_the_rc2_preset(bind: sa.engine.Connection) -> None:
    """Where no Kept default decision is stored, store the rc.2 preset (see the docstring)."""
    row = bind.execute(
        sa.text("SELECT decision FROM integration_print_defaults WHERE integration = 'kept'")
    ).first()
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
    if row is None:
        statement = sa.text(
            "INSERT INTO integration_print_defaults (integration, decision, version, updated_at)"
            " VALUES ('kept', :decision, 1, :now)"
        )
    elif row[0] is None:
        statement = sa.text(
            "UPDATE integration_print_defaults SET decision = :decision, updated_at = :now"
            " WHERE integration = 'kept'"
        )
    else:
        return
    bind.execute(
        statement.bindparams(sa.bindparam("decision", type_=sa.JSON())),
        {"decision": rc2_preset_decision(), "now": now},
    )


def _rewrite_lines(bind: sa.engine.Connection, convert: Any) -> None:
    """The layouts of the parked Kept lines: rc.2 reads ``layout["content_type"]`` of every one."""
    lines = bind.execute(sa.text("SELECT id, layout FROM inbox_items WHERE source_app = 'kept'"))
    for line_id, layout in lines.all():
        old = json.loads(layout) if isinstance(layout, str) else layout
        new = convert(old)
        if new != old:
            bind.execute(
                sa.text("UPDATE inbox_items SET layout = :layout WHERE id = :id").bindparams(
                    sa.bindparam("layout", type_=sa.JSON())
                ),
                {"layout": new, "id": line_id},
            )


def upgrade() -> None:
    """Upgrade data: a configured install moves to Classic, nothing it prints changes."""
    bind = op.get_bind()
    if not kept_is_configured(bind):
        return
    _write(bind, classic_rows(_stored_settings(bind)))
    _rewrite_decisions(bind, classic_layout)
    _store_the_rc2_preset(bind)


def downgrade() -> None:
    """Downgrade data: the Classic keys and layouts become the rc.2 ones again."""
    bind = op.get_bind()
    stored = _stored_settings(bind)
    rows: dict[str, Any] = {}
    for kind in _KINDS:
        for new, old in (
            ("classic_content_type", "content_type"),
            ("classic_layout_preset", "layout_preset"),
        ):
            if _key(kind, new) in stored:
                rows[_key(kind, old)] = stored[_key(kind, new)]
            rows[_key(kind, new)] = None
        rows[_key(kind, "style")] = None
        if stored.get(_key(kind, "orientation")) == "auto":
            rows[_key(kind, "orientation")] = None
    _write(bind, rows)
    _rewrite_decisions(bind, content_type_layout)
    _rewrite_lines(bind, content_type_layout)
