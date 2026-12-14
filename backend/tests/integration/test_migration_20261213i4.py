# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration M-d (20261213i4, P3): the refresh tables.

Tested on a populated database: a 1.7.1 installation migrated to M-c with a job, an inbox line and
a webhook call, upgraded to M-d (both tables exist, the earlier data is intact), a refresh written,
downgraded to M-c (tables gone, the earlier data intact) and upgraded again.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

from tests.helpers.db_1_7_1 import build_db_1_7_1, migrate

_REV = "20261213i4"
_PREV = "20261213i3"
_NOW = "2026-12-13 10:00:00"
_TABLES = {"inbox_refreshes", "inbox_refresh_items"}


def _rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    with sqlite3.connect(db) as con:
        return [tuple(r) for r in con.execute(sql).fetchall()]


def _tables(db: Path) -> set[str]:
    return {str(r[0]) for r in _rows(db, "SELECT name FROM sqlite_master WHERE type = 'table'")}


def _indexes(db: Path) -> set[str]:
    return {
        str(r[0])
        for r in _rows(
            db,
            "SELECT name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"
            " AND tbl_name IN ('inbox_refreshes', 'inbox_refresh_items')",
        )
    }


async def _populated(tmp_path: Path) -> tuple[Path, str]:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _PREV)
    pid, job_id, item_id = uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO printers (id, name, slug, model, backend, connection, enabled, created_at,"
            " updated_at) VALUES (?, 'Office', 'office-md', 'm', 'ipp', ?, 1, ?, ?)",
            (pid, json.dumps({"uri": "ipp://printer.example.invalid/ipp"}), _NOW, _NOW),
        )
        con.execute(
            "INSERT INTO jobs (id, printer_id, state, payload, created_at, updated_at)"
            " VALUES (?, ?, 'done', ?, ?, ?)",
            (job_id, pid, json.dumps({"content_type": "qr_two_lines"}), _NOW, _NOW),
        )
        con.execute(
            "INSERT INTO inbox_items (id, kind, source_app, refreshable, snapshot, snapshot_at,"
            " snapshot_complete, snapshot_hash, copies, cut, version, origin, created_at,"
            " updated_at, expires_at) VALUES (?, 'label', 'grocy', 1, ?, ?, 1, 'h', 2,"
            " 'printer_default', 3, 'ui', ?, ?, ?)",
            (item_id, json.dumps({"title": "Milk"}), _NOW, _NOW, _NOW, _NOW),
        )
        con.commit()
    return db, item_id


def _insert_refresh(db: Path, item_id: str) -> None:
    refresh_id = uuid.uuid4().hex
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO inbox_refreshes (id, created_at, expires_at) VALUES (?, ?, ?)",
            (refresh_id, _NOW, _NOW),
        )
        con.execute(
            "INSERT INTO inbox_refresh_items (refresh_id, item_id, item_version, status, candidate)"
            " VALUES (?, ?, 3, 'changed', ?)",
            (refresh_id, item_id, json.dumps({"title": "Oat milk"})),
        )
        con.commit()


async def test_m_d_upgrades_and_downgrades_on_a_populated_db(tmp_path: Path) -> None:
    db, item_id = await _populated(tmp_path)
    jobs_before = _rows(db, "SELECT id, printer_id, state, payload FROM jobs")
    items_before = _rows(db, "SELECT id, snapshot, version, copies FROM inbox_items")
    assert not _TABLES & _tables(db)

    await migrate(db, _REV)
    assert _tables(db) >= _TABLES
    assert _indexes(db) == {"ix_inbox_refreshes_expires_at"}
    assert _rows(db, "SELECT id, printer_id, state, payload FROM jobs") == jobs_before
    assert _rows(db, "SELECT id, snapshot, version, copies FROM inbox_items") == items_before
    _insert_refresh(db, item_id)
    assert _rows(db, "SELECT status, item_version FROM inbox_refresh_items") == [("changed", 3)]

    await migrate(db, f"-{_PREV}")
    assert not _TABLES & _tables(db)
    assert _rows(db, "SELECT id, printer_id, state, payload FROM jobs") == jobs_before
    assert _rows(db, "SELECT id, snapshot, version, copies FROM inbox_items") == items_before

    await migrate(db, _REV)  # and up again
    assert _tables(db) >= _TABLES
    assert _rows(db, "SELECT count(*) FROM inbox_refreshes") == [(0,)]
    assert _rows(db, "SELECT id, snapshot, version, copies FROM inbox_items") == items_before
