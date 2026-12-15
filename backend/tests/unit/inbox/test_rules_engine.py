# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The pure rule engine and the rule loader (P3 spec 7.1, 7.2, 7.3, 13.5)."""

from __future__ import annotations

import unicodedata
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from app.inbox.layouts import CutNotSupportedError, LayoutKindNotSupportedError
from app.inbox.rules import (
    MAX_CONDITIONS,
    MAX_DECISIONS,
    MAX_TEXT,
    MAX_VALUES,
    Condition,
    Decision,
    PrintOutcome,
    Rule,
    RuleSet,
    RuleValidationError,
    SkipOutcome,
    evaluate,
    load_rule_set,
    reorder_rules,
    resolve,
    unreachable_rules,
    validate_condition,
)
from app.inbox.sources import RULE_SOURCES
from app.models.rules import IntegrationPrintDefault, PrintRule
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

_LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}


def _default(**kw: Any) -> Decision:
    base: dict[str, Any] = {"target": "inbox", "layout": _LAYOUT}
    return Decision(**{**base, **kw})


def _rule(
    position: int,
    conditions: list[Condition],
    outcome: PrintOutcome | SkipOutcome | None = None,
    *,
    enabled: bool = True,
    name: str | None = None,
) -> Rule:
    return Rule(
        id=uuid4(),
        position=position,
        name=name,
        enabled=enabled,
        conditions=conditions,
        outcome=outcome or PrintOutcome(decisions=[Decision(target="print_now", printer="p1")]),
        source="user",
    )


def _set(rules: list[Rule], default: Decision | None = None, preset: bool = False) -> RuleSet:
    return RuleSet(
        integration="grocy", version=1, default=default or _default(), rules=rules, preset=preset
    )


def _c(prop: str, op: str, value: Any = None) -> Condition:
    return Condition(property=prop, op=op, value=value)


def _printer_of(outcome: PrintOutcome | SkipOutcome) -> str | None:
    assert isinstance(outcome, PrintOutcome)
    return outcome.decisions[0].printer


def test_first_match_wins_and_order_changes_the_result() -> None:
    a = _rule(0, [_c("label_type", "is", "product")], PrintOutcome(decisions=[_d("a")]))
    b = _rule(
        1, [_c("label_type", "is_one_of", ["product", "chore"])], PrintOutcome(decisions=[_d("b")])
    )
    props = {"label_type": "product"}
    assert _printer_of(evaluate(_set([a, b]), props)) == "a"
    swapped = [a.model_copy(update={"position": 1}), b.model_copy(update={"position": 0})]
    # the list order in the set is irrelevant: ``position`` decides
    assert _printer_of(evaluate(_set(swapped), props)) == "b"


def _d(printer: str) -> Decision:
    return Decision(target="print_now", printer=printer)


def test_all_conditions_must_hold() -> None:
    rule = _rule(0, [_c("label_type", "is", "product"), _c("entity_id", "gt", 10)])
    rs = _set([rule])
    assert _printer_of(evaluate(rs, {"label_type": "product", "entity_id": 11})) == "p1"
    assert _printer_of(evaluate(rs, {"label_type": "product", "entity_id": 10})) is None
    assert _printer_of(evaluate(rs, {"label_type": "chore", "entity_id": 11})) is None


@pytest.mark.parametrize(
    ("prop", "op", "value"),
    [
        ("label_type", "is", "product"),
        ("label_type", "is_not", "product"),
        ("label_type", "is_one_of", ["product"]),
        ("label_type", "is_none_of", ["product"]),
        ("name", "is", "x"),
        ("name", "is_not", "x"),
        ("name", "is_none_of", ["x"]),
        ("name", "contains", "x"),
        ("name", "starts_with", "x"),
        ("name", "is_set", None),
        ("name", "is_not_set", None),
        ("entity_id", "is", 1),
        ("entity_id", "is_not", 1),
        ("entity_id", "lt", 1),
        ("entity_id", "is_set", None),
        ("entity_id", "is_not_set", None),
    ],
)
def test_missing_property_never_matches(prop: str, op: str, value: Any) -> None:
    rs = _set([_rule(0, [_c(prop, op, value)])])
    # the property is absent, or present as None: both are "missing"
    for props in ({}, {prop: None}):
        assert _printer_of(evaluate(rs, props)) is None  # the default decision (no printer)


@pytest.mark.parametrize(
    ("prop", "op", "value", "actual", "expected"),
    [
        ("label_type", "is", "chore", "chore", True),
        ("label_type", "is", "chore", "Chore", False),  # enums compare exactly
        ("label_type", "is_not", "chore", "product", True),
        ("label_type", "is_one_of", ["chore", "recipe"], "recipe", True),
        ("label_type", "is_none_of", ["chore", "recipe"], "recipe", False),
        ("name", "is", "Milk", "milk", True),  # case-insensitive
        ("name", "is", "Café", unicodedata.normalize("NFD", "Café"), True),  # NFC
        ("name", "contains", "ilk", "MILK 3.5%", True),
        ("name", "starts_with", "mil", "MILK", True),
        ("name", "starts_with", "ilk", "MILK", False),
        ("name", "is_one_of", ["a", "milk"], "Milk", True),
        ("name", "is_none_of", ["a", "milk"], "Milk", False),
        ("name", "is_set", None, "x", True),
        ("name", "is_not_set", None, "x", False),
        ("name", "is_set", None, "", False),  # an empty text is not set
        ("name", "is_not_set", None, "", True),
        ("entity_id", "is", 5, 5, True),
        ("entity_id", "is", 5, 5.0, True),
        ("entity_id", "is_not", 5, 6, True),
        ("entity_id", "lt", 5, 4, True),
        ("entity_id", "le", 5, 5, True),
        ("entity_id", "gt", 5, 5, False),
        ("entity_id", "ge", 5, 5, True),
        ("entity_id", "is_set", None, 0, True),
        ("entity_id", "is", 5, "5", False),  # a number property is never a string
        ("entity_id", "is", 1, True, False),  # bool is not a number
    ],
)
def test_operators_by_type(prop: str, op: str, value: Any, actual: Any, expected: bool) -> None:
    rs = _set([_rule(0, [_c(prop, op, value)])])
    assert (_printer_of(evaluate(rs, {prop: actual})) == "p1") is expected


def test_bad_operator_for_the_type_is_refused() -> None:
    src = RULE_SOURCES["grocy"]
    for prop, op, value in (
        ("label_type", "contains", "x"),
        ("label_type", "gt", 1),
        ("name", "gt", "x"),
        ("entity_id", "contains", 1),
        ("entity_id", "starts_with", 1),
        ("label_type", "is_set", None),
        ("name", "regex", ".*"),
        ("nope", "is", "x"),
    ):
        with pytest.raises(RuleValidationError):
            validate_condition(src, _c(prop, op, value))
    # a value of the wrong type or outside the choices
    for prop, op, wrong_value in (
        ("label_type", "is", "gadget"),
        ("label_type", "is_one_of", ["product", "gadget"]),
        ("label_type", "is_one_of", "product"),
        ("label_type", "is_one_of", []),
        ("name", "is", 3),
        ("name", "is_set", "x"),
        ("entity_id", "is", "5"),
        ("entity_id", "is", True),
        ("entity_id", "is", float("nan")),
        ("entity_id", "lt", None),
    ):
        with pytest.raises(RuleValidationError):
            validate_condition(src, _c(prop, op, wrong_value))
    # a stored rule whose operator does not fit the type is refused at evaluation, never guessed
    bad = _set([_rule(0, [_c("label_type", "contains", "x")])])
    with pytest.raises(RuleValidationError):
        evaluate(bad, {"label_type": "product"})


def test_no_match_applies_the_default() -> None:
    default = _default(printer="dflt", sheet_type="st", copies=2)
    out = evaluate(
        _set([_rule(0, [_c("label_type", "is", "chore")])], default), {"label_type": "product"}
    )
    assert out == PrintOutcome(decisions=[default])
    # disabled rules are not evaluated
    off = _rule(0, [], enabled=False)
    assert evaluate(_set([off], default), {}) == PrintOutcome(decisions=[default])


def test_skip_outcome() -> None:
    rs = _set([_rule(0, [_c("label_type", "is", "chore")], SkipOutcome()), _rule(1, [])])
    assert evaluate(rs, {"label_type": "chore"}) == SkipOutcome()
    assert resolve(SkipOutcome(), _default()) == []


def test_two_decisions_make_two_resolved_decisions() -> None:
    out = PrintOutcome(decisions=[_d("a"), Decision(target="inbox", copies=3)])
    resolved = resolve(out, _default(printer="dflt", sheet_type="st"))
    assert [(r.target, r.printer, r.copies) for r in resolved] == [
        ("print_now", "a", 1),
        ("inbox", "dflt", 3),
    ]


def test_decision_with_a_printer_does_not_take_the_defaults_sheet_type() -> None:
    default = _default(target="print_now", printer="dflt", sheet_type="default-sheet")
    [own] = resolve(PrintOutcome(decisions=[_d("other")]), default)
    assert (own.printer, own.sheet_type) == ("other", None)
    [own2] = resolve(
        PrintOutcome(decisions=[Decision(target="print_now", printer="other", sheet_type="mine")]),
        default,
    )
    assert (own2.printer, own2.sheet_type) == ("other", "mine")


def test_null_printer_takes_printer_and_sheet_type_as_a_unit() -> None:
    default = _default(target="print_now", printer="dflt", sheet_type="default-sheet")
    # even a stray sheet type on a decision without a printer is replaced as a unit
    [r] = resolve(
        PrintOutcome(decisions=[Decision(target="print_now", sheet_type="stray")]), default
    )
    assert (r.printer, r.sheet_type) == ("dflt", "default-sheet")
    # layout null takes the default's; an own layout wins
    assert r.layout == _LAYOUT
    own = {"kind": "content_type", "content_type": "qr_only"}
    [r2] = resolve(PrintOutcome(decisions=[Decision(target="inbox", layout=own)]), default)
    assert r2.layout == own
    # a final null printer stays None: "first enabled tape printer" is an execution-time lookup
    [r3] = resolve(PrintOutcome(decisions=[Decision(target="print_now")]), _default())
    assert r3.printer is None
    assert r3.cut == "printer_default"


def test_unreachable_rule_after_a_catch_all() -> None:
    a = _rule(0, [_c("label_type", "is", "chore")])
    catch_all = _rule(1, [])
    after = _rule(2, [_c("label_type", "is", "product")])
    after_disabled = _rule(3, [], enabled=False)
    off_catch_all = _rule(4, [], enabled=False)
    assert unreachable_rules([after, catch_all, a]) == {after.id}
    assert unreachable_rules([a, _rule(1, [], enabled=False), after]) == set()
    assert unreachable_rules([a, catch_all, after, after_disabled, off_catch_all]) == {after.id}
    assert unreachable_rules([]) == set()


def test_limits_8_conditions_50_values_120_chars() -> None:
    assert (MAX_CONDITIONS, MAX_VALUES, MAX_TEXT, MAX_DECISIONS) == (8, 50, 120, 4)
    c = _c("name", "is", "x")
    _rule(0, [c] * 8)
    with pytest.raises(ValidationError):
        _rule(0, [c] * 9)
    src = RULE_SOURCES["grocy"]
    validate_condition(src, _c("name", "is_one_of", ["x"] * 50))
    validate_condition(src, _c("name", "is", "x" * 120))
    # past the bounds the model itself refuses (see test_a_condition_is_bounded_where_it_is_built)
    for value in (["x"] * 51, "x" * 121, ["x" * 121]):
        with pytest.raises(ValidationError):
            _c("name", "is_one_of" if isinstance(value, list) else "is", value)


def test_five_decisions_are_refused() -> None:
    PrintOutcome(decisions=[_d("a")] * 4)
    with pytest.raises(ValidationError):
        PrintOutcome(decisions=[_d("a")] * 5)
    with pytest.raises(ValidationError):
        PrintOutcome(decisions=[])


def test_decision_refuses_unregistered_layout_kind_and_cut() -> None:
    with pytest.raises(LayoutKindNotSupportedError):
        Decision(target="inbox", layout={"kind": "catalogue", "layout_id": "x"})
    with pytest.raises(CutNotSupportedError):
        Decision(target="inbox", cut="half")
    with pytest.raises(ValidationError):
        Decision(target="inbox", copies=11)
    with pytest.raises(ValidationError):
        Decision(target="somewhere")  # type: ignore[arg-type]  # invalid on purpose
    with pytest.raises(ValidationError):
        Decision(target="inbox", surprise=1)  # type: ignore[call-arg]


def test_untrusted_text_is_only_compared() -> None:
    hostile = "{{7*7}} ${x} %s \x00 (a+)+$ ' OR 1=1 --"
    rs = _set([_rule(0, [_c("name", "contains", "(a+)+$")])])
    assert _printer_of(evaluate(rs, {"name": hostile})) == "p1"  # a literal substring, no pattern
    rs2 = _set([_rule(0, [_c("name", "is", ".*")])])
    assert _printer_of(evaluate(rs2, {"name": "anything"})) is None


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine: AsyncEngine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    await engine.dispose()


async def test_no_row_means_the_parking_preset(session: AsyncSession) -> None:
    rs = await load_rule_set(session, "grocy")
    assert rs.preset is True
    assert rs.version == 0
    assert rs.rules == []
    assert rs.default == Decision(
        target="inbox",
        printer=None,
        sheet_type=None,
        layout={"kind": "content_type", "content_type": "qr_only"},
        copies=1,
    )
    # a version row without a decision (F14) still reports the preset
    session.add(IntegrationPrintDefault(integration="grocy", decision=None, version=3))
    await session.commit()
    rs2 = await load_rule_set(session, "grocy")
    assert (rs2.preset, rs2.version) == (True, 3)
    assert rs2.default == rs.default
    with pytest.raises(LookupError):
        await load_rule_set(session, "unknown")


async def test_load_returns_enabled_and_disabled_rules_by_position(session: AsyncSession) -> None:
    session.add(
        IntegrationPrintDefault(
            integration="grocy",
            decision=_default(printer="p0").model_dump(mode="json"),
            version=2,
        )
    )
    out = PrintOutcome(decisions=[_d("p1")]).model_dump(mode="json")
    for pos, enabled in ((1, True), (0, False)):
        session.add(
            PrintRule(
                integration="grocy",
                position=pos,
                enabled=enabled,
                conditions=[],
                outcome=out,
                source="user",
            )
        )
    session.add(
        PrintRule(integration="other", position=0, conditions=[], outcome=out, source="user")
    )
    await session.commit()
    rs = await load_rule_set(session, "grocy")
    assert (rs.preset, rs.version, rs.default.printer) == (False, 2, "p0")
    assert [(r.position, r.enabled) for r in rs.rules] == [(0, False), (1, True)]
    assert isinstance(rs.rules[0].id, UUID)


async def test_reorder_rules_is_two_phase_and_dense(session: AsyncSession) -> None:
    out = PrintOutcome(decisions=[_d("p1")]).model_dump(mode="json")
    ids = []
    for pos in range(3):
        row = PrintRule(
            integration="grocy", position=pos, conditions=[], outcome=out, source="user"
        )
        session.add(row)
        ids.append(row.id)
    await session.commit()
    await reorder_rules(session, "grocy", [ids[2], ids[0], ids[1]])
    await session.commit()
    rs = await load_rule_set(session, "grocy")
    assert [r.id for r in rs.rules] == [ids[2], ids[0], ids[1]]
    assert [r.position for r in rs.rules] == [0, 1, 2]
    # the list must name every rule exactly once
    for bad in ([ids[0]], [ids[0], ids[0], ids[1]], [*ids, uuid4()]):
        with pytest.raises(RuleValidationError):
            await reorder_rules(session, "grocy", bad)


def test_property_operators_leave_out_what_can_never_match() -> None:
    from app.inbox.rules import property_operators
    from app.inbox.sources import RULE_SOURCES, PropertyDef

    props = {p.name: p for p in RULE_SOURCES["grocy"].properties}
    assert "is_not_set" not in {o for o, _ in property_operators(props["name"])}
    assert "is_not_set" not in {o for o, _ in property_operators(props["entity_id"])}
    blank = PropertyDef("note", "text", "Note", can_be_blank=True)
    shapes = dict(property_operators(blank))
    assert shapes["is_not_set"] == "none"
    assert shapes["is_one_of"] == "list"
    assert shapes["contains"] == "one"
    assert list(dict(property_operators(PropertyDef("on", "bool", "On")))) == ["is"]


def test_is_not_set_is_refused_where_it_can_never_match() -> None:
    src = RULE_SOURCES["grocy"]
    for prop in ("name", "entity_id"):
        with pytest.raises(RuleValidationError):
            validate_condition(src, _c(prop, "is_not_set"))
    # the operator itself stays valid where the source can deliver a blank text
    from app.inbox.sources import PropertyDef, RuleSource

    blank = RuleSource(
        key="x",
        display_name="X",
        properties=(PropertyDef("note", "text", "Note", can_be_blank=True),),
        content_types=("qr_two_lines",),
        extract_properties=lambda _d: {},
    )
    validate_condition(blank, _c("note", "is_not_set"))


def test_a_condition_is_bounded_where_it_is_built() -> None:
    _c("name", "is_one_of", ["x"] * MAX_VALUES)
    _c("name", "is", "x" * MAX_TEXT)
    too_big: list[Any] = [
        ["x"] * (MAX_VALUES + 1),
        "x" * (MAX_TEXT + 1),
        ["x" * (MAX_TEXT + 1)],
        [[1]],
        {},
    ]
    for value in too_big:
        with pytest.raises(ValidationError):
            _c("name", "is_one_of", value)


def test_validate_condition_keeps_its_own_bounds_for_a_condition_built_around_the_model() -> None:
    """The model bounds a condition where it is built, ``validate_condition`` stays a second line.

    Both rules.py checks (``MAX_VALUES`` entries, ``MAX_TEXT`` characters) stay, because a
    ``Condition.model_construct`` (no validation) or a future second constructor reaches
    ``validate_condition`` without the model's validator. This test is the direct proof that the
    second line holds.
    """
    src = RULE_SOURCES["grocy"]
    too_many = Condition.model_construct(property="name", op="is_one_of", value=["x"] * 51)
    too_long = Condition.model_construct(property="name", op="is", value="x" * (MAX_TEXT + 1))
    for condition in (too_many, too_long):
        with pytest.raises(RuleValidationError):
            validate_condition(src, condition)
    validate_condition(src, Condition.model_construct(property="name", op="is", value="x"))


# Pins existing behaviour (no counter-run); still guards the first source that has a bool.
def test_a_bool_property_takes_the_is_operator_and_only_a_real_bool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No Grocy property is a bool yet; a source that has one must evaluate and validate it."""
    from app.inbox.sources import PropertyDef, RuleSource

    source = RuleSource(
        key="boolsrc",
        display_name="Bool source",
        properties=(PropertyDef("on", "bool", "On"),),
        content_types=("qr_two_lines",),
        extract_properties=lambda _d: {},
    )
    monkeypatch.setitem(RULE_SOURCES, "boolsrc", source)
    rs = RuleSet(
        integration="boolsrc",
        version=1,
        default=_default(),
        rules=[_rule(0, [_c("on", "is", True)])],
        preset=False,
    )
    assert _printer_of(evaluate(rs, {"on": True})) == "p1"
    assert _printer_of(evaluate(rs, {"on": False})) != "p1"  # the default decides
    assert _printer_of(evaluate(rs, {"on": 1})) != "p1"  # a number is not a bool
    assert _printer_of(evaluate(rs, {})) != "p1"  # missing matches nothing
    validate_condition(source, _c("on", "is", False))
    for bad in (1, "true", None):
        with pytest.raises(RuleValidationError):
            validate_condition(source, _c("on", "is", bad))
    with pytest.raises(RuleValidationError):
        validate_condition(source, _c("on", "is_one_of", [True]))


async def test_a_rule_set_loads_at_most_max_rules(session: AsyncSession) -> None:
    from app.inbox.rules import MAX_RULES

    for position in range(MAX_RULES + 3):
        session.add(
            PrintRule(
                integration="grocy",
                position=position,
                conditions=[],
                outcome={"kind": "skip"},
            )
        )
    await session.commit()
    rs = await load_rule_set(session, "grocy")
    assert len(rs.rules) == MAX_RULES
    assert [r.position for r in rs.rules] == list(range(MAX_RULES))
