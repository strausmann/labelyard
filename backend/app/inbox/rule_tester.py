# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The rule tester (P3 Task 13, spec 7.6): evaluate a sample against the stored rules, read-only.

It runs the receiver's code: the source's ``extract_properties`` for a payload, then
``select_rule``/``evaluate``/``resolve`` of the rule engine. It writes nothing, prints nothing
and parks nothing. The sample is untrusted: a ``properties`` sample is cut down to the properties
the source declares, text is bounded, and nothing else of the sample is echoed.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.inbox.layouts import classic_content_type_of
from app.inbox.rules import (
    IntegrationNotFoundError,
    PrintOutcome,
    ResolvedDecision,
    RuleValidationError,
    evaluate,
    first_failing_condition,
    first_unevaluable_condition,
    load_rule_set,
    resolve,
    select_rule,
    source_of,
    unreachable_rules,
)
from app.inbox.sources import RuleSource, declared_properties
from app.integrations.links import SettingsLike
from app.models.printer import Printer, is_page_printer
from app.models.printer_status_cache import PrinterStatusCache
from app.repositories import printers as printers_repo
from app.repositories import sheet_types as sheet_types_repo
from app.schemas.print_rules import (
    FailingConditionRead,
    TesterDecisionRead,
    TesterResultRead,
    TesterRuleRead,
    TesterWarningRead,
    TesterWinnerRead,
)
from app.services.tape_status import read_tape_status


async def _cached_tape_mm(session: AsyncSession, printer: Printer) -> int | None:
    """The tape width in the printer's cached status, ``None`` when none is known."""
    row = await session.get(PrinterStatusCache, printer.id)
    width = read_tape_status((row.parsed if row is not None else None) or {}).get("loaded_tape_mm")
    return width if isinstance(width, int) else None


def _words(
    decision: ResolvedDecision, printer: Printer | None, *, copies_chosen_in: str | None = None
) -> str:
    where = (
        f"on {printer.name}"
        if printer is not None
        else "on the first enabled tape printer"
        if decision.target == "print_now"
        else ""
    )
    if decision.target == "print_now":
        action = f"Print now {where}"
        if decision.sheet_type:
            action += f", sheet type {decision.sheet_type}"
    else:
        action = "Park in the inbox" + (f" for {printer.name}" if printer is not None else "")
    layout = classic_content_type_of(decision.layout)
    parts = [action]
    if layout:
        parts.append(f"layout {layout}")
    elif decision.layout and decision.layout.get("kind") == "kept_style":
        parts.append(f"style {decision.layout.get('style')}")
    if copies_chosen_in is not None:
        parts.append(f"copies as chosen in {copies_chosen_in}")
    else:
        parts.append(f"{decision.copies} {'copy' if decision.copies == 1 else 'copies'}")
    return ", ".join(parts)


def _layout_offered(source: RuleSource, layout: dict[str, Any] | None) -> bool:
    """Whether the source offers ``layout``: its kind, and one of its content types or styles.

    A Kept decision may name no layout (it prints in the kind's style), so ``None`` is offered
    to a source of styles."""
    if layout is None:
        return source.layout_kind == "kept_style"
    if layout.get("kind") != source.layout_kind:
        return False
    if source.layout_kind == "kept_style":
        return layout.get("style") in source.styles
    return layout.get("content_type") in source.content_types


async def _decision_checks(
    session: AsyncSession, source: RuleSource, resolved: list[ResolvedDecision]
) -> tuple[list[TesterDecisionRead], list[TesterWarningRead]]:
    decisions: list[TesterDecisionRead] = []
    warnings: list[TesterWarningRead] = []
    printers: dict[str, Printer | None] = {}
    for index, decision in enumerate(resolved):
        printer: Printer | None = None
        if decision.printer is not None:
            if decision.printer not in printers:
                printers[decision.printer] = await printers_repo.get_by_slug(
                    session, decision.printer
                )
            printer = printers[decision.printer]
            if printer is None:
                warnings.append(TesterWarningRead(code="printer_missing", decision_index=index))
            elif not printer.enabled and decision.target == "print_now":
                warnings.append(TesterWarningRead(code="printer_disabled", decision_index=index))
            elif (
                printer.enabled
                and decision.target == "print_now"
                and is_page_printer(printer)
                and not await _sheet_type_usable(session, decision.sheet_type)
            ):
                warnings.append(
                    TesterWarningRead(code="sheet_type_unavailable", decision_index=index)
                )
        if not _layout_offered(source, decision.layout):
            warnings.append(TesterWarningRead(code="layout_unknown", decision_index=index))
        decisions.append(
            TesterDecisionRead(
                target=decision.target,
                printer=decision.printer,
                printer_name=printer.name if printer is not None else None,
                sheet_type=decision.sheet_type,
                layout=decision.layout,
                cut=decision.cut,
                copies=decision.copies,
                summary=_words(
                    decision,
                    printer,
                    copies_chosen_in=source.display_name if source.copies_from_source else None,
                ),
            )
        )
    return decisions, warnings


async def _sheet_type_usable(session: AsyncSession, key: str | None) -> bool:
    if key is None:
        return False
    row = await sheet_types_repo.get_by_key(session, key)
    return row is not None and row.archived_at is None


async def run_test(
    session: AsyncSession,
    integration: str,
    *,
    properties: dict[str, Any] | None,
    payload: Any,
    store: SettingsLike | None = None,
) -> TesterResultRead:
    try:
        source = source_of(integration)
    except IntegrationNotFoundError:
        error = RuleValidationError("The integration is not known.")
        error.detail = {"field": "integration"}
        raise error from None
    if properties is not None:
        props = declared_properties(source, properties)
    else:
        props = declared_properties(source, source.extract_properties(payload))
    rule_set = await load_rule_set(session, integration)
    # A stored operator its property's type no longer allows cannot be evaluated: like the
    # receiver, the test skips that rule (it never matches) and warns, rather than refusing.
    broken = {
        rule.id: index
        for rule in rule_set.rules
        if (index := first_unevaluable_condition(source, rule)) is not None
    }
    evaluable = replace(rule_set, rules=[r for r in rule_set.rules if r.id not in broken])
    winner = select_rule(evaluable, props)
    outcome = evaluate(evaluable, props)
    hidden = unreachable_rules(rule_set.rules)
    rules: list[TesterRuleRead] = []
    for rule in sorted(rule_set.rules, key=lambda r: r.position):
        failing = (
            broken[rule.id] if rule.id in broken else first_failing_condition(source, rule, props)
        )
        rules.append(
            TesterRuleRead(
                id=rule.id,
                position=rule.position,
                name=rule.name,
                enabled=rule.enabled,
                matched=rule.enabled and failing is None,
                first_failing=(
                    None
                    if failing is None
                    else FailingConditionRead(
                        index=failing,
                        property=rule.conditions[failing].property,
                        op=rule.conditions[failing].op,
                    )
                ),
                unreachable=rule.id in hidden,
            )
        )
    resolved = resolve(outcome, rule_set.default)
    decisions, warnings = await _decision_checks(session, source, resolved)
    warnings.extend(
        TesterWarningRead(code="rule_unreachable", rule_id=rule.id)
        for rule in sorted(rule_set.rules, key=lambda r: r.position)
        if rule.id in hidden
    )
    warnings.extend(
        TesterWarningRead(code="rule_unevaluable", rule_id=rule.id)
        for rule in sorted(rule_set.rules, key=lambda r: r.position)
        if rule.id in broken
    )
    # The label is answered for a tested payload only (a properties sample has no body to draw).
    # Each decision is previewed on its own: its layout fits its own content type, and a print now
    # to a tape printer is refused without a QR code exactly like the executor does (a page
    # printer is not; no printer means the first tape printer).
    label = None
    label_content_type: str | None = None
    blocked = False
    if source.preview is not None and properties is None and resolved:
        # The printer of a print now, and the tape it holds (the cached status, nothing asks the
        # printer): the variant that prints on that tape decides whether the address is needed.
        printers = [
            await printers_repo.get_by_slug(session, d.printer)
            if d.target == "print_now" and d.printer is not None
            else None
            for d in resolved
        ]
        tapes = [
            await _cached_tape_mm(session, printer)
            if printer is not None and not is_page_printer(printer)
            else None
            for printer in printers
        ]
        previews = [
            source.preview(payload, d, store, tape) for d, tape in zip(resolved, tapes, strict=True)
        ]
        label = previews[0].label
        first_now: str | None = None
        for index, (d, preview) in enumerate(zip(resolved, previews, strict=True)):
            decisions[index].content_type = preview.content_type
            if d.target != "print_now":
                continue
            if first_now is None:
                first_now = preview.content_type
            printer = printers[index]
            on_page = printer is not None and is_page_printer(printer)
            if preview.blocked is not None and not on_page and (d.printer is None or printer):
                blocked = True
        label_content_type = first_now or previews[0].content_type
    return TesterResultRead(
        integration=integration,
        properties=props,
        rules=rules,
        winner=TesterWinnerRead(
            kind="default" if winner is None else "rule",
            rule_id=None if winner is None else winner.id,
        ),
        outcome="print" if isinstance(outcome, PrintOutcome) else "skip",
        decisions=decisions,
        warnings=warnings,
        label=label,
        label_content_type=label_content_type,
        label_blocked="web_address_required" if blocked else None,
    )
