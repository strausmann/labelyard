# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Grocy label settings as a default plus rules (P3 spec 14.2, Task 14)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import pytest
from app.inbox.legacy_grocy import plan, seed_rules_from_legacy_settings
from app.inbox.rules import (
    Condition,
    PrintOutcome,
    Rule,
    RuleSet,
    evaluate,
    load_rule_set,
    preset_default,
    resolve,
)
from app.inbox.sources import RULE_SOURCES
from app.settings_store.registry import GROCY_LABEL_TYPES, SETTINGS
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from tests.helpers.legacy_grocy_oracle import (
    legacy_content_type,
    resolve_grocy_sheet_type,
    resolve_grocy_target,
)

P = "integrations.grocy.label."


class _Store:
    """Behaves like the settings store for the label keys: the stored value, else the default."""

    def __init__(self, stored: dict[str, Any]) -> None:
        self.stored = stored

    def get(self, key: str) -> Any:
        return self.stored.get(key, SETTINGS[key].default)


_CONFIGS: dict[str, dict[str, Any]] = {
    "enabled_only": {P + "enabled": True},
    "default_target": {P + "enabled": True, P + "printer": "tape-a", P + "sheet_type": "sheet-a"},
    "own_printers": {
        P + "enabled": True,
        P + "printer": "tape-a",
        P + "sheet_type": "sheet-a",
        P + "chore.printer": "page-b",
        P + "battery.printer": "page-c",
        P + "battery.sheet_type": "sheet-c",
        P + "recipe.content_type": "qr_one_line",
    },
    "no_default_printer": {
        P + "enabled": True,
        P + "product.printer": "page-b",
        P + "product.sheet_type": "sheet-b",
        P + "stock_entry.content_type": "qr_only",
    },
    "own_equals_default": {
        P + "enabled": True,
        P + "printer": "tape-a",
        P + "sheet_type": "sheet-a",
        P + "product.printer": "tape-a",
        P + "product.sheet_type": "sheet-a",
    },
    "blanks_and_spaces": {
        P + "enabled": True,
        P + "printer": " tape-a ",
        P + "chore.printer": "   ",
        P + "chore.sheet_type": "ignored-while-inheriting",
        P + "battery.printer": " page-c ",
        P + "battery.sheet_type": " sheet-c ",
        P + "product.content_type": "qr_three_lines",
    },
    # Pins existing behaviour (no counter-run); still guards how empty strings migrate.
    # Free-text keys can be stored empty (the settings form clears them that way); a content type
    # is an enum, so an empty one cannot be stored and has no case here.
    "stored_empty_strings": {
        P + "enabled": True,
        P + "printer": "",
        P + "sheet_type": "",
        P + "chore.printer": "",
        P + "chore.sheet_type": "",
        P + "product.printer": "page-b",
    },
    "sheet_without_printer_of_its_own": {
        P + "enabled": True,
        P + "printer": "page-a",
        P + "sheet_type": "sheet-a",
        P + "recipe.printer": "page-b",
    },
}


def _rule_set(stored: dict[str, Any]) -> RuleSet:
    got = plan(stored.get)
    assert got is not None
    rules = [
        Rule(
            id=uuid4(),
            position=i,
            name=None,
            conditions=[Condition(property="label_type", op="is", value=label_type)],
            outcome=PrintOutcome(decisions=[decision]),
            source="migration",
        )
        for i, (label_type, decision) in enumerate(got.rules)
    ]
    return RuleSet(integration="grocy", version=1, default=got.default, rules=rules, preset=False)


@pytest.mark.parametrize("name", list(_CONFIGS))
def test_golden_table_same_printer_sheet_type_and_content_type_per_label_type(name: str) -> None:
    stored = _CONFIGS[name]
    store = _Store(stored)
    rule_set = _rule_set(stored)
    for label_type in GROCY_LABEL_TYPES:
        outcome = evaluate(rule_set, {"label_type": label_type})
        (resolved,) = resolve(outcome, rule_set.default)
        assert resolved.target == "print_now"
        assert resolved.printer == resolve_grocy_target(store, label_type), label_type
        assert resolved.sheet_type == resolve_grocy_sheet_type(store, label_type), label_type
        assert resolved.layout == {
            "kind": "content_type",
            "content_type": legacy_content_type(store, label_type),
        }, label_type
        assert (resolved.cut, resolved.copies) == ("printer_default", 1)


def test_stock_entry_gets_a_rule_even_when_nothing_was_configured_because_its_layout_differs() -> (
    None
):
    got = plan({P + "enabled": True}.get)
    assert got is not None
    assert [t for t, _ in got.rules] == ["stock_entry"]
    ((_, decision),) = got.rules
    assert decision.layout == {"kind": "content_type", "content_type": "qr_three_lines"}
    assert decision.printer is None and decision.sheet_type is None
    assert got.default.target == "print_now"
    assert got.default.layout == {"kind": "content_type", "content_type": "qr_two_lines"}
    assert (got.default.printer, got.default.sheet_type, got.default.copies) == (None, None, 1)


def test_types_that_behave_like_the_default_get_no_rule() -> None:
    got = plan(_CONFIGS["own_equals_default"].get)
    assert got is not None
    assert [t for t, _ in got.rules] == ["stock_entry"]  # product matches the default, no rule


def test_own_printer_rules_carry_the_types_own_printer_and_sheet_type_in_type_order() -> None:
    got = plan(_CONFIGS["own_printers"].get)
    assert got is not None
    assert [t for t, _ in got.rules] == ["stock_entry", "chore", "battery", "recipe"]
    by_type = dict(got.rules)
    assert (by_type["chore"].printer, by_type["chore"].sheet_type) == ("page-b", None)
    assert (by_type["battery"].printer, by_type["battery"].sheet_type) == ("page-c", "sheet-c")
    assert (by_type["recipe"].printer, by_type["recipe"].sheet_type) == (None, None)
    assert by_type["recipe"].layout == {"kind": "content_type", "content_type": "qr_one_line"}


def test_never_configured_installation_gets_no_rows_and_the_parking_preset() -> None:
    assert plan(lambda _key: None) is None
    assert plan({P + "enabled": False}.get) is None
    # the engine falls back to the preset default for it
    preset = preset_default(RULE_SOURCES["grocy"])
    assert preset.target == "inbox"


def test_disabled_with_a_stored_key_still_migrates() -> None:
    got = plan({P + "enabled": False, P + "chore.printer": "page-b"}.get)
    assert got is not None
    assert [t for t, _ in got.rules][-1] == "chore"


def test_a_corrupt_stored_content_type_falls_back_to_the_types_default() -> None:
    got = plan({P + "enabled": True, P + "chore.content_type": "bogus"}.get)
    assert got is not None
    assert [t for t, _ in got.rules] == ["stock_entry"]


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    import app.models  # noqa: F401  (registers the tables)

    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    await engine.dispose()


class _Stored:
    def __init__(self, stored: dict[str, Any]) -> None:
        self.stored = stored.get


async def test_seed_writes_the_same_result_as_the_plan_and_is_idempotent(
    session: AsyncSession,
) -> None:
    stored = _CONFIGS["own_printers"]
    assert await seed_rules_from_legacy_settings(session, _Stored(stored)) is True
    loaded = await load_rule_set(session, "grocy")
    assert loaded.preset is False and loaded.version == 1
    assert [r.source for r in loaded.rules] == ["migration"] * 4
    for label_type in GROCY_LABEL_TYPES:  # the loaded rows behave like the 1.8.x settings
        store = _Store(stored)
        (resolved,) = resolve(evaluate(loaded, {"label_type": label_type}), loaded.default)
        assert resolved.printer == resolve_grocy_target(store, label_type)
        assert resolved.sheet_type == resolve_grocy_sheet_type(store, label_type)
    assert await seed_rules_from_legacy_settings(session, _Stored(stored)) is False  # twice: no-op
    assert len((await load_rule_set(session, "grocy")).rules) == 4


async def test_seed_writes_nothing_for_an_installation_that_never_set_grocy_up(
    session: AsyncSession,
) -> None:
    assert await seed_rules_from_legacy_settings(session, _Stored({})) is False
    assert (await load_rule_set(session, "grocy")).preset is True
