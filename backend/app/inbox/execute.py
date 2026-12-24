# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The source-neutral part of executing the decisions of a rule set (P5a Task 1).

Moved out of ``grocy_execute`` unchanged so the Kept webhook can use it: the tolerant rule choice
(``choose``, ``decide``), the answer's ``combine`` and ``prepare``, which runs the checks of every
``print_now`` decision before anything is stored (a 503 or 403 leaves no line and no job behind).
The two 503 answers of ``prepare`` carry the caller's own codes and sentences (``RefusalTexts``):
the webhook's caller forwards the message to its user, so it names no printer and no key.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import AuthContext, check_printer_access
from app.inbox.default_printer import resolve_default_printer_id
from app.inbox.rules import (
    PrintOutcome,
    ResolvedDecision,
    Rule,
    RuleSet,
    RuleValidationError,
    SkipOutcome,
    first_failing_condition,
    resolve,
)
from app.inbox.sources import RULE_SOURCES
from app.models.printer import Printer, is_page_printer
from app.repositories import printers as printers_repo
from app.repositories import sheet_types as types_repo

logger = logging.getLogger(__name__)

Outcome = Literal["printed", "parked", "mixed", "skipped", "duplicate", "rejected"]


def error(http_status: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=http_status, detail={"error_code": code, "error_message": message}
    )


@dataclass(frozen=True)
class RefusalTexts:
    """The code and sentence of each 503 of ``prepare``, chosen by the webhook that calls it."""

    printer_code: str
    printer_text: str
    sheet_code: str
    sheet_text: str


@dataclass(frozen=True)
class TapeTarget:
    """A tape printer: its ``PrintService`` prints the label (R-281-11)."""

    service: Any


@dataclass(frozen=True)
class PageTarget:
    """A page printer and the sheet type its labels go onto (R-281-13)."""

    printer: Printer
    sheet_type: str


@dataclass(frozen=True)
class PreparedDecision:
    """A resolved decision with what executing it needs, checked beforehand."""

    decision: ResolvedDecision
    rule_id: UUID | None
    target: TapeTarget | PageTarget | None = None
    """The print target of a ``print_now`` decision, after every check."""
    intended_printer_id: UUID | None = None
    """The printer an ``inbox`` decision names, when it exists (informational)."""


@dataclass(frozen=True)
class ExecutionResult:
    outcome: Outcome
    item_ids: list[UUID]
    job_ids: list[UUID]
    reason: str | None = None
    """``hub_stopping`` when the stop signal ended the copies after some of them were queued
    (what is queued prints after the restart); ``None`` otherwise."""

    @property
    def job_id(self) -> UUID | None:
        return self.job_ids[0] if self.job_ids else None


# --- choosing ---------------------------------------------------------------------------------


def choose(rule_set: RuleSet, properties: dict[str, Any]) -> Rule | None:
    """The first enabled rule whose conditions all hold; an unreadable rule is skipped."""
    # The real guard against a corrupt row is ``load_rule_set(..., skip_corrupt=True)``: an
    # unreadable rule never gets here. This only covers a rule that loads but cannot be evaluated.
    source = RULE_SOURCES[rule_set.integration]
    for rule in sorted(rule_set.rules, key=lambda r: r.position):
        if not rule.enabled:
            continue
        try:
            failing = first_failing_condition(source, rule, properties)
        except (RuleValidationError, TypeError, ValueError):  # a stored operator the type lacks
            logger.warning("print rule %s cannot be evaluated and was skipped", rule.id)
            continue
        if failing is None:
            return rule
    return None


def decide(
    rule_set: RuleSet, properties: dict[str, Any]
) -> tuple[UUID | None, list[ResolvedDecision], bool]:
    """``(winning rule id, resolved decisions, skipped)``; the default when no rule matches."""
    rule = choose(rule_set, properties)
    outcome: SkipOutcome | PrintOutcome = (
        rule.outcome if rule is not None else PrintOutcome(decisions=[rule_set.default])
    )
    return (
        rule.id if rule is not None else None,
        resolve(outcome, rule_set.default),
        isinstance(outcome, SkipOutcome),
    )


def combine(*, printed: bool, parked: bool, duplicate: bool) -> Outcome:
    """The answer's ``outcome``: what happened in this call."""
    if printed and parked:
        return "mixed"
    if printed:
        return "printed"
    if parked:
        return "parked"
    return "duplicate" if duplicate else "rejected"


# --- preparing ---------------------------------------------------------------------------------


async def _print_target(
    request: Request,
    session: AsyncSession,
    auth: AuthContext,
    decision: ResolvedDecision,
    texts: RefusalTexts,
) -> TapeTarget | PageTarget:
    """The decision's target, after the access check (R-281-8, 2; R-281-14)."""

    def unavailable() -> HTTPException:
        return error(status.HTTP_503_SERVICE_UNAVAILABLE, texts.printer_code, texts.printer_text)

    printer: Printer | None = None
    if decision.printer is not None:
        printer = await printers_repo.get_by_slug(session, decision.printer)
        if printer is None:
            raise unavailable()  # before the access check: reveals nothing about printers
        printer_id: UUID = printer.id
    else:
        printer_id = UUID(await resolve_default_printer_id(session))
    check_printer_access(auth, printer_id, default_printer=True)
    if printer is not None and not printer.enabled:
        raise unavailable()
    if printer is not None and is_page_printer(printer):
        # Checked at request time: the rule set knows no other entities (R-281-14).
        known = (
            None
            if decision.sheet_type is None
            else await types_repo.get_by_key(session, decision.sheet_type)
        )
        if decision.sheet_type is None or known is None or known.archived_at is not None:
            raise error(status.HTTP_503_SERVICE_UNAVAILABLE, texts.sheet_code, texts.sheet_text)
        return PageTarget(printer=printer, sheet_type=decision.sheet_type)
    service = request.app.state.printer_runtime.print_service_for(printer_id)
    if service is None:
        raise unavailable()
    return TapeTarget(service=service)


async def prepare(
    request: Request,
    session: AsyncSession,
    auth: AuthContext,
    decisions: list[ResolvedDecision],
    *,
    rule_id: UUID | None,
    texts: RefusalTexts,
) -> list[PreparedDecision]:
    """Run the checks of every ``print_now`` decision first; the first failure raises.

    Nothing has been stored yet, so a 503 or 403 leaves no line and no job behind.
    """
    prepared: list[PreparedDecision] = []
    for decision in decisions:
        if decision.target == "print_now":
            target = await _print_target(request, session, auth, decision, texts)
            prepared.append(PreparedDecision(decision, rule_id, target=target))
            continue
        printer = (
            await printers_repo.get_by_slug(session, decision.printer)
            if decision.printer is not None
            else None
        )
        prepared.append(
            PreparedDecision(
                decision, rule_id, intended_printer_id=printer.id if printer is not None else None
            )
        )
    return prepared
