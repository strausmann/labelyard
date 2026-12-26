# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration 20261226a1: ``inbox_items.created_by_key_id``, the key a line counts for.

The column is nullable and added in place: lines that exist keep NULL and count for nobody.
"""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.helpers.db_1_7_1 import ALEMBIC_INI, build_db_1_7_1, migrate

pytestmark = pytest.mark.asyncio

_REV = "20261226a1"
_PREV = "20261222p1"
_NOW = "2026-12-24 10:00:00"
_COLUMN = "created_by_key_id"


def _rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    con = sqlite3.connect(db)
    try:
        return [tuple(r) for r in con.execute(sql).fetchall()]
    finally:
        con.close()


def _columns(db: Path) -> list[str]:
    return [str(r[1]) for r in _rows(db, "PRAGMA table_info(inbox_items)")]


def _schema(db: Path) -> list[tuple[object, ...]]:
    return _rows(
        db,
        "SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        " ORDER BY type, name",
    )


async def _populated(tmp_path: Path) -> tuple[Path, str]:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _PREV)
    line_id = uuid.uuid4().hex
    con = sqlite3.connect(db)
    try:
        con.execute(
            "INSERT INTO inbox_items (id, kind, source_app, refreshable, snapshot_at,"
            " snapshot_complete, snapshot_hash, copies, cut, version, origin, created_at,"
            " updated_at, expires_at) VALUES (?, 'label', 'manual', 0, ?, 1, 'h', 3,"
            " 'printer_default', 1, 'ui', ?, ?, '2027-12-31 00:00:00')",
            (line_id, _NOW, _NOW, _NOW),
        )
        con.commit()
    finally:
        con.close()
    return db, line_id


async def test_the_column_is_added_nullable_and_old_lines_count_for_nobody(tmp_path: Path) -> None:
    db, line_id = await _populated(tmp_path)
    assert _COLUMN not in _columns(db)

    await migrate(db, _REV)

    assert _columns(db)[-1] == _COLUMN
    assert _rows(db, f"SELECT id, copies, {_COLUMN} FROM inbox_items") == [(line_id, 3, None)]
    info = {str(r[1]): r for r in _rows(db, "PRAGMA table_info(inbox_items)")}
    assert info[_COLUMN][3] == 0  # nullable


async def test_the_way_back_restores_the_schema_and_keeps_the_lines(tmp_path: Path) -> None:
    db, line_id = await _populated(tmp_path)
    before = _schema(db)

    await migrate(db, _REV)
    await migrate(db, f"-{_PREV}")

    assert _schema(db) == before
    assert _rows(db, "SELECT id, copies FROM inbox_items") == [(line_id, 3)]
    await migrate(db, _REV)
    assert _rows(db, f"SELECT {_COLUMN} FROM inbox_items") == [(None,)]


async def test_single_new_revision_on_top_of_the_previous_head() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    heads = script.get_heads()
    assert len(heads) == 1, f"the chain has branched: {heads}"
    revision = script.get_revision(_REV)
    assert revision is not None and revision.down_revision == _PREV


async def test_the_migration_imports_nothing_from_app() -> None:
    source = next(Path(__file__).parents[2].glob(f"alembic/versions/*{_REV}*.py")).read_text()
    assert "from app" not in source and "import app" not in source
