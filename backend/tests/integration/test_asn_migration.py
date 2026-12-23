# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration 20261222p1 (P4): the ASN tables and ``sheets.asn`` (#151, ADR 0082).

Tested on a populated database: a 1.7.1 installation with a sheet, cells and a job, migrated to
the head before this revision, upgraded (the four tables and the column exist, every other table,
index and row is as it was), downgraded (the schema is the one before, byte for byte) and upgraded
again. ``sheets`` is not rebuilt: the column is added and dropped in place, so the foreign keys
that point at ``sheets`` and the indexes and checks of ``sheets`` stay as they are.

Alembic's ``env.py`` builds its own engine without the app's pragmas, so the migration itself runs
with ``foreign_keys`` **off** (also at app start). What these tests show is therefore proved
directly: the root page of ``sheets`` in ``sqlite_master`` is the same number before and after
(a rebuild would write a new table), and the foreign keys are checked afterwards with the pragma
switched on by the test, not by the migration.

The constraints are tested on the migrated database itself (a bad row is refused), and the schema
the migration builds is compared with the one ``create_all`` builds from the models, because
``alembic check`` does not compare CHECK constraints.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from pathlib import Path

import app.models  # noqa: F401  (registers every table)
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from app.models.asn import AsnPrefixConfirmation, AsnReservation, AsnSeries, PaperlessConnection
from sqlalchemy import create_engine
from sqlmodel import SQLModel

from tests.helpers.db_1_7_1 import ALEMBIC_INI, build_db_1_7_1, migrate
from tests.helpers.tables import table_of

pytestmark = pytest.mark.asyncio

_REV = "20261222p1"
_PREV = "20261223s1"
_NOW = "2026-12-23 10:00:00"
_NEW_TABLES = (
    "paperless_connections",
    "asn_series",
    "asn_prefix_confirmations",
    "asn_reservations",
)


def _rows(db: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    con = sqlite3.connect(db)
    try:
        return [tuple(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def _tables(db: Path) -> set[str]:
    return {str(r[0]) for r in _rows(db, "SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(db: Path, table: str) -> list[str]:
    return [str(r[1]) for r in _rows(db, f'PRAGMA table_info("{table}")')]


def _schema(db: Path) -> list[tuple[object, ...]]:
    """Every table, index, trigger and view as stored: type, name, owner table and SQL text."""
    return _rows(
        db,
        "SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        " ORDER BY type, name",
    )


def _data(db: Path) -> dict[str, list[tuple[str, ...]]]:
    """All rows of every table that exists before this revision, without the column ``asn``."""
    out: dict[str, list[tuple[str, ...]]] = {}
    for table in sorted(_tables(db) - set(_NEW_TABLES) - {"alembic_version"}):
        cols = ", ".join(f'"{c}"' for c in _columns(db, table) if c != "asn")
        out[table] = sorted(tuple(map(str, r)) for r in _rows(db, f'SELECT {cols} FROM "{table}"'))
    return out


async def _populated(tmp_path: Path) -> tuple[Path, str]:
    """A 1.7.1 database (one sheet) with cells and a job, at the head before this revision."""
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _PREV)
    (sheet_id,) = _rows(db, "SELECT id FROM sheets")[0]
    printer_id, job_id = uuid.uuid4().hex, uuid.uuid4().hex
    con = sqlite3.connect(db)
    try:
        con.execute(
            "INSERT INTO printers (id, name, slug, model, backend, connection, enabled, created_at,"
            " updated_at) VALUES (?, 'Office', 'office-asn', 'm', 'ipp', ?, 1, ?, ?)",
            (printer_id, json.dumps({"uri": "ipp://printer.example.invalid/ipp"}), _NOW, _NOW),
        )
        con.execute(
            "INSERT INTO jobs (id, printer_id, state, payload, created_at, updated_at)"
            " VALUES (?, ?, 'done', ?, ?, ?)",
            (job_id, printer_id, json.dumps({"kind": "sheet_page"}), _NOW, _NOW),
        )
        for cell_no, source in ((2, "grocy"), (3, "api")):
            con.execute(
                "INSERT INTO sheet_cells (sheet_id, cell_no, state, job_id, source, marked_by_hand,"
                " updated_at) VALUES (?, ?, 'used', ?, ?, 0, ?)",
                (sheet_id, cell_no, job_id, source, _NOW),
            )
        con.commit()
    finally:
        con.close()
    return db, str(sheet_id)


async def test_upgrade_creates_the_four_tables_and_sheet_column_downgrade_removes(
    tmp_path: Path,
) -> None:
    db, _ = await _populated(tmp_path)
    assert not set(_NEW_TABLES) & _tables(db)
    assert "asn" not in _columns(db, "sheets")

    await migrate(db, _REV)
    assert set(_NEW_TABLES) <= _tables(db)
    assert "asn" in _columns(db, "sheets")

    await migrate(db, f"-{_PREV}")
    assert not set(_NEW_TABLES) & _tables(db)
    assert "asn" not in _columns(db, "sheets")


async def test_the_prefix_confirmation_records_the_address_it_was_given_for(
    tmp_path: Path,
) -> None:
    # Task 29: the confirmation of the connection ``default`` counts only at the address it was
    # given for; the column is part of the one revision of this package (it is not released yet).
    db, _ = await _populated(tmp_path)
    await migrate(db, _REV)
    assert _columns(db, "asn_prefix_confirmations") == [
        "connection_id",
        "prefix",
        "address_key",
        "confirmed_at",
    ]
    info = {str(r[1]): r for r in _rows(db, 'PRAGMA table_info("asn_prefix_confirmations")')}
    assert info["address_key"][3] == 1  # NOT NULL


async def test_existing_sheets_get_asn_false(tmp_path: Path) -> None:
    db, _ = await _populated(tmp_path)
    assert _rows(db, "SELECT count(*) FROM sheets") != [(0,)]
    await migrate(db, _REV)
    flags = {r[0] for r in _rows(db, "SELECT asn FROM sheets")}
    assert flags == {0}


async def test_nothing_else_changes_on_the_way_up_and_back(tmp_path: Path) -> None:
    db, _ = await _populated(tmp_path)
    schema_before, data_before = _schema(db), _data(db)

    await migrate(db, _REV)
    after_up = _schema(db)
    # Only the new objects, and the one column of ``sheets``, differ.
    new_names = {r[1] for r in after_up} - {r[1] for r in schema_before}
    assert {"asn_reservations", "asn_series", "asn_prefix_confirmations"} <= new_names
    changed = {
        r[1] for r in after_up if r[1] in {b[1] for b in schema_before} and r not in schema_before
    }
    assert changed == {"sheets"}
    # every row of every older table, the sheets, cells and the job included, is as it was
    assert _data(db) == data_before
    assert data_before["sheet_cells"] and data_before["jobs"] and data_before["sheets"]

    await migrate(db, f"-{_PREV}")
    assert _schema(db) == schema_before
    assert _data(db) == data_before


async def test_sheets_keeps_its_indexes_checks_and_foreign_keys(tmp_path: Path) -> None:
    db, _ = await _populated(tmp_path)
    index_sql = "SELECT name, sql FROM sqlite_master WHERE tbl_name = 'sheets' AND type = 'index'"
    probes = (
        index_sql,
        "PRAGMA foreign_key_list(sheets)",
        "PRAGMA foreign_key_list(sheet_cells)",
        "PRAGMA index_list(sheets)",
    )
    before = [_rows(db, sql) for sql in probes]
    assert before[0] and before[2]  # the probes see something to keep
    await migrate(db, _REV)
    (sql,) = _rows(db, "SELECT sql FROM sqlite_master WHERE name = 'sheets'")[0]
    assert "ck_sheets_state" in str(sql) and "ck_sheets_id_placement" in str(sql)
    assert [_rows(db, probe) for probe in probes] == before


async def test_foreign_keys_hold_with_the_pragma_on_after_both_directions(tmp_path: Path) -> None:
    db, _ = await _populated(tmp_path)
    for target in (_REV, f"-{_PREV}", _REV):
        await migrate(db, target)
        con = sqlite3.connect(db)
        try:
            con.execute("PRAGMA foreign_keys = ON")
            assert con.execute("PRAGMA foreign_key_check").fetchall() == []
            assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            # the sheet still opens with its cells: a rebuild with the pragma on would cascade
            assert con.execute("SELECT count(*) FROM sheet_cells").fetchone() == (2,)
        finally:
            con.close()


async def test_the_tables_hold_rows_and_downgrade_drops_them(tmp_path: Path) -> None:
    db, sheet_id = await _populated(tmp_path)
    await migrate(db, _REV)
    series_id = uuid.uuid4().hex
    con = sqlite3.connect(db)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute(
            "INSERT INTO asn_series (id, connection_id, name, marker, range_from, range_to,"
            " padding) VALUES (?, 'default', 'Main', 'GEM', 1, 99999, 5)",
            (series_id,),
        )
        con.execute(
            "INSERT INTO asn_reservations (connection_id, number, series_id, state, sheet_id,"
            " sheet_code, cell_no, created_at, state_changed_at, released_confirmed)"
            " VALUES ('default', 107, ?, 'printed', ?, 'S-0001', 2, ?, ?, 0)",
            (series_id, sheet_id, _NOW, _NOW),
        )
        con.execute("UPDATE sheets SET asn = 1")
        con.commit()
    finally:
        con.close()
    await migrate(db, f"-{_PREV}")
    assert not set(_NEW_TABLES) & _tables(db)
    assert _rows(db, "SELECT count(*) FROM sheet_cells") == [(2,)]
    await migrate(db, _REV)
    assert _rows(db, "SELECT count(*) FROM asn_reservations") == [(0,)]
    assert {r[0] for r in _rows(db, "SELECT asn FROM sheets")} == {0}


async def test_single_new_revision_on_top_of_the_current_head() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    heads = script.get_heads()
    assert len(heads) == 1, f"the chain has branched: {heads}"
    revision = script.get_revision(_REV)
    assert revision is not None and revision.down_revision == _PREV
    # on the one chain: the head descends from this revision (or is it)
    ancestors = {r.revision for r in script.walk_revisions(base="base", head=heads[0])}
    assert _REV in ancestors


async def test_sheets_is_altered_in_place_and_not_rebuilt(tmp_path: Path) -> None:
    # A rebuild (create, copy, drop, rename) gives ``sheets`` a new root page; the pragma was off in
    # the migration, so the foreign-key checks above cannot show it. The root page can.
    db, _ = await _populated(tmp_path)
    root = "SELECT rootpage FROM sqlite_master WHERE type = 'table' AND name = 'sheets'"
    (before,) = _rows(db, root)
    assert before[0]
    await migrate(db, _REV)
    assert _rows(db, root) == [before]
    await migrate(db, f"-{_PREV}")
    assert _rows(db, root) == [before]


def _split_top_level(sql: str) -> list[str]:
    """The top-level, comma separated parts of a ``CREATE TABLE`` (columns and constraints)."""
    body = sql[sql.index("(") + 1 : sql.rindex(")")]
    parts, depth, start = [], 0, 0
    for i, char in enumerate(body):
        depth += (char == "(") - (char == ")")
        if char == "," and depth == 0:
            parts.append(body[start:i])
            start = i + 1
    parts.append(body[start:])
    return sorted(re.sub(r"\s+", " ", p.replace('"', "")).strip() for p in parts)


def _definitions(db: Path) -> dict[str, object]:
    out: dict[str, object] = {}
    names = ", ".join(f"'{n}'" for n in _NEW_TABLES)
    for name, kind, sql in _rows(
        db,
        "SELECT name, type, sql FROM sqlite_master WHERE sql IS NOT NULL"
        f" AND (name IN ({names}) OR tbl_name IN ({names}))",
    ):
        text = str(sql)
        out[str(name)] = _split_top_level(text) if kind == "table" else " ".join(text.split())
    return out


async def test_the_migrated_tables_are_the_ones_the_models_build(tmp_path: Path) -> None:
    # ``alembic check`` does not compare CHECK constraints: this does, by their stored text.
    db, _ = await _populated(tmp_path)
    await migrate(db, _REV)
    built = tmp_path / "models.db"
    engine = create_engine(f"sqlite:///{built}")
    SQLModel.metadata.create_all(
        engine,
        tables=[
            table_of(model)
            for model in (PaperlessConnection, AsnSeries, AsnPrefixConfirmation, AsnReservation)
        ],
    )
    engine.dispose()
    migrated, modelled = _definitions(db), _definitions(built)
    assert set(migrated) == set(modelled)
    assert set(_NEW_TABLES) <= set(migrated)
    for name in migrated:
        assert migrated[name] == modelled[name], name


_SERIES_A = uuid.uuid4().hex  # connection "default"
_SERIES_B = uuid.uuid4().hex  # connection "archive"


Statement = tuple[str, tuple[object, ...]]


def _series(ident: str, conn: str, marker: str, lo: int, hi: int, padding: int) -> Statement:
    sql = (
        "INSERT INTO asn_series (id, connection_id, name, marker, range_from, range_to, padding)"
        " VALUES (?, ?, 's', ?, ?, ?, ?)"
    )
    return sql, (ident, conn, marker, lo, hi, padding)


def _reservation(conn: str, number: int, series: str, state: str = "pending") -> Statement:
    sql = (
        "INSERT INTO asn_reservations (connection_id, number, series_id, state, created_at,"
        " state_changed_at, released_confirmed) VALUES (?, ?, ?, ?, ?, ?, 0)"
    )
    return sql, (conn, number, series, state, _NOW, _NOW)


_TOKEN_SQL = (
    "INSERT INTO paperless_connections (id, slug, name, url, token, timeout, prefix, stale_days)"
    " VALUES (?, ?, 'X', 'https://p.example.invalid', ?, 10.0, 'ASN', 30)"
)
_BAD_ROWS: dict[str, Statement] = {
    "range reversed": _series(uuid.uuid4().hex, "default", "", 10, 9, 5),
    "range starts at zero": _series(uuid.uuid4().hex, "default", "", 0, 9, 5),
    "range ends above the ceiling": _series(uuid.uuid4().hex, "default", "", 1, 2**32, 5),
    "padding below three": _series(uuid.uuid4().hex, "default", "", 1, 9, 2),
    "padding above ten": _series(uuid.uuid4().hex, "default", "", 1, 9, 11),
    "marker with a digit": _series(uuid.uuid4().hex, "default", "G3M", 1, 9, 5),
    "marker of nine letters": _series(uuid.uuid4().hex, "default", "ABCDEFGHI", 1, 9, 5),
    "marker in lower case": _series(uuid.uuid4().hex, "default", "gem", 1, 9, 5),
    "reservation state": _reservation("default", 5, _SERIES_A, "done"),
    "reservation number zero": _reservation("default", 0, _SERIES_A),
    "reservation number above the ceiling": _reservation("default", 2**32, _SERIES_A),
    "reservation of an unknown series": _reservation("default", 5, uuid.uuid4().hex),
    "reservation under a series of another connection": _reservation("default", 5, _SERIES_B),
    "plain token": (_TOKEN_SQL, (uuid.uuid4().hex, "plain", "not-sealed")),
    "token without the v1 prefix": (_TOKEN_SQL, (uuid.uuid4().hex, "nope", "x1.a.b")),
}


async def test_the_migrated_database_refuses_every_bad_row(tmp_path: Path) -> None:
    db, _ = await _populated(tmp_path)
    await migrate(db, _REV)
    con = sqlite3.connect(db)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        for sql, params in (
            _series(_SERIES_A, "default", "", 1, 4_294_967_295, 5),
            _series(_SERIES_B, "archive", "GEM", 1, 100, 5),
            _reservation("default", 7, _SERIES_A),
            (_TOKEN_SQL, (uuid.uuid4().hex, "good", "v1.abc.def")),
        ):
            con.execute(sql, params)  # the good rows go in: the refusals below are the CHECKs
        con.commit()
        for label, (sql, params) in _BAD_ROWS.items():
            with pytest.raises(sqlite3.IntegrityError):
                con.execute(sql, params)
            con.rollback()
            assert label  # shown by pytest in the traceback of the failing entry
        # the primary key: one row per (connection, number)
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(*_reservation("default", 7, _SERIES_A))
        # a series with a reservation cannot be deleted; the foreign key is one composite key
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("DELETE FROM asn_series WHERE id = ?", (_SERIES_A,))
        keys = con.execute("PRAGMA foreign_key_list(asn_reservations)").fetchall()
        assert sorted((k[0], k[2], k[3], k[4]) for k in keys) == [
            (0, "asn_series", "connection_id", "connection_id"),
            (0, "asn_series", "series_id", "id"),
        ]
    finally:
        con.close()


async def test_the_migration_file_sorts_after_its_parent_and_is_dated_after_it() -> None:
    versions = Path(__file__).parents[2] / "alembic" / "versions"
    (child,) = versions.glob(f"*{_REV}*.py")
    (parent,) = versions.glob(f"*{_PREV}*.py")
    assert child.name > parent.name  # a listing by name shows the parent first
    dates = []
    for path in (parent, child):
        found = re.search(r"^Create Date: (\S+ \S+)", path.read_text(), re.MULTILINE)
        assert found is not None
        dates.append(found.group(1))
    assert dates[0] < dates[1]


async def test_the_migration_imports_nothing_from_app() -> None:
    source = next(Path(__file__).parents[2].glob("alembic/versions/*20261222p1*.py")).read_text()
    assert "from app" not in source and "import app" not in source
