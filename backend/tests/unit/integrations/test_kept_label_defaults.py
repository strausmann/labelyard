# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The per-kind Kept label settings: style, direction and the Classic values (1.9.0 P5b, D80).

A migrated install prints the rc.2 label: the rows the migration writes are read back through
``kept_defaults_of`` and drawn, and the picture is compared with the hand-written rc.2 inputs of
the Classic tests (``test_classic``), never with the helpers under test.
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from app.inbox.layouts import generic_content_type_of, validate_layout
from app.integrations.kept.label import (
    KeptDefaults,
    apply_kept_layout,
    decision_content_type,
    kept_defaults_of,
    label_defaults_for,
)
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_layout import LabelOrientation
from app.settings_store.registry import (
    KEPT_LABEL_CONTENT_TYPES,
    KEPT_LABEL_KINDS,
    KEPT_LABEL_ORIENTATIONS,
    KEPT_LABEL_PRESETS,
    KEPT_LABEL_STYLES,
    SETTINGS,
    kept_label_key,
)

from tests.helpers.db_1_7_1 import ALEMBIC_INI, build_db_1_7_1, migrate
from tests.unit.services.kept_label.conftest import facts
from tests.unit.services.kept_label.test_classic import ITEMS, classic_image, expected

_THREE_LINES = ("Cable box", "Acme CB-14", "Kept K7D-2QX")


class _Store:
    """A settings store over stored rows; a key without a row reads its registry default."""

    def __init__(self, stored: dict[str, Any]) -> None:
        self._stored = stored

    def get(self, key: str) -> Any:
        return self._stored.get(key, SETTINGS[key].default)


def _key(kind: str, field: str) -> str:
    return kept_label_key(kind, field)


def test_fresh_defaults_are_kept_and_auto_with_rc2_classic_keys() -> None:
    for kind in KEPT_LABEL_KINDS:
        assert SETTINGS[_key(kind, "style")].default == "kept"
        assert SETTINGS[_key(kind, "orientation")].default == "auto"
        assert SETTINGS[_key(kind, "classic_content_type")].default == "qr_three_lines"
        assert SETTINGS[_key(kind, "classic_layout_preset")].default == "compact"
        assert SETTINGS[_key(kind, "copies")].default == (2 if kind == "container" else 1)
    assert SETTINGS[_key("thing", "style")].choices == KEPT_LABEL_STYLES
    assert SETTINGS[_key("thing", "orientation")].choices == KEPT_LABEL_ORIENTATIONS
    assert KEPT_LABEL_ORIENTATIONS == ("auto", "across", "along")


def test_the_registry_styles_are_the_schema_styles() -> None:
    assert tuple(style.value for style in KeptStyle) == KEPT_LABEL_STYLES


def test_the_old_keys_are_renamed_to_the_classic_keys() -> None:
    for kind in KEPT_LABEL_KINDS:
        assert _key(kind, "content_type") not in SETTINGS
        assert _key(kind, "layout_preset") not in SETTINGS
        assert SETTINGS[_key(kind, "classic_content_type")].choices == KEPT_LABEL_CONTENT_TYPES
        assert SETTINGS[_key(kind, "classic_layout_preset")].choices == KEPT_LABEL_PRESETS


def test_an_unknown_style_is_refused_422() -> None:
    from app.settings_store.store import InvalidSettingValueError, _validate

    definition = SETTINGS[_key("thing", "style")]
    for good in KEPT_LABEL_STYLES:
        assert _validate(definition, good) == good
    with pytest.raises(InvalidSettingValueError):
        _validate(definition, "poster")
    with pytest.raises(InvalidSettingValueError):
        _validate(SETTINGS[_key("thing", "orientation")], "diagonal")


def test_kept_defaults_of_carries_style_orientation_and_classic() -> None:
    store = _Store(
        {
            _key("container", "style"): "tower",
            _key("container", "orientation"): "along",
            _key("container", "classic_content_type"): "qr_two_lines",
            _key("container", "classic_layout_preset"): "standard",
        }
    )
    defaults = kept_defaults_of(store, "container")
    assert defaults.style is KeptStyle.TOWER
    assert defaults.orientation is LabelOrientation.ALONG
    assert defaults.classic.content_type == "qr_two_lines"
    assert defaults.classic.layout_preset == "standard"
    # ``auto`` is no direction; a kind without rows has the fresh defaults.
    fresh = kept_defaults_of(store, "thing")
    assert (fresh.style, fresh.orientation) == (KeptStyle.KEPT, None)
    assert (fresh.classic.content_type, fresh.classic.layout_preset) == (
        "qr_three_lines",
        "compact",
    )
    assert kept_defaults_of(None, "place") == fresh


def test_label_defaults_carry_the_style_the_orientation_and_the_classic_values() -> None:
    store = _Store(
        {
            _key("container", "style"): "classic",
            _key("container", "orientation"): "auto",
            _key("container", "classic_content_type"): "qr_two_lines",
            _key("container", "classic_layout_preset"): "small_qr",
        }
    )
    defaults = label_defaults_for(store, "container", _THREE_LINES, has_facts=True)
    assert defaults.style == "classic"
    assert defaults.orientation == "auto"
    assert (defaults.classic_content_type, defaults.classic_layout_preset) == (
        "qr_two_lines",
        "small_qr",
    )
    assert defaults.copies == 2 and defaults.kind == "container"
    dumped = defaults.model_dump()
    assert "content_type" not in dumped and "layout_preset" not in dumped


def test_the_classic_content_type_is_fitted_to_the_lines_the_item_has() -> None:
    two_lines = ("Cable box", "Kept K7D-2QX", "")
    defaults = label_defaults_for(None, "container", two_lines, has_facts=True)
    assert defaults.classic_content_type == "qr_two_lines"
    asked_fewer = _Store({_key("container", "classic_content_type"): "qr_one_line"})
    assert label_defaults_for(
        asked_fewer, "container", _THREE_LINES, has_facts=True
    ).classic_content_type == ("qr_one_line")


def test_a_migrated_layout_prints_through_its_classic_content_type() -> None:
    defaults = label_defaults_for(None, "container", _THREE_LINES, has_facts=True)
    classic = validate_layout(
        {"kind": "kept_style", "style": "classic", "classic": {"content_type": "qr_two_lines"}}
    )
    assert decision_content_type(classic, _THREE_LINES, defaults) == "qr_two_lines"
    assert generic_content_type_of(classic) is ContentType.QR_TWO_LINES
    # A P5a layout still wins as it did; any other style or no layout uses the kind's value.
    legacy = {"kind": "content_type", "content_type": "qr_only"}
    assert decision_content_type(legacy, _THREE_LINES, defaults) == "qr_only"
    tower = validate_layout({"kind": "kept_style", "style": "tower"})
    assert decision_content_type(tower, _THREE_LINES, defaults) == "qr_three_lines"
    assert decision_content_type(None, _THREE_LINES, defaults) == "qr_three_lines"


def test_a_kept_style_layout_is_validated() -> None:
    from app.inbox.layouts import InvalidLayoutError

    assert validate_layout({"kind": "kept_style", "style": "kept"}) == {
        "kind": "kept_style",
        "style": "kept",
    }
    assert validate_layout({"kind": "kept_style", "style": "tower", "orientation": "along"}) == {
        "kind": "kept_style",
        "style": "tower",
        "orientation": "along",
    }
    for bad in (
        {"kind": "kept_style"},
        {"kind": "kept_style", "style": "poster"},
        {"kind": "kept_style", "style": "tower", "orientation": "diagonal"},
        {"kind": "kept_style", "style": "tower", "classic": {"content_type": "qr_only"}},
        {"kind": "kept_style", "style": "classic", "classic": {"content_type": "qr_all"}},
        {"kind": "kept_style", "style": "classic", "classic": {"content_type": "qr_only", "x": 1}},
        {"kind": "kept_style", "style": "classic", "extra": 1},
    ):
        with pytest.raises(InvalidLayoutError):
            validate_layout(bad)


# --- a migrated install prints the rc.2 label -----------------------------------------------------

_MIGRATION = next(ALEMBIC_INI.parent.joinpath("alembic", "versions").glob("*-20261216k1_*.py"))


def _stored_after_migration(db: Path) -> dict[str, Any]:
    with sqlite3.connect(db) as con:
        rows = con.execute("SELECT key, value_json FROM app_settings").fetchall()
    return {str(k): json.loads(str(v)) for k, v in rows}


async def _migrated_db(tmp_path: Path, stored: dict[str, Any]) -> Path:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, "20261213i4")
    with sqlite3.connect(db) as con:
        for key, value in {
            "integrations.kept.web_url": "https://hub.example.invalid",
            **stored,
        }.items():
            con.execute(
                "INSERT INTO app_settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value), "2026-12-16 10:00:00"),
            )
        con.commit()
    await migrate(db, "20261216k1")
    return db


async def _migrated(tmp_path: Path, stored: dict[str, Any]) -> _Store:
    return _Store(_stored_after_migration(await _migrated_db(tmp_path, stored)))


@pytest.mark.parametrize(
    ("stored", "wanted", "orientation", "preset"),
    [
        ({}, "qr_three_lines", None, None),
        (
            {"content_type": "qr_two_lines", "layout_preset": "small_qr", "orientation": "along"},
            "qr_two_lines",
            LabelOrientation.ALONG,
            "small_qr",
        ),
        (
            {"orientation": "across", "layout_preset": "standard"},
            "qr_three_lines",
            LabelOrientation.ACROSS,
            "standard",
        ),
    ],
    ids=["nothing_stored", "two_lines_small_qr_along", "across_standard"],
)
@pytest.mark.parametrize("item", ["container", "place", "thing"])
async def test_a_migrated_install_prints_the_rc2_label_through_kept_defaults_of(
    tmp_path: Path,
    item: str,
    stored: dict[str, str],
    wanted: str,
    orientation: LabelOrientation | None,
    preset: str | None,
) -> None:
    rows = {_key(item, field): value for field, value in stored.items()}
    store = await _migrated(tmp_path, rows)
    defaults = kept_defaults_of(store, item)  # type: ignore[arg-type]
    assert defaults.style is KeptStyle.CLASSIC
    kept = apply_kept_layout(facts(**ITEMS[item].changes), None, defaults)
    drawn = classic_image(62, kept)
    # ``expected`` is rc.2 from hand-written lines; rc.2 stored ``across`` for "nothing", which
    # draws like no direction on a QL roll (the across layout).
    want = expected(62, item, wanted, orientation, preset)
    assert drawn.size == want.size
    assert drawn.tobytes() == want.tobytes()


def test_the_defaults_value_object_is_the_stub_free_shape() -> None:
    assert KeptDefaults(KeptStyle.KEPT, None).classic.content_type == "qr_three_lines"
    assert importlib.util.spec_from_file_location("m", _MIGRATION) is not None


# --- a migrated rule still prints the rc.2 label at this commit -----------------------------------


async def test_a_migrated_rule_still_prints_the_rc2_label_at_this_commit(tmp_path: Path) -> None:
    """A P5a rule and default, migrated, are read by every reader this commit touches: no
    KeyError, no 422, and the label is the frozen rc.2 one."""
    from uuid import uuid4

    from app.inbox.claims import ClaimedLine
    from app.inbox.resolve import ResolvedLine, _line_needs_address
    from app.inbox.rule_tester import _layout_offered, _words
    from app.inbox.rules import Decision, PrintOutcome, ResolvedDecision
    from app.inbox.sheet_plan import expand_lines
    from app.inbox.sources import RULE_SOURCES
    from app.schemas.label_data import LabelData
    from app.schemas.label_layout import QlLayoutPreset
    from app.services.layout_engine import LayoutEngine

    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, "20261213i4")
    p5a = {"kind": "content_type", "content_type": "qr_two_lines"}

    def decision(layout: dict[str, str]) -> dict[str, Any]:
        return {
            "target": "print_now",
            "printer": None,
            "sheet_type": None,
            "layout": layout,
            "cut": "printer_default",
            "copies": 1,
        }

    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO print_rules (id, integration, position, enabled, conditions, outcome,"
            " source, version, created_at, updated_at) VALUES ('a1', 'kept', 0, 1, '[]', ?,"
            " 'user', 1, '2026-12-16 10:00:00', '2026-12-16 10:00:00')",
            (json.dumps({"kind": "print", "decisions": [decision(p5a)]}),),
        )
        con.execute(
            "INSERT INTO integration_print_defaults (integration, decision, version, updated_at)"
            " VALUES ('kept', ?, 1, '2026-12-16 10:00:00')",
            (json.dumps(decision(p5a)),),
        )
        con.commit()
    await migrate(db, "20261216k1")
    with sqlite3.connect(db) as con:
        outcome = json.loads(str(con.execute("SELECT outcome FROM print_rules").fetchone()[0]))
        stored_default = json.loads(
            str(con.execute("SELECT decision FROM integration_print_defaults").fetchone()[0])
        )
    migrated = {
        "kind": "kept_style",
        "style": "classic",
        "classic": {"content_type": "qr_two_lines"},
    }
    # Both pass the same validation a rule written through the API does (no 422).
    assert PrintOutcome.model_validate(outcome).decisions[0].layout == migrated
    assert Decision.model_validate(stored_default).layout == migrated

    lines = ("Cable box", "Acme CB-14", "Kept K7D-2QX")
    defaults = label_defaults_for(None, "container", lines, has_facts=True)
    resolved = ResolvedDecision("print_now", "tape-1", None, migrated, "printer_default", 1)
    kept_type = ContentType(decision_content_type(migrated, lines, defaults))
    assert kept_type is ContentType.QR_TWO_LINES  # an item without facts: its generic label
    assert decision_content_type(migrated, lines, defaults) == "qr_two_lines"

    # The rule tester offers it and words it; the sheet plan and the address check read it.
    assert _layout_offered(RULE_SOURCES["kept"], migrated)
    assert not _layout_offered(RULE_SOURCES["grocy"], migrated)
    assert "layout qr_two_lines" in _words(resolved, None)
    line = ClaimedLine(
        id=uuid4(),
        version=1,
        kind="label",
        source_app="kept",
        item_ref="K7D2QX",
        layout=migrated,
        copies=1,
        snapshot={"title": "Cable box"},
        refreshable=False,
        snapshot_complete=True,
        image_id=None,
        medium_key=None,
    )
    label = LabelData(source_app="kept", title="Cable box", primary_id="Cable box")
    (item,) = expand_lines([ResolvedLine(line, label, "stored")])
    assert item.content_type is ContentType.QR_TWO_LINES
    assert _line_needs_address(line, label) is True

    # The label: the kind's Classic preset and no direction, byte for byte the frozen rc.2 image.
    drawn = LayoutEngine().render(
        62,
        kept_type,
        LabelData(
            source_app="kept",
            qr_payload="https://kept.example.invalid/l/K7D2QX",
            primary_id="Cable box",
            title="Acme CB-14",
            secondary=("Kept K7D-2QX",),
        ),
        orientation=None,
        preset=QlLayoutPreset(defaults.classic_layout_preset),
    )
    want = expected(62, "container", "qr_two_lines", None, "compact")
    assert drawn.tobytes() == want.tobytes()


# --- a thing prints the rc.2 wording ``In <last step>`` on the generic bridge ---------------------


@pytest.mark.parametrize("wanted", ["qr_three_lines", "qr_two_lines"])
@pytest.mark.parametrize("install", ["settings", "webhook_only"])
async def test_a_migrated_thing_prints_the_rc2_label_through_the_production_line_builder(
    tmp_path: Path, wanted: str, install: str
) -> None:
    """The webhook and the lookup build the generic lines; for a Classic thing line 2 is
    ``In <last step>`` as in rc.2, not the full path (I1 of the Task 12 review)."""
    from app.integrations.kept.label import label_from_payload
    from app.schemas.kept_label import KeptLabelPayload
    from app.schemas.label_data import LabelData
    from app.schemas.label_layout import QlLayoutPreset
    from app.services.layout_engine import LayoutEngine

    from tests.unit.integrations.test_kept_label_payload import body
    from tests.unit.services.kept_label import rc2_reference as rc2

    stored: dict[str, Any] = (
        {_key("thing", "content_type"): wanted} if install == "settings" else {}
    )
    if install == "webhook_only":
        stored["webhooks.kept_label.enabled"] = True
    store = await _migrated(tmp_path, stored)
    payload = KeptLabelPayload.model_validate(body(kind="thing"))  # path Home / Garage / Shelf 2
    label, lines = label_from_payload(payload, store=store)
    assert lines[1] == "In Shelf 2"
    defaults = label_defaults_for(store, "thing", lines, has_facts=True)
    content_type = decision_content_type(None, lines, defaults)
    assert content_type == (wanted if install == "settings" else "qr_three_lines")
    drawn = LayoutEngine().render(
        62,
        ContentType(content_type),
        LabelData(source_app="kept", **label.model_dump(exclude={"kept"})),
        orientation=None,
        preset=QlLayoutPreset(defaults.classic_layout_preset),
    )
    want = rc2.rc2_label(
        62,
        "thing",
        name="Cordless drill",
        place_path=("Garage", "Shelf 2"),
        code="K7D2QX",
        qr=str(label.qr_payload),
        wanted=content_type,
        preset=QlLayoutPreset(defaults.classic_layout_preset),
    )
    assert drawn.tobytes() == want.tobytes()


@pytest.mark.parametrize("wanted", ["qr_one_line", "qr_two_lines", "qr_only", "qr_three_lines"])
async def test_an_unmatched_delivery_of_a_migrated_install_prints_the_rc2_preset_label(
    tmp_path: Path, wanted: str
) -> None:
    """rc.2's preset default was ``qr_three_lines`` whatever the kind's content type said. An
    install without a stored Kept default must print that after the update (I1 of the
    whole-branch review): the migration stores it as Classic, because the P5b preset names no
    layout and would print the kind's type instead."""
    from app.integrations.kept.label import label_from_payload, print_form
    from app.schemas.kept_label import KeptLabelPayload
    from app.schemas.label_data import LabelData
    from app.schemas.label_layout import QlLayoutPreset
    from app.services.layout_engine import LayoutEngine

    from tests.unit.integrations.test_kept_label_payload import body
    from tests.unit.services.kept_label import rc2_reference as rc2

    db = await _migrated_db(tmp_path, {_key("thing", "content_type"): wanted})
    store = _Store(_stored_after_migration(db))
    with sqlite3.connect(db) as con:
        row = con.execute(
            "SELECT decision FROM integration_print_defaults WHERE integration = 'kept'"
        ).fetchone()
    assert row is not None
    layout = validate_layout(json.loads(row[0])["layout"])  # what the unmatched delivery gets
    payload = KeptLabelPayload.model_validate(body(kind="thing"))
    label, lines = label_from_payload(payload, store=store)
    form, printed = print_form(layout, label, store)
    defaults = label_defaults_for(store, "thing", lines, has_facts=True)
    content_type = decision_content_type(layout, lines, defaults)
    assert content_type == "qr_three_lines"
    drawn = LayoutEngine().render(
        62,
        form,
        LabelData(source_app="kept", **printed.model_dump()),
        orientation=None,
        preset=QlLayoutPreset(defaults.classic_layout_preset),
    )
    want = rc2.rc2_label(
        62,
        "thing",
        name="Cordless drill",
        place_path=("Garage", "Shelf 2"),
        code="K7D2QX",
        qr=str(label.qr_payload),
        wanted="qr_three_lines",
        preset=QlLayoutPreset(defaults.classic_layout_preset),
    )
    assert drawn.tobytes() == want.tobytes()


async def test_a_thing_of_another_style_keeps_the_full_place_path(tmp_path: Path) -> None:
    from app.integrations.kept.label import label_from_payload
    from app.schemas.kept_label import KeptLabelPayload

    from tests.unit.integrations.test_kept_label_payload import body

    store = _Store({})  # a fresh install: style kept
    payload = KeptLabelPayload.model_validate(body(kind="thing"))
    _label, lines = label_from_payload(payload, store=store)
    assert lines[1] == "Garage \u203a Shelf 2"


# --- the migrated layout keeps the kind's direction (Task 13 review I1) ---------------------------


async def test_a_migrated_rule_on_an_along_kind_keeps_along_except_on_ql_62(tmp_path: Path) -> None:
    """rc.2 rule layouts carried a content type only; the direction came from the kind's setting.
    The migration writes ``kept_style`` layouts without ``orientation``: absent means the kind's
    direction, so an ``along`` container still draws the rc.2 along band."""
    from app.integrations.kept.label import label_from_payload, print_form
    from app.schemas.kept_label import KeptLabelPayload
    from app.schemas.label_data import LabelData
    from app.services.layout_engine import LayoutEngine

    from tests.unit.integrations.test_kept_label_payload import body
    from tests.unit.services.kept_label import rc2_reference as rc2

    store = await _migrated(
        tmp_path,
        {
            _key("container", "orientation"): "along",
            _key("container", "content_type"): "qr_two_lines",
        },
    )
    payload = KeptLabelPayload.model_validate(
        body(
            kind="container",
            name="Cable box",
            details={"brand": "Acme", "model": "CB-14"},
            path=["Home", "Garage"],
        )
    )
    label, _lines = label_from_payload(payload, store=store)
    migrated_rule = {
        "kind": "kept_style",
        "style": "classic",
        "classic": {"content_type": "qr_two_lines"},
    }
    form, printed = print_form(migrated_rule, label, store)
    assert printed.kept is not None and printed.kept.orientation is LabelOrientation.ALONG
    drawn = LayoutEngine().render(62, form, LabelData(source_app="kept", **printed.model_dump()))
    data = LabelData(source_app="kept", **printed.model_dump())

    def reference(tape_mm: int, orientation: LabelOrientation | None) -> Any:
        return rc2.rc2_label(
            tape_mm,
            "container",
            name="Cable box",
            brand="Acme",
            model="CB-14",
            code=payload.short_code,
            qr=str(printed.qr_payload),
            wanted="qr_two_lines",
            orientation=orientation,
        )

    # The 62 mm roll prints across only (ADR 0089); where along means something it stays rc.2.
    assert drawn.tobytes() == reference(62, None).tobytes()
    on_102 = LayoutEngine().render(102, form, data)
    assert on_102.tobytes() == reference(102, LabelOrientation.ALONG).tobytes()
    # An explicit ``auto`` is automatic whatever the kind says.
    _form, auto = print_form({**migrated_rule, "orientation": "auto"}, label, store)
    assert auto.kept is not None and auto.kept.orientation is None
