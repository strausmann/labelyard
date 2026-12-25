# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration 20261216k1 (P5b, D80): the Kept label keys become style, direction and Classic.

An update must change no printed label: an install with any trace of the Kept integration moves to
style ``classic`` with the stored content type, preset and direction; a fresh install gets no row.
The rendering of a migrated install: ``tests/unit/integrations/test_kept_label_defaults``.
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

import pytest

from tests.helpers.db_1_7_1 import ALEMBIC_INI, build_db_1_7_1, migrate

_REV = "20261216k1"
_PREV = "20261213i4"
_NOW = "2026-12-16 10:00:00"
_P = "integrations.kept.label."
_KINDS = ("container", "place", "thing")


def _rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    with sqlite3.connect(db) as con:
        return [tuple(r) for r in con.execute(sql).fetchall()]


def _settings(db: Path) -> dict[str, Any]:
    return {
        str(k): json.loads(str(v))
        for k, v in _rows(db, "SELECT key, value_json FROM app_settings ORDER BY key")
    }


def _kept_label(db: Path) -> dict[str, Any]:
    return {k: v for k, v in _settings(db).items() if k.startswith(_P)}


def _store(db: Path, values: dict[str, object]) -> None:
    with sqlite3.connect(db) as con:
        for key, value in values.items():
            con.execute(
                "INSERT INTO app_settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value), _NOW),
            )
        con.commit()


def _layout(content_type: str) -> dict[str, str]:
    return {"kind": "content_type", "content_type": content_type}


def _decision(layout: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "target": "print_now",
        "printer": None,
        "sheet_type": None,
        "layout": layout,
        "cut": "printer_default",
        "copies": 1,
    }


def _decision_of(layout: dict[str, Any] | None, target: str) -> dict[str, Any]:
    return {**_decision(layout), "target": target}


def _insert_rule(
    db: Path, integration: str, layouts: list[dict[str, Any] | None], position: int = 0
) -> str:
    rule_id = uuid.uuid4().hex
    outcome = {"kind": "print", "decisions": [_decision(x) for x in layouts]}
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO print_rules (id, integration, position, enabled, conditions, outcome,"
            " source, version, created_at, updated_at) VALUES (?, ?, ?, 1, '[]', ?, 'user', 1,"
            " ?, ?)",
            (rule_id, integration, position, json.dumps(outcome), _NOW, _NOW),
        )
        con.commit()
    return rule_id


def _insert_default(db: Path, integration: str, layout: dict[str, Any] | None) -> None:
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO integration_print_defaults (integration, decision, version, updated_at)"
            " VALUES (?, ?, 1, ?)",
            (integration, json.dumps(_decision(layout)), _NOW),
        )
        con.commit()


def _insert_line(db: Path, source_app: str, layout: dict[str, Any]) -> str:
    line_id = uuid.uuid4().hex
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO inbox_items (id, kind, source_app, item_ref, refreshable, layout,"
            " snapshot, snapshot_at, snapshot_complete, snapshot_hash, copies, cut, version,"
            " origin, created_at, updated_at, expires_at) VALUES (?, 'label', ?, 'K7D2QX', 0,"
            " ?, '{}', ?, 1, 'h', 1, 'printer_default', 1, 'webhook', ?, ?, ?)",
            (line_id, source_app, json.dumps(layout), _NOW, _NOW, _NOW, "2027-01-01 00:00:00"),
        )
        con.commit()
    return line_id


async def _fresh(tmp_path: Path) -> Path:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _PREV)
    return db


def _rule_layouts(db: Path, integration: str = "kept") -> list[Any]:
    out: list[Any] = []
    for (outcome,) in _rows(
        db, f"SELECT outcome FROM print_rules WHERE integration = '{integration}'"
    ):
        out += [d["layout"] for d in json.loads(str(outcome))["decisions"]]
    return out


def _default_layout(db: Path, integration: str = "kept") -> Any:
    rows = _rows(
        db,
        f"SELECT decision FROM integration_print_defaults WHERE integration = '{integration}'",
    )
    return json.loads(str(rows[0][0]))["layout"]


_CLASSIC_DEFAULTS = {
    "style": "classic",
    "classic_content_type": "qr_three_lines",
    "classic_layout_preset": "compact",
    "orientation": "across",
}


async def test_a_configured_install_gets_classic_rows_for_every_kind_with_the_rc2_defaults(
    tmp_path: Path,
) -> None:
    db = await _fresh(tmp_path)
    _store(db, {"integrations.kept.web_url": "https://hub.example.invalid"})
    await migrate(db, _REV)
    assert _kept_label(db) == {
        f"{_P}{kind}.{field}": value
        for kind in _KINDS
        for field, value in _CLASSIC_DEFAULTS.items()
    }


@pytest.mark.parametrize(
    "trace",
    [
        "integrations_key",
        "webhook_key",
        "kept_rule",
        "kept_default",
        "kept_inbox_line",
    ],
)
async def test_any_kept_trace_marks_the_install_as_configured(tmp_path: Path, trace: str) -> None:
    db = await _fresh(tmp_path)
    if trace == "integrations_key":
        _store(db, {"integrations.kept.url": "https://kept.example.invalid"})
    elif trace == "webhook_key":
        _store(db, {"webhooks.kept_label.enabled": True})
    elif trace == "kept_rule":
        _insert_rule(db, "kept", [None])
    elif trace == "kept_default":
        _insert_default(db, "kept", _layout("qr_two_lines"))
    else:
        _insert_line(db, "kept", _layout("qr_two_lines"))
    await migrate(db, _REV)
    assert {k for k in _kept_label(db) if k.endswith(".style")} == {
        f"{_P}{kind}.style" for kind in _KINDS
    }


@pytest.mark.parametrize(
    "trace", ["grocy_rule", "grocy_default", "grocy_line", "grocy_key", "none"]
)
async def test_a_row_of_another_source_does_not_mark_the_install_as_configured(
    tmp_path: Path, trace: str
) -> None:
    db = await _fresh(tmp_path)
    if trace == "grocy_rule":
        _insert_rule(db, "grocy", [_layout("qr_two_lines")])
    elif trace == "grocy_default":
        _insert_default(db, "grocy", _layout("qr_two_lines"))
    elif trace == "grocy_line":
        _insert_line(db, "grocy", _layout("qr_two_lines"))
    elif trace == "grocy_key":
        _store(db, {"integrations.grocy.url": "https://grocy.example.invalid"})
    await migrate(db, _REV)
    assert _kept_label(db) == {}


async def test_a_fresh_install_without_any_kept_trace_gets_no_rows_and_defaults_to_style_kept(
    tmp_path: Path,
) -> None:
    from app.settings_store.registry import SETTINGS, kept_label_key

    db = await _fresh(tmp_path)
    before = _settings(db)
    await migrate(db, _REV)
    assert _settings(db) == before
    for kind in _KINDS:
        assert SETTINGS[kept_label_key(kind, "style")].default == "kept"
        assert SETTINGS[kept_label_key(kind, "orientation")].default == "auto"


_RC2_PRESET = {
    "kind": "kept_style",
    "style": "classic",
    "classic": {"content_type": "qr_three_lines"},
}


def _default_row(db: Path) -> list[tuple[object, ...]]:
    return _rows(
        db,
        "SELECT decision, version FROM integration_print_defaults WHERE integration = 'kept'",
    )


async def test_a_configured_install_without_a_kept_default_gets_the_rc2_preset_stored_as_classic(
    tmp_path: Path,
) -> None:
    """rc.2 printed ``qr_three_lines`` for a delivery that matched no rule; the P5b preset names
    no layout, so the effective rc.2 default is stored (whole-branch review I1)."""
    db = await _fresh(tmp_path)
    _store(db, {"integrations.kept.web_url": "https://hub.example.invalid"})
    await migrate(db, _REV)
    ((decision, version),) = _default_row(db)
    assert json.loads(str(decision)) == _decision_of(_RC2_PRESET, target="inbox")
    assert version == 1


async def test_a_default_row_that_only_carries_the_version_gets_the_decision_and_keeps_it(
    tmp_path: Path,
) -> None:
    db = await _fresh(tmp_path)
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO integration_print_defaults (integration, decision, version, updated_at)"
            " VALUES ('kept', NULL, 7, ?)",
            (_NOW,),
        )
        con.commit()
    await migrate(db, _REV)
    ((decision, version),) = _default_row(db)
    assert json.loads(str(decision)) == _decision_of(_RC2_PRESET, target="inbox")
    assert version == 7


async def test_a_stored_kept_default_is_not_replaced_by_the_preset(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    _insert_default(db, "kept", _layout("qr_one_line"))
    await migrate(db, _REV)
    assert _default_layout(db) == {
        "kind": "kept_style",
        "style": "classic",
        "classic": {"content_type": "qr_one_line"},
    }


async def test_a_fresh_install_and_other_sources_get_no_default_row(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    _store(db, {"integrations.grocy.url": "https://g.example.invalid"})
    await migrate(db, _REV)
    assert _rows(db, "SELECT integration FROM integration_print_defaults") == []


async def test_a_stored_content_type_becomes_style_classic_and_keeps_the_content_type(
    tmp_path: Path,
) -> None:
    db = await _fresh(tmp_path)
    _store(
        db,
        {
            f"{_P}container.content_type": "qr_two_lines",
            f"{_P}place.content_type": "qr_only",
            f"{_P}thing.content_type": "qr_one_line",
        },
    )
    await migrate(db, _REV)
    stored = _kept_label(db)
    assert [stored[f"{_P}{k}.style"] for k in _KINDS] == ["classic"] * 3
    assert [stored[f"{_P}{k}.classic_content_type"] for k in _KINDS] == [
        "qr_two_lines",
        "qr_only",
        "qr_one_line",
    ]
    assert not [k for k in stored if k.endswith(".content_type")]


async def test_a_stored_layout_preset_becomes_classic_layout_preset(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    _store(db, {f"{_P}container.layout_preset": "small_qr", f"{_P}thing.layout_preset": "standard"})
    await migrate(db, _REV)
    stored = _kept_label(db)
    assert stored[f"{_P}container.classic_layout_preset"] == "small_qr"
    assert stored[f"{_P}place.classic_layout_preset"] == "compact"
    assert stored[f"{_P}thing.classic_layout_preset"] == "standard"
    assert not [k for k in stored if k.endswith(".layout_preset")]


async def test_a_stored_orientation_is_kept(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    _store(db, {f"{_P}container.orientation": "along", f"{_P}place.orientation": "across"})
    await migrate(db, _REV)
    stored = _kept_label(db)
    assert [stored[f"{_P}{k}.orientation"] for k in _KINDS] == ["along", "across", "across"]


async def test_copies_and_unrelated_rows_are_untouched(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    _store(db, {f"{_P}container.copies": 4, "integrations.grocy.url": "https://g.example.invalid"})
    before = _settings(db)
    await migrate(db, _REV)
    after = _settings(db)
    assert after[f"{_P}container.copies"] == 4
    assert after["integrations.grocy.url"] == before["integrations.grocy.url"]


async def test_kept_rules_and_the_kept_default_with_a_content_type_layout_become_classic(
    tmp_path: Path,
) -> None:
    db = await _fresh(tmp_path)
    _insert_rule(db, "kept", [_layout("qr_two_lines"), None, _layout("qr_only")])
    _insert_default(db, "kept", _layout("qr_one_line"))
    await migrate(db, _REV)
    assert _rule_layouts(db) == [
        {"kind": "kept_style", "style": "classic", "classic": {"content_type": "qr_two_lines"}},
        None,
        {"kind": "kept_style", "style": "classic", "classic": {"content_type": "qr_only"}},
    ]
    assert _default_layout(db) == {
        "kind": "kept_style",
        "style": "classic",
        "classic": {"content_type": "qr_one_line"},
    }


async def test_rules_of_other_sources_are_untouched(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    _insert_rule(db, "kept", [_layout("qr_two_lines")])
    _insert_rule(db, "grocy", [_layout("qr_two_lines")])
    _insert_default(db, "grocy", _layout("qr_two_lines"))
    await migrate(db, _REV)
    assert _rule_layouts(db, "grocy") == [_layout("qr_two_lines")]
    assert _default_layout(db, "grocy") == _layout("qr_two_lines")


async def test_parked_lines_keep_their_layout_and_fields(tmp_path: Path) -> None:
    db = await _fresh(tmp_path)
    kept = _insert_line(db, "kept", _layout("qr_two_lines"))
    other = _insert_line(db, "grocy", _layout("qr_one_line"))
    before = _rows(db, "SELECT id, layout, snapshot, version, copies FROM inbox_items ORDER BY id")
    await migrate(db, _REV)
    assert (
        _rows(db, "SELECT id, layout, snapshot, version, copies FROM inbox_items ORDER BY id")
        == before
    )
    assert {str(r[0]) for r in before} == {kept, other}


async def test_downgrade_restores_content_type_and_preset_from_the_classic_keys(
    tmp_path: Path,
) -> None:
    db = await _fresh(tmp_path)
    _store(
        db,
        {
            f"{_P}container.content_type": "qr_two_lines",
            f"{_P}container.layout_preset": "small_qr",
            f"{_P}container.orientation": "along",
        },
    )
    _insert_rule(db, "kept", [_layout("qr_two_lines")])
    _insert_default(db, "kept", _layout("qr_one_line"))
    await migrate(db, _REV)
    # A style chosen after the update has no rc.2 form: it goes back to the rc.2 default type.
    _insert_rule(db, "kept", [{"kind": "kept_style", "style": "tower"}], position=1)
    with sqlite3.connect(db) as con:
        con.execute(
            "UPDATE app_settings SET value_json = '\"auto\"' WHERE key = ?",
            (f"{_P}place.orientation",),
        )
        con.commit()
    await migrate(db, f"-{_PREV}")
    stored = _kept_label(db)
    assert stored[f"{_P}container.content_type"] == "qr_two_lines"
    assert stored[f"{_P}container.layout_preset"] == "small_qr"
    assert stored[f"{_P}container.orientation"] == "along"
    assert f"{_P}place.orientation" not in stored  # ``auto`` is unknown to rc.2
    assert not [k for k in stored if k.endswith((".style", ".classic_content_type"))]
    assert _rule_layouts(db) == [_layout("qr_two_lines"), _layout("qr_three_lines")]
    assert _default_layout(db) == _layout("qr_one_line")


def _frozen() -> Any:
    path = next(ALEMBIC_INI.parent.joinpath("alembic", "versions").glob(f"*-{_REV}_*.py"))
    spec = importlib.util.spec_from_file_location("kept_label_style_migration", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_equals_the_table_in_the_spec() -> None:
    m = _frozen()
    # content_type -> style classic + the type; layout_preset -> classic_layout_preset;
    # orientation across/along kept; nothing stored -> the rc.2 defaults (spec 9.2).
    stored = {
        f"{_P}thing.content_type": "qr_one_line",
        f"{_P}thing.layout_preset": "standard",
        f"{_P}thing.orientation": "along",
        f"{_P}place.orientation": "auto",  # not an rc.2 value: the rc.2 default
        f"{_P}container.content_type": "bogus",  # not a choice: the default
    }
    rows = m.classic_rows(stored)
    live = {k: v for k, v in rows.items() if v is not None}
    assert live == {
        f"{_P}container.style": "classic",
        f"{_P}container.classic_content_type": "qr_three_lines",
        f"{_P}container.classic_layout_preset": "compact",
        f"{_P}container.orientation": "across",
        f"{_P}place.style": "classic",
        f"{_P}place.classic_content_type": "qr_three_lines",
        f"{_P}place.classic_layout_preset": "compact",
        f"{_P}place.orientation": "across",
        f"{_P}thing.style": "classic",
        f"{_P}thing.classic_content_type": "qr_one_line",
        f"{_P}thing.classic_layout_preset": "standard",
        f"{_P}thing.orientation": "along",
    }
    assert {k for k, v in rows.items() if v is None} == {
        f"{_P}{kind}.{old}" for kind in _KINDS for old in ("content_type", "layout_preset")
    }
    assert m.classic_layout(_layout("qr_two_lines")) == {
        "kind": "kept_style",
        "style": "classic",
        "classic": {"content_type": "qr_two_lines"},
    }
    assert m.classic_layout(None) is None
    assert m.content_type_layout(m.classic_layout(_layout("qr_only"))) == _layout("qr_only")


def test_the_migration_and_the_app_agree_on_the_words() -> None:
    """The frozen copy may not import the app, so a test pins its words to the app's."""
    from app.settings_store.registry import (
        KEPT_LABEL_CONTENT_TYPES,
        KEPT_LABEL_KINDS,
        KEPT_LABEL_PRESETS,
        KEPT_LABEL_STYLES,
        SETTINGS,
        kept_label_key,
    )

    m = _frozen()
    assert set(m._KINDS) == set(KEPT_LABEL_KINDS)
    assert set(m._CONTENT_TYPES) == set(KEPT_LABEL_CONTENT_TYPES)
    assert set(m._PRESETS) == set(KEPT_LABEL_PRESETS)
    assert "classic" in KEPT_LABEL_STYLES
    for kind in KEPT_LABEL_KINDS:
        assert (
            SETTINGS[kept_label_key(kind, "classic_content_type")].default
            == m._DEFAULT_CONTENT_TYPE
        )
        assert SETTINGS[kept_label_key(kind, "classic_layout_preset")].default == m._DEFAULT_PRESET
        for key in m.classic_rows({}):
            if m.classic_rows({})[key] is not None:
                assert key in SETTINGS


def test_classic_rows_is_idempotent_on_migrated_rows() -> None:
    """Re-running the mapping on rows it already wrote keeps the Classic values (a re-run after
    a manual stamp must not reset them to the defaults)."""
    m = _frozen()
    stored = {
        f"{_P}container.content_type": "qr_two_lines",
        f"{_P}container.layout_preset": "small_qr",
        f"{_P}container.orientation": "along",
        f"{_P}thing.content_type": "qr_one_line",
    }
    first = {k: v for k, v in m.classic_rows(stored).items() if v is not None}
    second = {k: v for k, v in m.classic_rows(first).items() if v is not None}
    assert second == first
    assert first[f"{_P}container.classic_content_type"] == "qr_two_lines"
    assert first[f"{_P}container.classic_layout_preset"] == "small_qr"
    assert second[f"{_P}thing.classic_content_type"] == "qr_one_line"


async def test_downgrade_turns_the_kept_style_layouts_of_parked_lines_into_rc2_layouts(
    tmp_path: Path,
) -> None:
    """rc.2 reads ``layout["content_type"]`` of every Kept line; a ``kept_style`` line left in
    place would answer 422 on every print until someone changed it (whole-branch review M4)."""
    db = await _fresh(tmp_path)
    _store(db, {"integrations.kept.web_url": "https://hub.example.invalid"})
    await migrate(db, _REV)
    classic = _insert_line(
        db,
        "kept",
        {"kind": "kept_style", "style": "classic", "classic": {"content_type": "qr_one_line"}},
    )
    tower = _insert_line(db, "kept", {"kind": "kept_style", "style": "tower"})
    old = _insert_line(db, "kept", _layout("qr_only"))
    other = _insert_line(db, "grocy", _layout("qr_two_lines"))
    await migrate(db, f"-{_PREV}")

    def layout_of(line: str) -> Any:
        ((value,),) = _rows(db, f"SELECT layout FROM inbox_items WHERE id = '{line}'")
        return json.loads(str(value))

    assert layout_of(classic) == _layout("qr_one_line")
    assert layout_of(tower) == _layout("qr_three_lines")  # a style rc.2 does not know
    assert layout_of(old) == _layout("qr_only")
    assert layout_of(other) == _layout("qr_two_lines")
