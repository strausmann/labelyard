# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration 20261223s1: Kept inbox lines parked before the change get the short code as reference.

A new add of the item stores the folded code (``StoredRefPlugin``); lines parked earlier under
``place:<uuid>``, a link or a lower-case code must merge with it, not split from it.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from app.inbox.service import InboxLimits, NewLabelLine, add_label_line
from app.inbox.snapshot import snapshot_hash, to_snapshot

from tests.helpers.db_1_7_1 import build_db_1_7_1, factory_for, migrate

pytestmark = pytest.mark.asyncio

_REV = "20261223s1"
_PREV = "20261216k1"
_NOW = "2026-12-16 10:00:00"
_LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}
_BASE = {"title": "Garage", "secondary": ["Kept 5NP-Q2R"]}


def _kept_snapshot(code: str | None) -> dict[str, Any]:
    kept = {"kind": "place", "name": "Garage", "style": "kept"}
    return {**_BASE, **({"kept": {**kept, "code": code}} if code is not None else {})}


def _insert(
    db: Path, ref: str | None, snapshot: Any, *, source_app: str = "kept", copies: int = 1
) -> str:
    line_id = uuid.uuid4().hex
    digest = snapshot_hash(to_snapshot(_BASE))
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO inbox_items (id, kind, source_app, item_ref, refreshable, layout,"
            " snapshot, snapshot_at, snapshot_complete, snapshot_hash, copies, cut, version,"
            " origin, created_at, updated_at, expires_at) VALUES (?, 'label', ?, ?, 1, ?, ?, ?,"
            " 1, ?, ?, 'printer_default', 1, 'api', ?, ?, ?)",
            (
                line_id,
                source_app,
                ref,
                json.dumps(_LAYOUT),
                snapshot if isinstance(snapshot, str) else json.dumps(snapshot),
                _NOW,
                digest,
                copies,
                _NOW,
                _NOW,
                "2027-12-31 00:00:00",
            ),
        )
        con.commit()
    return line_id


def _refs(db: Path) -> dict[str, str | None]:
    with sqlite3.connect(db) as con:
        return {str(i): r for i, r in con.execute("SELECT id, item_ref FROM inbox_items")}


async def _fresh(tmp_path: Path) -> Path:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _PREV)
    return db


@pytest.mark.parametrize(
    "old",
    [
        "place:0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a30",
        "/t/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a20",
        "https://kept.example.invalid/l/5NPQ2R",
        "5npq2r",
        "5NP-Q2R",
    ],
)
async def test_an_old_reference_form_becomes_the_short_code(tmp_path: Path, old: str) -> None:
    db = await _fresh(tmp_path)
    line = _insert(db, old, _kept_snapshot("5NPQ2R"))
    await migrate(db, _REV)
    assert _refs(db) == {line: "5NPQ2R"}


async def test_a_lower_case_code_in_the_snapshot_is_folded_up(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    line = _insert(db, "x", _kept_snapshot("5npq2r"))
    await migrate(db, _REV)
    assert _refs(db) == {line: "5NPQ2R"}


@pytest.mark.parametrize(
    "snapshot",
    [{}, _kept_snapshot(None), _kept_snapshot("not-a-code"), _kept_snapshot("5NPQ2"), "not json"],
)
async def test_a_line_without_a_valid_code_stays_as_it_is(tmp_path: Path, snapshot: Any) -> None:
    db = await _fresh(tmp_path)
    line = _insert(db, "/t/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a20", snapshot)
    other = _insert(db, None, snapshot)
    await migrate(db, _REV)
    assert _refs(db) == {line: "/t/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a20", other: None}


async def test_a_line_of_another_source_is_not_touched(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    line = _insert(db, "grcy:p:12", _kept_snapshot("5NPQ2R"), source_app="grocy")
    await migrate(db, _REV)
    assert _refs(db) == {line: "grcy:p:12"}


async def test_existing_duplicates_stay_two_lines_with_their_copies(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    one = _insert(db, "place:0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a30", _kept_snapshot("5NPQ2R"))
    two = _insert(db, "5npq2r", _kept_snapshot("5NPQ2R"), copies=3)
    await migrate(db, _REV)
    assert _refs(db) == {one: "5NPQ2R", two: "5NPQ2R"}
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT count(*), sum(copies) FROM inbox_items").fetchone() == (2, 4)


async def test_running_it_again_changes_nothing(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    _insert(db, "5npq2r", _kept_snapshot("5NPQ2R"))
    await migrate(db, _REV)
    first = _refs(db)
    await migrate(db, f"-{_PREV}")
    assert _refs(db) == first  # the way back leaves the reference as it is
    await migrate(db, _REV)
    assert _refs(db) == first


async def test_a_new_add_merges_into_the_migrated_line(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    line = _insert(db, "place:0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a30", _kept_snapshot("5NPQ2R"))
    await migrate(db, _REV)
    await migrate(db, "head")  # the add below is today's code, which needs today's schema
    factory, dispose = factory_for(db)
    try:
        async with factory() as session:
            result = await add_label_line(
                session,
                NewLabelLine(
                    source_app="kept",
                    item_ref="5NPQ2R",
                    layout=_LAYOUT,
                    snapshot=to_snapshot(_BASE),
                    copies=1,
                    refreshable=True,
                    origin="api",
                    origin_detail=None,
                ),
                limits=InboxLimits(max_items=500, expiry_days=30, max_image_bytes=10_000_000),
                now=datetime(2026, 12, 23, tzinfo=UTC),
            )
            await session.commit()
        assert (str(result.item_id).replace("-", ""), result.outcome) == (line, "merged")
    finally:
        await dispose()
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT count(*), sum(copies) FROM inbox_items").fetchone() == (1, 2)


async def test_the_migration_imports_nothing_from_app() -> None:
    source = next(Path(__file__).parents[2].glob("alembic/versions/*20261223s1*.py")).read_text()
    assert "from app" not in source and "import app" not in source
