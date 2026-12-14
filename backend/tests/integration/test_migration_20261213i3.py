# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration M-c (20261213i3, P3): the webhook call log table.

Tested on a populated database: a 1.7.1 installation migrated to M-b with a job and a print rule,
upgraded to M-c (the table exists with ``settlements`` and ``replay_of``, the earlier data is
intact), a record written, downgraded to M-b (table and indexes gone, the earlier data intact) and
upgraded again.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

from tests.helpers.db_1_7_1 import build_db_1_7_1, migrate

_REV = "20261213i3"
_PREV = "20261213i2"
_NOW = "2026-12-13 10:00:00"


def _rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    with sqlite3.connect(db) as con:
        return [tuple(r) for r in con.execute(sql).fetchall()]


def _tables(db: Path) -> set[str]:
    return {str(r[0]) for r in _rows(db, "SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(db: Path) -> set[str]:
    return {str(r[1]) for r in _rows(db, "PRAGMA table_info(webhook_calls)")}


def _indexes(db: Path) -> set[str]:
    return {
        str(r[0])
        for r in _rows(
            db,
            "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'webhook_calls'"
            " AND sql IS NOT NULL",
        )
    }


async def _populated(tmp_path: Path) -> tuple[Path, str]:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _PREV)
    pid, job_id = uuid.uuid4().hex, uuid.uuid4().hex
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO printers (id, name, slug, model, backend, connection, enabled, created_at,"
            " updated_at) VALUES (?, 'Office', 'office-mc', 'm', 'ipp', ?, 1, ?, ?)",
            (pid, json.dumps({"uri": "ipp://printer.example.invalid/ipp"}), _NOW, _NOW),
        )
        con.execute(
            "INSERT INTO jobs (id, printer_id, state, payload, created_at, updated_at)"
            " VALUES (?, ?, 'done', ?, ?, ?)",
            (job_id, pid, json.dumps({"content_type": "qr_two_lines"}), _NOW, _NOW),
        )
        con.commit()
    return db, job_id


def _insert_call(db: Path) -> None:
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO webhook_calls (id, received_at, route, redacted_paths, http_status,"
            " duration_ms, inbox_item_ids, job_ids, replay_of, settlements)"
            " VALUES (?, ?, 'grocy/label', '[]', 202, 12, '[]', '[]', ?, ?)",
            (uuid.uuid4().hex, _NOW, uuid.uuid4().hex, json.dumps([{"job_id": "x"}])),
        )
        con.commit()


async def test_m_c_upgrades_and_downgrades_on_a_populated_db(tmp_path: Path) -> None:
    db, _job_id = await _populated(tmp_path)
    jobs_before = _rows(db, "SELECT id, printer_id, state, payload FROM jobs")
    defaults_before = _rows(db, "SELECT integration, version FROM integration_print_defaults")
    assert "webhook_calls" not in _tables(db)

    await migrate(db, _REV)
    assert "webhook_calls" in _tables(db)
    assert {
        "settlements",
        "replay_of",
        "authenticated",
        "dropped_fields",
        "payload_truncated",
        "body_size_class",
    } <= _columns(db)
    assert _indexes(db) == {
        "ix_webhook_calls_received_at",
        "ix_webhook_calls_authenticated_received_at",
    }
    assert _rows(db, "SELECT id, printer_id, state, payload FROM jobs") == jobs_before
    _insert_call(db)
    assert _rows(db, "SELECT http_status, payload_truncated FROM webhook_calls") == [(202, 0)]

    await migrate(db, f"-{_PREV}")
    assert "webhook_calls" not in _tables(db)
    assert _rows(db, "SELECT id, printer_id, state, payload FROM jobs") == jobs_before
    assert (
        _rows(db, "SELECT integration, version FROM integration_print_defaults") == defaults_before
    )

    await migrate(db, _REV)  # and up again
    assert "webhook_calls" in _tables(db)
    assert _rows(db, "SELECT count(*) FROM webhook_calls") == [(0,)]
    assert _rows(db, "SELECT id, printer_id, state, payload FROM jobs") == jobs_before
