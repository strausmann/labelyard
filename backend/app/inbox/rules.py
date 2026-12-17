# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The central ordered rule set: models, loading and the pure engine (P3 spec 7, D1, D21).

``load_rule_set`` reads (the only I/O); ``evaluate`` and ``resolve`` are pure, so the webhook
receiver and the rule tester share one path (spec amendment B48). Executing decisions lives in
its own module.

Safety (spec 13.3, 13.5): payload values are untrusted. A condition is one comparison from a
closed set of operators; there are no regular expressions and nothing is evaluated, formatted or
interpreted. The sizes are bounded: at most ``MAX_CONDITIONS`` conditions per rule,
``MAX_VALUES`` entries in a value list, ``MAX_TEXT`` characters in a text value,
``MAX_DECISIONS`` decisions per outcome and ``MAX_RULES`` rules per integration.
"""

from __future__ import annotations

import logging
import math
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.inbox.layouts import InboxApiError, validate_cut, validate_layout
from app.inbox.sources import RULE_SOURCES, PropertyDef, RuleSource
from app.models.rules import IntegrationPrintDefault, PrintRule

logger = logging.getLogger(__name__)

MAX_CONDITIONS = 8
MAX_VALUES = 50
MAX_TEXT = 120
MAX_DECISIONS = 4
MAX_RULES = 100
MAX_COPIES = 10
MAX_SLUG = 64

_REORDER_OFFSET = 1_000_000
"""Positions are parked this far up while a reorder is written (see :func:`reorder_rules`)."""

_OPERATORS: dict[str, frozenset[str]] = {
    "enum": frozenset({"is", "is_not", "is_one_of", "is_none_of"}),
    "text": frozenset(
        {
            "is",
            "is_not",
            "is_one_of",
            "is_none_of",
            "contains",
            "starts_with",
            "is_set",
            "is_not_set",
        }
    ),
    "number": frozenset({"is", "is_not", "lt", "le", "gt", "ge", "is_set", "is_not_set"}),
    "bool": frozenset({"is"}),
}
_LIST_OPS = frozenset({"is_one_of", "is_none_of"})
_NO_VALUE_OPS = frozenset({"is_set", "is_not_set"})


_OP_ORDER = (
    "is",
    "is_not",
    "is_one_of",
    "is_none_of",
    "contains",
    "starts_with",
    "lt",
    "le",
    "gt",
    "ge",
    "is_set",
    "is_not_set",
)


def property_operators(prop: PropertyDef) -> list[tuple[str, Literal["none", "one", "list"]]]:
    """The operators the editor may offer for ``prop``, each with the shape of its value.

    Every operator the type allows, minus ``is_not_set`` where it can never match: a missing
    property matches no operator, so ``is_not_set`` only matches an empty text the source can
    actually deliver (``PropertyDef.can_be_blank``).
    """
    allowed = _OPERATORS[prop.type]
    result: list[tuple[str, Literal["none", "one", "list"]]] = []
    for op in _OP_ORDER:
        if op not in allowed or (op == "is_not_set" and not prop.can_be_blank):
            continue
        shape: Literal["none", "one", "list"] = (
            "none" if op in _NO_VALUE_OPS else "list" if op in _LIST_OPS else "one"
        )
        result.append((op, shape))
    return result


class RuleValidationError(InboxApiError):
    """A rule, condition or order that the rule set refuses; nothing of the input is echoed."""

    status = 422
    error_code = "invalid_request"
    message = "The rule is not valid."


class UnknownIntegrationError(LookupError):
    """The integration is not registered in ``RULE_SOURCES``."""


class IntegrationNotFoundError(InboxApiError):
    """The integration named by an API caller is not registered (404)."""

    status = 404
    error_code = "integration_not_found"
    message = "The integration is not known."


def source_of(integration: str) -> RuleSource:
    """The registered source of ``integration``; the error is the API's 404."""
    try:
        return RULE_SOURCES[integration]
    except KeyError:
        raise IntegrationNotFoundError from None


class Condition(BaseModel):
    """One comparison of a payload property; all conditions of a rule must hold."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    property: Annotated[str, Field(min_length=1, max_length=MAX_SLUG)]
    op: Annotated[str, Field(min_length=1, max_length=MAX_SLUG)]
    value: Any = None

    @field_validator("value")
    @classmethod
    def _bounded(cls, value: Any) -> Any:
        """Bound the value where it is built: a stored row is read through this model too."""
        items = value if isinstance(value, list) else [value]
        if len(items) > MAX_VALUES:
            raise ValueError("a value list has at most 50 entries")
        for item in items:
            if isinstance(item, list | dict):
                raise ValueError("a value is a scalar or a flat list of scalars")
            if isinstance(item, str) and len(item) > MAX_TEXT:
                raise ValueError("a text value has at most 120 characters")
        return value


class Decision(BaseModel):
    """One print decision (spec 7.1)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    target: Literal["print_now", "inbox"]
    printer: Annotated[str, Field(min_length=1, max_length=MAX_SLUG)] | None = None
    sheet_type: Annotated[str, Field(min_length=1, max_length=MAX_SLUG)] | None = None
    layout: dict[str, Any] | None = None
    cut: str = "printer_default"
    copies: Annotated[int, Field(ge=1, le=MAX_COPIES)] = 1

    @field_validator("layout")
    @classmethod
    def _layout(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        # LayoutKindNotSupportedError / InvalidLayoutError (422) propagate on purpose
        return None if value is None else validate_layout(value)

    @field_validator("cut")
    @classmethod
    def _cut(cls, value: str) -> str:
        return validate_cut(value)


class SkipOutcome(BaseModel):
    """ "Do not print" (D21)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["skip"] = "skip"


class PrintOutcome(BaseModel):
    """One to four decisions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["print"] = "print"
    decisions: Annotated[list[Decision], Field(min_length=1, max_length=MAX_DECISIONS)]


Outcome = Annotated[SkipOutcome | PrintOutcome, Field(discriminator="kind")]


class Rule(BaseModel):
    """One ordered rule of an integration."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    position: Annotated[int, Field(ge=0)]
    name: Annotated[str, Field(max_length=80)] | None = None
    enabled: bool = True
    conditions: Annotated[list[Condition], Field(max_length=MAX_CONDITIONS)]
    outcome: Outcome
    source: Literal["user", "migration", "preset"] = "user"


@dataclass(frozen=True)
class RuleSet:
    """An integration's default and ordered rules, as loaded."""

    integration: str
    version: int
    default: Decision
    rules: list[Rule] = field(default_factory=list)
    preset: bool = True


@dataclass(frozen=True)
class ResolvedDecision:
    """A decision with every inherited field filled in."""

    target: Literal["print_now", "inbox"]
    printer: str | None
    sheet_type: str | None
    layout: dict[str, Any] | None
    cut: str
    copies: int


def _source(integration: str) -> RuleSource:
    try:
        return RULE_SOURCES[integration]
    except KeyError:
        raise UnknownIntegrationError(integration) from None


def preset_default(source: RuleSource) -> Decision:
    """No row: park in the inbox, on any printer kind (spec 7.2).

    A source of styles (Kept) names no layout: the line prints in the kind's own style and
    direction (1.9.0 P5b), which for an upgraded install is the rc.2 label (Classic)."""
    if source.layout_kind != "content_type":
        return Decision(target="inbox", layout=None, copies=1)
    return Decision(
        target="inbox",
        layout={"kind": "content_type", "content_type": source.content_types[0]},
        copies=1,
    )


def _build_rule(r: PrintRule) -> Rule:
    return Rule(
        id=r.id,
        position=r.position,
        name=r.name,
        enabled=r.enabled,
        conditions=[Condition.model_validate(c) for c in r.conditions],
        outcome=r.outcome,  # type: ignore[arg-type]
        source=r.source,  # type: ignore[arg-type]
    )


_UNREADABLE = (ValidationError, InboxApiError, ValueError, TypeError, KeyError, AttributeError)


async def load_rule_set(
    session: AsyncSession, integration: str, *, skip_corrupt: bool = False
) -> RuleSet:
    """Load the default and the rules (enabled or not) of ``integration`` ordered by position.

    ``skip_corrupt`` is for the receiver path, which must never fail on a stored row: a rule
    that cannot be read is skipped and an unreadable default becomes the preset. Only the row id
    is logged, never a stored value. Without it (the admin API) a corrupt row raises.
    """
    source = _source(integration)
    row = await session.get(IntegrationPrintDefault, integration, populate_existing=True)
    rows = (
        (
            await session.execute(
                select(PrintRule)
                .where(col(PrintRule.integration) == integration)
                .order_by(col(PrintRule.position))
                .limit(MAX_RULES)  # the write path never stores more; a bound for a damaged table
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    rules: list[Rule] = []
    for r in rows:
        try:
            rules.append(_build_rule(r))
        except _UNREADABLE:
            if not skip_corrupt:
                raise
            logger.warning("print rule %s of %s is not readable and was skipped", r.id, integration)
    version = row.version if row is not None else 0
    if row is None or row.decision is None:
        return RuleSet(
            integration=integration,
            version=version,
            default=preset_default(source),
            rules=rules,
            preset=True,
        )
    try:
        default = Decision.model_validate(row.decision)
    except _UNREADABLE:
        if not skip_corrupt:
            raise
        logger.warning("the default of %s is not readable; the preset applies", integration)
        return RuleSet(
            integration=integration,
            version=version,
            default=preset_default(source),
            rules=rules,
            preset=True,
        )
    return RuleSet(
        integration=integration, version=version, default=default, rules=rules, preset=False
    )


async def reorder_rules(session: AsyncSession, integration: str, ids: Sequence[UUID]) -> None:
    """Write the dense order ``ids`` (every rule of the integration exactly once).

    ``print_rules`` has a unique ``(integration, position)`` and SQLite checks it per row, so a
    swap would trip it. The positions are written in two phases: first every rule moves above the
    range in use, then each takes its final place. The caller commits (and bumps the version).
    """
    rows = (
        (
            await session.execute(
                select(col(PrintRule.id)).where(col(PrintRule.integration) == integration)
            )
        )
        .scalars()
        .all()
    )
    if len(ids) != len(set(ids)) or set(ids) != set(rows):
        raise RuleValidationError("The order must name every rule exactly once.")
    for index, rule_id in enumerate(ids):
        await session.execute(
            update(PrintRule)
            .where(col(PrintRule.id) == rule_id)
            .values(position=_REORDER_OFFSET + index)
        )
    for index, rule_id in enumerate(ids):
        await session.execute(
            update(PrintRule)
            .where(col(PrintRule.id) == rule_id)
            .values(position=index, updated_at=datetime.now(UTC))
        )


def _text(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _check_scalar(prop: PropertyDef, value: Any) -> None:
    ok = False
    if prop.type == "enum":
        ok = isinstance(value, str) and value in prop.choices
    elif prop.type == "text":
        ok = isinstance(value, str) and len(value) <= MAX_TEXT
    elif prop.type == "number":
        ok = _is_number(value)
    elif prop.type == "bool":
        ok = isinstance(value, bool)
    if not ok:
        raise RuleValidationError("A condition value does not fit its property.")


def validate_condition(source: RuleSource, condition: Condition) -> None:
    """Refuse an unknown property, an operator the type lacks or a value of the wrong shape."""
    prop = source.property(condition.property)
    if prop is None or condition.op not in _OPERATORS[prop.type]:
        raise RuleValidationError("A condition names an unknown property or operator.")
    if condition.op == "is_not_set" and not prop.can_be_blank:
        # the editor does not offer it either (``property_operators``): it could never match
        raise RuleValidationError("This property is never blank, so is_not_set never matches.")
    if condition.op in _NO_VALUE_OPS:
        if condition.value is not None:
            raise RuleValidationError("This operator takes no value.")
    elif condition.op in _LIST_OPS:
        values = condition.value
        if not isinstance(values, list) or not 1 <= len(values) <= MAX_VALUES:
            raise RuleValidationError("A value list needs 1 to 50 entries.")
        for item in values:
            _check_scalar(prop, item)
    else:
        _check_scalar(prop, condition.value)


def _present(prop: PropertyDef, value: Any) -> Any | None:
    """The property value when it has the declared type, else ``None`` (missing)."""
    if prop.type == "number":
        return value if _is_number(value) else None
    if prop.type == "bool":
        return value if isinstance(value, bool) else None
    return value if isinstance(value, str) else None


def _condition_holds(prop: PropertyDef, condition: Condition, raw: Any) -> bool:
    if condition.op not in _OPERATORS[prop.type]:
        raise RuleValidationError("A condition names an unknown property or operator.")
    actual = _present(prop, raw)
    if actual is None:
        return (
            False  # a missing property matches no operator, ``is_not`` and ``is_not_set`` included
        )
    op, want = condition.op, condition.value
    if prop.type == "text":
        actual = _text(actual)
        if op == "is_set":
            return actual != ""
        if op == "is_not_set":
            return actual == ""
        if isinstance(want, list):
            want = [_text(w) for w in want if isinstance(w, str)]
        elif isinstance(want, str):
            want = _text(want)
    elif op in _NO_VALUE_OPS:
        return op == "is_set"
    if op == "is":
        return bool(actual == want)
    if op == "is_not":
        return bool(actual != want)
    if op == "is_one_of":
        return isinstance(want, list) and actual in want
    if op == "is_none_of":
        return isinstance(want, list) and actual not in want
    if not _is_number(want) and op in {"lt", "le", "gt", "ge"}:
        return False
    if op == "contains":
        return isinstance(want, str) and want in actual
    if op == "starts_with":
        return isinstance(want, str) and actual.startswith(want)
    return bool(
        {"lt": actual < want, "le": actual <= want, "gt": actual > want, "ge": actual >= want}[op]
    )


def first_unevaluable_condition(source: RuleSource, rule: Rule) -> int | None:
    """Index of the first condition the engine cannot evaluate, ``None`` when all can be.

    A stored operator the property's type no longer allows (``evaluate`` raises on it). The
    tester shows such a rule as not matching with a warning instead of failing the whole test.
    """
    for index, condition in enumerate(rule.conditions):
        prop = source.property(condition.property)
        if prop is not None and condition.op not in _OPERATORS[prop.type]:
            return index
    return None


def first_failing_condition(
    source: RuleSource, rule: Rule, properties: dict[str, Any]
) -> int | None:
    """Index of the first condition that does not hold, ``None`` when all hold (or none exist)."""
    for index, condition in enumerate(rule.conditions):
        prop = source.property(condition.property)
        if prop is None:
            return index  # the source no longer declares it: never match by accident
        if not _condition_holds(prop, condition, properties.get(condition.property)):
            return index
    return None


def select_rule(rule_set: RuleSet, properties: dict[str, Any]) -> Rule | None:
    """Pure: the first enabled rule by ``position`` whose conditions all hold, else ``None``."""
    source = _source(rule_set.integration)
    for rule in sorted(rule_set.rules, key=lambda r: r.position):
        if rule.enabled and first_failing_condition(source, rule, properties) is None:
            return rule
    return None


def evaluate(rule_set: RuleSet, properties: dict[str, Any]) -> SkipOutcome | PrintOutcome:
    """Pure: the winning rule's outcome, else the default as a ``print`` outcome."""
    rule = select_rule(rule_set, properties)
    if rule is not None:
        return rule.outcome
    return PrintOutcome(decisions=[rule_set.default])


def resolve(outcome: SkipOutcome | PrintOutcome, default: Decision) -> list[ResolvedDecision]:
    """Fill the inherited fields; a skip resolves to nothing.

    A decision naming a printer keeps its own ``sheet_type``; one without takes the default's
    printer and sheet type together (R-281-13: a printer is never paired with another target's
    sheet type). A final null printer stays ``None``: the first enabled tape printer is looked up
    when the decision is executed.
    """
    if isinstance(outcome, SkipOutcome):
        return []
    resolved: list[ResolvedDecision] = []
    printer: str | None
    sheet_type: str | None
    for d in outcome.decisions:
        if d.printer is not None:
            printer, sheet_type = d.printer, d.sheet_type
        else:
            printer, sheet_type = default.printer, default.sheet_type
        resolved.append(
            ResolvedDecision(
                target=d.target,
                printer=printer,
                sheet_type=sheet_type,
                layout=d.layout if d.layout is not None else default.layout,
                cut=d.cut,
                copies=d.copies,
            )
        )
    return resolved


def unreachable_rules(rules: Sequence[Rule]) -> set[UUID]:
    """Enabled rules that follow an enabled rule without conditions (a lint, not an error)."""
    hidden: set[UUID] = set()
    shadowed = False
    for rule in sorted(rules, key=lambda r: r.position):
        if not rule.enabled:
            continue
        if shadowed:
            hidden.add(rule.id)
        elif not rule.conditions:
            shadowed = True
    return hidden
