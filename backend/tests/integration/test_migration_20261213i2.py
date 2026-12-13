# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration M-b (20261213i2, P3): the rule tables.

Tested on a populated database: a 1.7.1 installation migrated to M-a with a job, upgraded to M-b
(both tables exist, the job survives), rules inserted, downgraded to M-a (tables gone, the job
intact) and upgraded again to an empty rule set.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

import pytest

from tests.helpers.db_1_7_1 import build_db_1_7_1, migrate

_REV = "20261213i2"
_PREV = "20261213i1"
_NOW = "2026-12-13 10:00:00"
_TABLES = ("integration_print_defaults", "print_rules")


def _rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    with sqlite3.connect(db) as con:
        return [tuple(r) for r in con.execute(sql).fetchall()]


def _tables(db: Path) -> set[str]:
    return {str(r[0]) for r in _rows(db, "SELECT name FROM sqlite_master WHERE type = 'table'")}


def _insert_rule(
    con: sqlite3.Connection, integration: str, position: int, source: str = "user"
) -> None:
    con.execute(
        "INSERT INTO print_rules (id, integration, position, enabled, conditions, outcome, source,"
        " version, created_at, updated_at) VALUES (?, ?, ?, 1, '[]', ?, ?, 1, ?, ?)",
        (uuid.uuid4().hex, integration, position, json.dumps({"kind": "skip"}), source, _NOW, _NOW),
    )


async def _populated(tmp_path: Path) -> tuple[Path, str]:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _PREV)
    pid, job_id = uuid.uuid4().hex, uuid.uuid4().hex
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO printers (id, name, slug, model, backend, connection, enabled, created_at,"
            " updated_at) VALUES (?, 'Office', 'office-mb', 'm', 'ipp', ?, 1, ?, ?)",
            (pid, json.dumps({"uri": "ipp://printer.example.invalid/ipp"}), _NOW, _NOW),
        )
        con.execute(
            "INSERT INTO jobs (id, printer_id, state, payload, created_at, updated_at)"
            " VALUES (?, ?, 'done', ?, ?, ?)",
            (job_id, pid, json.dumps({"content_type": "qr_two_lines"}), _NOW, _NOW),
        )
        con.commit()
    return db, job_id


async def test_m_b_upgrades_and_downgrades_on_a_populated_db(tmp_path: Path) -> None:
    db, _job_id = await _populated(tmp_path)
    jobs_before = _rows(db, "SELECT id, printer_id, state, payload, data_source FROM jobs")
    assert not set(_TABLES) & _tables(db)

    await migrate(db, _REV)
    assert set(_TABLES) <= _tables(db)
    assert _rows(db, "SELECT id, printer_id, state, payload, data_source FROM jobs") == jobs_before
    assert _rows(db, "SELECT count(*) FROM print_rules") == [(0,)]
    assert _rows(db, "SELECT count(*) FROM integration_print_defaults") == [(0,)]
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO integration_print_defaults (integration, decision, version, updated_at)"
            " VALUES ('grocy', NULL, 2, ?)",
            (_NOW,),
        )  # a version row without a decision is legal (F14)
        _insert_rule(con, "grocy", 0)
        con.commit()

    await migrate(db, f"-{_PREV}")
    assert not set(_TABLES) & _tables(db)
    assert _rows(db, "SELECT id, printer_id, state, payload, data_source FROM jobs") == jobs_before

    await migrate(db, _REV)  # and up again, empty
    assert set(_TABLES) <= _tables(db)
    assert _rows(db, "SELECT count(*) FROM print_rules") == [(0,)]
    assert _rows(db, "SELECT id, printer_id, state, payload, data_source FROM jobs") == jobs_before


async def test_rule_constraints(tmp_path: Path) -> None:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _REV)
    with sqlite3.connect(db) as con:
        _insert_rule(con, "grocy", 0)
        _insert_rule(con, "other", 0)  # positions are per integration
        with pytest.raises(sqlite3.IntegrityError):
            _insert_rule(con, "grocy", 0)  # unique (integration, position)
        with pytest.raises(sqlite3.IntegrityError):
            _insert_rule(con, "grocy", -1)
        with pytest.raises(sqlite3.IntegrityError):
            _insert_rule(con, "grocy", 1, source="bogus")
        _insert_rule(con, "grocy", 1, source="migration")
        _insert_rule(con, "grocy", 2, source="preset")
