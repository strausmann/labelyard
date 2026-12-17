# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Writes of the central rule set (P3 Task 13, spec 7.2, 7.6): the one place rules are changed.

Every function assumes the caller holds the database write lock (``write_transaction``) and
commits afterwards. Each checks the integration's ``version`` first, inside the lock, so two
admins cannot interleave: the second sees a stale version and gets ``409 rules_changed``. A
successful write bumps that version (the default row's; created on first write).

Validation names field paths only and never repeats a value: messages are fixed and the
``error_detail`` carries ``{"field": "<path>"}``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.inbox.layouts import InboxApiError
from app.inbox.rules import (
    MAX_RULES,
    Condition,
    Decision,
    IntegrationNotFoundError,
    PrintOutcome,
    Rule,
    RuleValidationError,
    SkipOutcome,
    load_rule_set,
    reorder_rules,
    source_of,
    validate_condition,
)
from app.inbox.sources import RuleSource
from app.models.printer import Printer, is_page_printer
from app.models.rules import IntegrationPrintDefault, PrintRule
from app.repositories import printers as printers_repo
from app.repositories import sheet_types as sheet_types_repo
from app.schemas.print_rules import RuleBody, RulePatchBody


class RuleNotFoundError(InboxApiError):
    status = 404
    error_code = "rule_not_found"
    message = "The rule does not exist."


class RulesChangedError(InboxApiError):
    """The integration's rules changed since the client read them."""

    status = 409
    error_code = "rules_changed"
    message = "The rules changed since you loaded them."

    def __init__(self, version: int) -> None:
        super().__init__()
        self.detail = {"version": version}


class TooManyRulesError(RuleValidationError):
    error_code = "too_many_rules"
    message = "An integration holds at most 100 rules."


class UnknownPrinterError(RuleValidationError):
    error_code = "unknown_printer"
    message = "A decision names a printer that does not exist."


class UnknownSheetTypeError(RuleValidationError):
    error_code = "unknown_sheet_type"
    message = "A decision names a sheet type that does not exist."


class SheetTypeArchivedError(RuleValidationError):
    error_code = "sheet_type_archived"
    message = "A decision names an archived sheet type."


class SheetTypeRequiredError(RuleValidationError):
    error_code = "sheet_type_required"
    message = "Printing now on a page printer needs a sheet type."


class LayoutNotOfferedError(RuleValidationError):
    message = "A layout is not offered by this integration."


def _refuse(error: RuleValidationError, field: str) -> RuleValidationError:
    error.detail = {"field": field}
    return error


def _now() -> datetime:
    return datetime.now(UTC)


async def _begin(session: AsyncSession, integration: str, expected: int) -> IntegrationPrintDefault:
    """Check the integration's version under the lock; create the version row on first write."""
    row = (
        await session.execute(
            select(IntegrationPrintDefault)
            .where(col(IntegrationPrintDefault.integration) == integration)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    current = row.version if row is not None else 0
    if expected != current:
        raise RulesChangedError(current)
    if row is None:
        row = IntegrationPrintDefault(integration=integration, decision=None, version=0)
        session.add(row)
        await session.flush()
    return row


def _bump(row: IntegrationPrintDefault) -> None:
    row.version += 1
    row.updated_at = _now()


def _check_conditions(source: RuleSource, conditions: Sequence[Condition]) -> None:
    for index, condition in enumerate(conditions):
        try:
            validate_condition(source, condition)
        except RuleValidationError as exc:
            raise _refuse(exc, f"rule.conditions[{index}]") from None


def _sheet_types_of(decisions: Sequence[dict[str, Any] | Decision]) -> set[str]:
    keys: set[str] = set()
    for item in decisions:
        key = item.sheet_type if isinstance(item, Decision) else item.get("sheet_type")
        if isinstance(key, str):
            keys.add(key)
    return keys


def _offers(source: RuleSource, layout: dict[str, Any]) -> bool:
    """Whether ``source`` offers ``layout``: its kind, and one of its content types or styles."""
    if layout.get("kind") != source.layout_kind:
        return False
    if source.layout_kind == "kept_style":
        return layout.get("style") in source.styles
    return layout.get("content_type") in source.content_types


async def _check_decision(
    session: AsyncSession,
    source: RuleSource,
    decision: Decision,
    *,
    field: str,
    inherits_from: Decision | None,
    stored_types: set[str],
) -> None:
    """Refuse a decision that names things that do not exist or cannot print.

    ``inherits_from`` is the default a null printer takes its printer and sheet type from
    (``None`` for the default itself). A sheet type that is archived is refused unless it is
    already part of what this write replaces (``stored_types``): a stored one is only warned
    about by the tester.
    """
    layout = decision.layout
    if layout is None:
        # A source of styles has a default without a layout: the kind's own style (the preset).
        if inherits_from is None and source.layout_kind != "kept_style":
            raise _refuse(RuleValidationError("The default needs a layout."), f"{field}.layout")
    elif not _offers(source, layout):
        raise _refuse(LayoutNotOfferedError(), f"{field}.layout")
    printer: Printer | None = None
    if decision.printer is not None:
        printer = await printers_repo.get_by_slug(session, decision.printer)
        if printer is None:
            raise _refuse(UnknownPrinterError(), f"{field}.printer")
    if decision.sheet_type is not None:
        sheet_type = await sheet_types_repo.get_by_key(session, decision.sheet_type)
        if sheet_type is None:
            raise _refuse(UnknownSheetTypeError(), f"{field}.sheet_type")
        if sheet_type.archived_at is not None and decision.sheet_type not in stored_types:
            raise _refuse(SheetTypeArchivedError(), f"{field}.sheet_type")
    if decision.target != "print_now":
        return
    # The printer and sheet type the decision ends up with: a printer is never paired with
    # another target's sheet type (R-281-13), the same rule ``resolve`` applies.
    if decision.printer is not None or inherits_from is None:
        slug, sheet = decision.printer, decision.sheet_type
    else:
        slug, sheet = inherits_from.printer, inherits_from.sheet_type
    if slug is not None and sheet is None:
        if printer is None or printer.slug != slug:
            printer = await printers_repo.get_by_slug(session, slug)
        if printer is not None and is_page_printer(printer):
            raise _refuse(SheetTypeRequiredError(), f"{field}.sheet_type")


async def put_default(
    session: AsyncSession, integration: str, *, version: int, decision: Decision
) -> None:
    source = source_of(integration)
    row = await _begin(session, integration, version)
    stored = _sheet_types_of([row.decision]) if row.decision is not None else set()
    await _check_decision(
        session, source, decision, field="decision", inherits_from=None, stored_types=stored
    )
    row.decision = decision.model_dump(mode="json")
    _bump(row)


async def _check_rule(
    session: AsyncSession,
    source: RuleSource,
    integration: str,
    *,
    conditions: Sequence[Condition] | None,
    outcome: SkipOutcome | PrintOutcome | None,
    stored_types: set[str],
) -> None:
    """Check what the write sends; what it leaves untouched is not re-checked (a rule saved
    while a printer existed can still be switched off after the printer was removed)."""
    if conditions is not None:
        _check_conditions(source, conditions)
    if not isinstance(outcome, PrintOutcome):
        return
    default = (await load_rule_set(session, integration)).default
    for index, decision in enumerate(outcome.decisions):
        await _check_decision(
            session,
            source,
            decision,
            field=f"rule.outcome.decisions[{index}]",
            inherits_from=default,
            stored_types=stored_types,
        )


async def _rule_ids(session: AsyncSession, integration: str) -> list[UUID]:
    rows = await session.execute(
        select(col(PrintRule.id))
        .where(col(PrintRule.integration) == integration)
        .order_by(col(PrintRule.position))
    )
    return list(rows.scalars().all())


async def create_rule(
    session: AsyncSession, integration: str, *, version: int, body: RuleBody
) -> UUID:
    source = source_of(integration)
    row = await _begin(session, integration, version)
    ids = await _rule_ids(session, integration)
    if len(ids) >= MAX_RULES:
        raise TooManyRulesError
    await _check_rule(
        session,
        source,
        integration,
        conditions=body.conditions,
        outcome=body.outcome,
        stored_types=set(),
    )
    rule_id = uuid4()
    session.add(
        PrintRule(
            id=rule_id,
            integration=integration,
            position=len(ids),
            name=body.name,
            enabled=body.enabled,
            conditions=[c.model_dump(mode="json") for c in body.conditions],
            outcome=body.outcome.model_dump(mode="json"),
            source="user",
        )
    )
    await session.flush()
    if body.position is not None and body.position < len(ids):
        order = [*ids[: body.position], rule_id, *ids[body.position :]]
        await reorder_rules(session, integration, order)
    _bump(row)
    return rule_id


async def _stored_rule(session: AsyncSession, integration: str, rule_id: UUID) -> Rule:
    for rule in (await load_rule_set(session, integration)).rules:
        if rule.id == rule_id:
            return rule
    raise RuleNotFoundError


async def patch_rule(
    session: AsyncSession,
    integration: str,
    rule_id: UUID,
    *,
    version: int,
    body: RulePatchBody,
) -> None:
    source = source_of(integration)
    row = await _begin(session, integration, version)
    stored = await _stored_rule(session, integration, rule_id)
    sent = body.model_fields_set
    conditions = body.conditions if "conditions" in sent else None
    outcome = body.outcome if "outcome" in sent else None
    stored_types = (
        _sheet_types_of(stored.outcome.decisions)
        if isinstance(stored.outcome, PrintOutcome)
        else set()
    )
    await _check_rule(
        session,
        source,
        integration,
        conditions=conditions,
        outcome=outcome,
        stored_types=stored_types,
    )
    rule_row = await session.get(PrintRule, rule_id, populate_existing=True)
    if rule_row is None:  # pragma: no cover - the lock holds it
        raise RuleNotFoundError
    if "name" in sent:
        rule_row.name = body.name
    if "enabled" in sent and body.enabled is not None:
        rule_row.enabled = body.enabled
    if conditions is not None:
        rule_row.conditions = [c.model_dump(mode="json") for c in conditions]
    if outcome is not None:
        rule_row.outcome = outcome.model_dump(mode="json")
    rule_row.version += 1
    rule_row.updated_at = _now()
    await session.flush()
    if body.position is not None:
        ids = await _rule_ids(session, integration)
        ids.remove(rule_id)
        ids.insert(min(body.position, len(ids)), rule_id)
        await reorder_rules(session, integration, ids)
    _bump(row)


async def delete_rule(
    session: AsyncSession, integration: str, rule_id: UUID, *, version: int
) -> None:
    source_of(integration)
    row = await _begin(session, integration, version)
    ids = await _rule_ids(session, integration)
    if rule_id not in ids:
        raise RuleNotFoundError
    await session.execute(delete(PrintRule).where(col(PrintRule.id) == rule_id))
    await reorder_rules(session, integration, [i for i in ids if i != rule_id])
    _bump(row)


async def set_order(
    session: AsyncSession, integration: str, *, version: int, ids: Sequence[UUID]
) -> None:
    source_of(integration)
    row = await _begin(session, integration, version)
    await reorder_rules(session, integration, ids)
    _bump(row)


__all__ = [
    "IntegrationNotFoundError",
    "RuleNotFoundError",
    "RulesChangedError",
    "TooManyRulesError",
    "create_rule",
    "delete_rule",
    "patch_rule",
    "put_default",
    "set_order",
    "source_of",
]
