# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration M-a (20261213i1, P3): inbox tables and ``jobs.data_source``.

Tested on a populated database: a 1.7.1 installation migrated to S1 with a job, upgraded to M-a
(the tables exist, the old job survives with ``data_source`` null, ``inbox_state`` holds revision
0, the expression indexes of ``jobs`` survive the table rebuild), downgraded to S1 (tables and
column gone, the job intact) and upgraded again.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

import pytest

from tests.helpers.db_1_7_1 import build_db_1_7_1, migrate

_REV = "20261213i1"
_PREV = "20261203s1"
_NOW = "2026-12-13 10:00:00"
_TABLES = ("inbox_items", "inbox_images", "inbox_idempotency", "inbox_state")


def _rows(db: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    with sqlite3.connect(db) as con:
        return [tuple(r) for r in con.execute(sql, params).fetchall()]


def _tables(db: Path) -> set[str]:
    return {str(r[0]) for r in _rows(db, "SELECT name FROM sqlite_master WHERE type = 'table'")}


def _job_columns(db: Path) -> set[str]:
    return {str(r[1]) for r in _rows(db, "PRAGMA table_info(jobs)")}


def _job_indexes(db: Path) -> dict[str, str]:
    return {
        str(r[0]): " ".join(str(r[1]).split())
        for r in _rows(
            db,
            "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'jobs'"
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
            " updated_at) VALUES (?, 'Office', 'office-ma', 'm', 'ipp', ?, 1, ?, ?)",
            (pid, json.dumps({"uri": "ipp://printer.example.invalid/ipp"}), _NOW, _NOW),
        )
        con.execute(
            "INSERT INTO jobs (id, printer_id, state, payload, created_at, updated_at)"
            " VALUES (?, ?, 'done', ?, ?, ?)",
            (job_id, pid, json.dumps({"content_type": "qr_two_lines"}), _NOW, _NOW),
        )
        con.commit()
    return db, job_id


async def test_m_a_upgrades_and_downgrades_on_a_populated_db(tmp_path: Path) -> None:
    db, job_id = await _populated(tmp_path)
    jobs_before = _rows(db, "SELECT id, printer_id, state, payload FROM jobs")
    indexes_before = _job_indexes(db)
    assert not set(_TABLES) & _tables(db)
    assert "data_source" not in _job_columns(db)

    await migrate(db, _REV)
    assert set(_TABLES) <= _tables(db)
    assert "data_source" in _job_columns(db)
    assert _rows(db, "SELECT data_source FROM jobs WHERE id = ?", (job_id,)) == [(None,)]
    assert _rows(db, "SELECT id, printer_id, state, payload FROM jobs") == jobs_before
    assert _rows(db, "SELECT id, revision FROM inbox_state") == [(1, 0)]
    # the rebuild of ``jobs`` must not lose the expression indexes SQLAlchemy cannot reflect
    assert _job_indexes(db) == indexes_before

    await migrate(db, f"-{_PREV}")
    assert not set(_TABLES) & _tables(db)
    assert "data_source" not in _job_columns(db)
    assert _rows(db, "SELECT id, printer_id, state, payload FROM jobs") == jobs_before
    assert _job_indexes(db) == indexes_before

    await migrate(db, _REV)  # and up again
    assert set(_TABLES) <= _tables(db)
    assert _rows(db, "SELECT id, revision FROM inbox_state") == [(1, 0)]
    assert _rows(db, "SELECT id, printer_id, state, payload FROM jobs") == jobs_before


async def test_inbox_state_allows_one_row(tmp_path: Path) -> None:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _REV)
    with sqlite3.connect(db) as con:
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("INSERT INTO inbox_state (id, revision) VALUES (2, 0)")
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("INSERT INTO inbox_state (id, revision) VALUES (1, 5)")  # duplicate id


async def test_data_source_check_constraint(tmp_path: Path) -> None:
    db, job_id = await _populated(tmp_path)
    await migrate(db, _REV)
    with sqlite3.connect(db) as con:
        for value in ("fresh", "stored", "snapshot", "snapshot_fallback", None):
            con.execute("UPDATE jobs SET data_source = ? WHERE id = ?", (value, job_id))
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("UPDATE jobs SET data_source = 'bogus' WHERE id = ?", (job_id,))


async def test_deleting_a_line_deletes_its_image(tmp_path: Path) -> None:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _REV)
    item_id, image_id = uuid.uuid4().hex, uuid.uuid4().hex
    with sqlite3.connect(db) as con:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute(
            "INSERT INTO inbox_items (id, kind, source_app, refreshable, snapshot_at,"
            " snapshot_complete, snapshot_hash, image_id, medium_key, copies, cut, version, origin,"
            " created_at, updated_at, expires_at) VALUES (?, 'image', 'manual', 0, ?, 1, 'h', ?,"
            " 'tape:12', 1, 'printer_default', 1, 'api', ?, ?, ?)",
            (item_id, _NOW, image_id, _NOW, _NOW, _NOW),
        )
        con.execute(
            "INSERT INTO inbox_images (id, item_id, data, mime, width_px, height_px, sha256,"
            " size_bytes) VALUES (?, ?, x'89504e47', 'image/png', 1, 1, 'h', 4)",
            (image_id, item_id),
        )
        con.execute("DELETE FROM inbox_items WHERE id = ?", (item_id,))
        assert con.execute("SELECT count(*) FROM inbox_images").fetchone() == (0,)


async def test_idempotency_scope_key_is_unique(tmp_path: Path) -> None:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _REV)
    sql = (
        "INSERT INTO inbox_idempotency (id, scope_key, request_hash, outcome, created_at)"
        " VALUES (?, 'key:1', 'h', 'parked', ?)"
    )
    with sqlite3.connect(db) as con:
        con.execute(sql, (uuid.uuid4().hex, _NOW))
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(sql, (uuid.uuid4().hex, _NOW))
        # settled_at and final_state are nullable
        assert con.execute("SELECT settled_at, final_state FROM inbox_idempotency").fetchall() == [
            (None, None)
        ]
