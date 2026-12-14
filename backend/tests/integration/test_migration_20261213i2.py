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


# --- Grocy data step (spec 14.2, Task 14) -------------------------------------------------------

_P = "integrations.grocy.label."


def _store_settings(db: Path, values: dict[str, object]) -> None:
    with sqlite3.connect(db) as con:
        for key, value in values.items():
            con.execute(
                "INSERT INTO app_settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value), _NOW),
            )
        con.commit()


def _grocy_rows(db: Path) -> tuple[list[tuple[object, ...]], list[tuple[object, ...]]]:
    defaults = _rows(
        db, "SELECT integration, decision, version FROM integration_print_defaults ORDER BY 1"
    )
    rules = _rows(
        db,
        "SELECT position, conditions, outcome, source, enabled FROM print_rules"
        " WHERE integration = 'grocy' ORDER BY position",
    )
    return defaults, rules


_LEGACY = {
    _P + "enabled": True,
    _P + "printer": "office-mb",
    _P + "sheet_type": "avery-5160",
    _P + "chore.printer": "page-b",
    _P + "battery.printer": "page-c",
    _P + "battery.sheet_type": "sheet-c",
    _P + "recipe.content_type": "qr_one_line",
}


async def test_data_step_writes_default_and_rules_and_leaves_the_old_keys(tmp_path: Path) -> None:
    db, _job_id = await _populated(tmp_path)
    _store_settings(db, _LEGACY)
    settings_before = _rows(db, "SELECT key, value_json FROM app_settings ORDER BY key")
    await migrate(db, _REV)
    defaults, rules = _grocy_rows(db)
    assert [d[0] for d in defaults] == ["grocy"] and defaults[0][2] == 1
    default = json.loads(str(defaults[0][1]))
    assert default["target"] == "print_now"
    assert (default["printer"], default["sheet_type"]) == ("office-mb", "avery-5160")
    assert default["layout"] == {"kind": "content_type", "content_type": "qr_two_lines"}
    assert [json.loads(str(r[1]))[0]["value"] for r in rules] == [
        "stock_entry",
        "chore",
        "battery",
        "recipe",
    ]
    assert {r[3] for r in rules} == {"migration"} and {r[4] for r in rules} == {1}
    battery = json.loads(str(rules[2][2]))["decisions"][0]
    assert (battery["printer"], battery["sheet_type"]) == ("page-c", "sheet-c")
    assert _rows(db, "SELECT key, value_json FROM app_settings ORDER BY key") == settings_before


async def test_upgrade_then_downgrade_leaves_the_old_keys_intact(tmp_path: Path) -> None:
    db, job_id = await _populated(tmp_path)
    _store_settings(db, _LEGACY)
    settings_before = _rows(db, "SELECT key, value_json FROM app_settings ORDER BY key")
    await migrate(db, _REV)
    await migrate(db, f"-{_PREV}")
    assert not set(_TABLES) & _tables(db)
    assert _rows(db, "SELECT key, value_json FROM app_settings ORDER BY key") == settings_before
    assert _rows(db, f"SELECT count(*) FROM jobs WHERE id = '{job_id}'") == [(1,)]
    await migrate(db, _REV)  # up again: the step runs again on the intact keys
    assert len(_grocy_rows(db)[1]) == 4


async def test_never_configured_installation_gets_no_rows(tmp_path: Path) -> None:
    db, _job_id = await _populated(tmp_path)
    await migrate(db, _REV)
    assert _grocy_rows(db) == ([], [])


async def test_disabled_with_a_stored_key_still_migrates(tmp_path: Path) -> None:
    db, _job_id = await _populated(tmp_path)
    _store_settings(db, {_P + "enabled": False, _P + "chore.printer": "page-b"})
    await migrate(db, _REV)
    defaults, rules = _grocy_rows(db)
    assert len(defaults) == 1
    assert [json.loads(str(r[1]))[0]["value"] for r in rules] == ["stock_entry", "chore"]


async def test_disabled_alone_writes_nothing(tmp_path: Path) -> None:
    db, _job_id = await _populated(tmp_path)
    _store_settings(db, {_P + "enabled": False})
    await migrate(db, _REV)
    assert _grocy_rows(db) == ([], [])


def _step_module() -> object:
    import importlib.util

    path = Path(__file__).parents[2] / "alembic" / "versions"
    (file,) = path.glob("2026_12_13_0002-20261213i2_print_rules.py")
    spec = importlib.util.spec_from_file_location("migration_i2", file)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_data_step_is_idempotent_and_never_overwrites_a_user_edit(tmp_path: Path) -> None:
    import sqlalchemy as sa

    db, _job_id = await _populated(tmp_path)
    _store_settings(db, _LEGACY)
    await migrate(db, _REV)
    first = _grocy_rows(db)
    step = _step_module().migrate_grocy_label_settings  # type: ignore[attr-defined]
    engine = sa.create_engine(f"sqlite:///{db}")
    with engine.begin() as bind:
        step(bind)
        step(bind)
    assert _grocy_rows(db) == first  # twice more: nothing changed
    with sqlite3.connect(db) as con:  # a user edit survives a re-run
        con.execute("DELETE FROM print_rules WHERE integration = 'grocy' AND position > 0")
        con.commit()
    edited = _grocy_rows(db)
    with engine.begin() as bind:
        step(bind)
    assert _grocy_rows(db) == edited
    engine.dispose()


async def test_the_frozen_copy_and_the_application_plan_agree(tmp_path: Path) -> None:
    from app.inbox.legacy_grocy import plan

    db, _job_id = await _populated(tmp_path)
    _store_settings(db, _LEGACY)
    await migrate(db, _REV)
    defaults, rules = _grocy_rows(db)
    got = plan(_LEGACY.get)
    assert got is not None
    assert json.loads(str(defaults[0][1])) == got.default.model_dump(mode="json")
    assert [json.loads(str(r[2]))["decisions"][0] for r in rules] == [
        d.model_dump(mode="json") for _, d in got.rules
    ]
