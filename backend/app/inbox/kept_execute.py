# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Execute one Kept label delivery through the Kept rule set (1.9.0 P5a, #489, spec 6.3, 6.4, 8).

``process_delivery`` runs after the signature, the delivery id and the payload were checked. It
holds the delivery locks (:class:`~app.integrations.kept.once.DeliveryLocks`) from the first read
of its delivery to the answer, then, in this order:

1. resolves the delivery (``d0``) the request belongs to through the signed message or the
   delivery id, records its own signed-message alias and decides what an open delivery does
   (duplicate, rules changed, resume): the answers that need no cap and no printer;
2. takes the cap token (once per run), runs the ``prepare`` checks of every print-now decision,
   and checks the web address of a roll or tape print, all before anything is stored;
3. creates the delivery (``reserve``) when none exists;
4. runs the expected units in order, each claimed before its effect: one park unit (all lines and
   the unit's final row in one write transaction) and one print unit per decision and copy;
5. finalises the delivery when it is complete and answers.

A unit is released only on an ``Exception`` raised before its accept call returned. Once the accept
returned, or on any ``BaseException`` (cancellation) after the unit row exists, the unit stays
reserved or final, so a retry cannot print it twice. An exception after ``finalize_delivery`` is
logged and swallowed, never released. No answer, log line or call-log reason carries a body field,
a header or an id.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.kept_signature import VerifiedDelivery, kept_error
from app.api.webhook_call_log import record as record_call
from app.auth.dependencies import kept_webhook_context
from app.inbox.default_printer import resolve_default_printer_id
from app.inbox.events import inbox_summary, publish_changed
from app.inbox.execute import (
    PageTarget,
    PreparedDecision,
    RefusalTexts,
    TapeTarget,
    combine,
    decide,
    prepare,
)
from app.inbox.rules import ResolvedDecision, RuleSet, load_rule_set
from app.inbox.safe_log import log_failure
from app.inbox.service import InboxFullError, InboxLimits, NewLabelLine, add_label_line
from app.inbox.snapshot import to_snapshot
from app.inbox.sources import RULE_SOURCES, declared_properties
from app.integrations.kept import once
from app.integrations.kept.label import (
    decision_content_type,
    kept_defaults_of,
    label_defaults_for,
    label_from_payload,
    needs_web_address,
    park_layout,
    print_form,
)
from app.integrations.registry import IntegrationRegistry
from app.repositories.write_lock import write_transaction
from app.schemas.content_type import ContentType, has_qr
from app.schemas.kept_label import KeptLabelPayload, copies_for_line
from app.schemas.label_data import LabelDefaults
from app.schemas.print_request import PrintOptions, RawLabelData
from app.services.errors import (
    HUB_STOPPING_CODE,
    HUB_STOPPING_MESSAGE,
    HUB_STOPPING_RETRY_AFTER_S,
    HubStoppingError,
    WebAddressRequiredError,
)
from app.services.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)

SOURCE_APP = "kept"
CAP_KEY = "kept-webhook"
CAP_PER_MINUTE = 120
"""Accepted deliveries per minute for the whole hub (spec B3); a constant, not a setting."""
DEFAULT_CONTENT_TYPE = "qr_three_lines"
_ATTEMPTS = 5
"""Resolve rounds of one run: a lost creation race repeats from the alias step."""

cap_limiter = RateLimiter()
"""The hub-wide cap of Kept deliveries: one bucket, key ``CAP_KEY``. A module singleton."""

KEPT_TEXTS = RefusalTexts(
    # Never names the printer or the key: Kept shows only the status next to its message.
    printer_code="kept_label_printer_unavailable",
    printer_text="The printer for this Kept label is not available.",
    sheet_code="kept_label_sheet_type_unavailable",
    sheet_text="The sheet type for Kept labels is not set, unknown or archived in Labelyard.",
)

_RULES_CHANGED = (
    "The rules changed after part of this label was printed; print the label again from Kept."
)
_INCOMPLETE = "A label of this print may be missing; print it again from Kept."


@dataclass(frozen=True)
class DeliveryResult:
    """What one delivery did: ``duplicate`` answers ``200``, every other outcome ``202``."""

    outcome: Literal["printed", "parked", "mixed", "skipped", "duplicate"]
    item_ids: list[UUID]
    job_ids: list[UUID]


@dataclass
class _Run:
    """The mutable facts of one run that the ``finally`` and the answer read."""

    cap_taken: bool = False
    claimed: int = 0
    parked_event: tuple[list[UUID], Literal["added", "updated"], int] | None = None
    results: dict[str, tuple[list[UUID], list[UUID]]] = field(default_factory=dict)
    accepted_jobs: list[UUID] = field(default_factory=list)
    """Jobs accepted by this run whose unit row is not final yet (a finalise that failed)."""

    def took_effect(self) -> bool:
        """Did any unit of this delivery already do its work (this run or an earlier one)?"""
        return bool(self.results) or bool(self.accepted_jobs)

    def ids(self) -> tuple[list[UUID], list[UUID]]:
        """The inbox lines and jobs this delivery created so far, for the call log."""
        items = [i for ids, _ in self.results.values() for i in ids]
        jobs = [j for _, ids in self.results.values() for j in ids]
        jobs += [j for j in self.accepted_jobs if j not in jobs]
        return items, jobs


# --- small helpers -----------------------------------------------------------------------------


def _refuse(
    request: Request,
    http_status: int,
    code: str,
    message: str,
    reason: str,
    *,
    headers: dict[str, str] | None = None,
) -> HTTPException:
    """The fixed-text refusal of the route; the finer ``reason`` goes to the call log only."""
    record_call(request, outcome="rejected", reason=reason)
    error = kept_error(http_status, code, message)
    if headers:
        error.headers = headers
    return error


def _incomplete(request: Request, run: _Run) -> HTTPException:
    """``409 kept_delivery_incomplete``; the call log lists what this delivery already did."""
    items, jobs = run.ids()
    record_call(request, inbox_item_ids=items, job_ids=jobs)
    return _refuse(
        request,
        status.HTTP_409_CONFLICT,
        "kept_delivery_incomplete",
        _INCOMPLETE,
        "delivery_incomplete",
    )


ADMISSION = 1
"""Deliveries worked on at the same time (one process). A delivery writes in about a dozen short
transactions and SQLite lets one writer in at a time, waking its waiters in no fixed order, so a
burst of deliveries all writing at once starves one writer past the 5 s busy timeout (``database
is locked``, a 500).

The gate comes before the first database access: the first query (the duplicate lookup) checks a
pooled connection out, and the request session keeps it until the request ends, so a delivery
that waited with its session already open would hold a connection and a place in the pool while it
waits. Waiting outside holds neither a connection nor a lock."""

ADMISSION_WAIT_S = 1.5
"""The longest a delivery waits for a place. The answer budget is 5 s (spec 6.1) and Kept gives up
after 10 s; a later answer would show Kept an error for a label that printed anyway, and a new
Try again would then print it twice. Past this the delivery answers 429 with nothing stored. The
rest of the budget is for the admitted delivery's own work, which took up to about 2.5 s for the
last of 30 deliveries sent at once (measured)."""

ADMISSION_RETRY_AFTER_S = 2

EARLY_TAPE_READ_S = 0.8
"""The longest the address check waits for a printer's loaded tape. The read is an early hint: a
tape that cannot be read leaves the decision to the deferred job (ADR 0090), so it must not keep
the admission place for the seconds an SNMP query takes against a printer that does not answer
(a place held that long turns the next deliveries into 429s). A read that ran out of time counts
as unknown."""

EARLY_TAPE_MEMORY_S = 15.0
"""How long a printer whose read ran out of time is not asked again. Without it every delivery
would spend ``EARLY_TAPE_READ_S`` on the same silent printer."""


def _silent_printers(request: Request) -> dict[object, float]:
    """The printers whose early tape read timed out, with when they are asked again."""
    state = request.app.state
    memory: dict[object, float] | None = getattr(state, "kept_silent_printers", None)
    if memory is None:
        memory = state.kept_silent_printers = {}
    return memory


async def early_tape_mm(request: Request, service: Any, seen: dict[int, int | None]) -> int | None:
    """The tape loaded in ``service``'s printer for the address check, or ``None`` when unknown.

    At most one read per printer and delivery (``seen``), bounded by ``EARLY_TAPE_READ_S``, and
    a printer that was silent a moment ago is not asked at all (``EARLY_TAPE_MEMORY_S``)."""
    if id(service) in seen:
        return seen[id(service)]
    memory = _silent_printers(request)
    printer = getattr(service, "_printer_id", None) or id(service)
    now = time.monotonic()
    tape_mm: int | None = None
    if memory.get(printer, 0.0) <= now:
        memory.pop(printer, None)
        try:
            async with asyncio.timeout(EARLY_TAPE_READ_S):
                tape_mm = await service.loaded_tape_mm()
        except TimeoutError:
            memory[printer] = time.monotonic() + EARLY_TAPE_MEMORY_S
    seen[id(service)] = tape_mm
    return tape_mm


def _stopping(request: Request) -> HTTPException:
    """The answer of a delivery the stop refuses, at the door or later at the print queue."""
    return _refuse(
        request,
        status.HTTP_503_SERVICE_UNAVAILABLE,
        HUB_STOPPING_CODE,
        HUB_STOPPING_MESSAGE,
        "hub_stopping",
        headers={"Retry-After": str(HUB_STOPPING_RETRY_AFTER_S)},
    )


@asynccontextmanager
async def admission(request: Request) -> AsyncIterator[None]:
    """A place among the ``ADMISSION`` deliveries worked on at once, after the signature check.

    Waits at most ``ADMISSION_WAIT_S``, then raises ``429 rate_limit_exceeded`` (``Retry-After``,
    call-log reason ``admission_busy``): nothing was stored and no cap token was taken.

    From the stop signal on a delivery is refused at the door, ``503 hub_stopping`` with
    ``Retry-After`` (call-log reason ``hub_stopping``): nothing is stored or printed, and the
    delivery is not remembered, so Kept's Try again after the restart is a new print, not a
    duplicate (1.9.0 P4, #151).
    """
    state = request.app.state
    queue = getattr(state, "print_queue", None)
    if queue is not None and getattr(queue, "draining", False) is True:
        raise _stopping(request)
    gate: asyncio.Semaphore | None = getattr(state, "kept_admission", None)
    if gate is None:
        gate = state.kept_admission = asyncio.Semaphore(ADMISSION)
    try:
        async with asyncio.timeout(ADMISSION_WAIT_S):
            await gate.acquire()
    except TimeoutError:
        raise _refuse(
            request,
            status.HTTP_429_TOO_MANY_REQUESTS,
            "rate_limit_exceeded",
            "Too many labels at once; try again shortly.",
            "admission_busy",
            headers={"Retry-After": str(ADMISSION_RETRY_AFTER_S)},
        ) from None
    try:
        yield
    finally:
        gate.release()


def _locks(request: Request) -> once.DeliveryLocks:
    state = request.app.state
    locks: once.DeliveryLocks | None = getattr(state, "kept_delivery_locks", None)
    if locks is None:
        locks = state.kept_delivery_locks = once.DeliveryLocks()
    return locks


def _text_of(value: object) -> str | None:
    return value if isinstance(value, str) and 0 < len(value) <= 200 else None


def binding_of(raw: bytes, payload: KeptLabelPayload) -> str:
    """What the unsigned delivery id is bound to: ``location id | kind | target id``.

    Read from the signed body (its ``location.id`` and ``id``; the schema does not declare them,
    so they are never stored). A body without them falls back to the short code as the target
    and an empty location, which still separates the targets of one location.
    """
    try:
        document = json.loads(raw)
    except ValueError:
        document = None
    body: dict[str, Any] = document if isinstance(document, dict) else {}
    location = body.get("location")
    location_id = _text_of(location.get("id")) if isinstance(location, dict) else None
    target_id = _text_of(body.get("id")) or payload.short_code
    return once.delivery_binding(location_id or "", payload.kind, target_id)


def _form_of(
    request: Request,
    decision: ResolvedDecision,
    label: RawLabelData,
    lines: tuple[str, str, str],
    defaults: LabelDefaults,
) -> tuple[ContentType, RawLabelData]:
    """What the decision prints: its content type and the label with the decision's layout (else
    the kind's style and direction) applied to the facts (``print_form``, the one rule of every
    print path). A stored ``content_type`` layout prints as stored; an item without facts prints
    its generic label from its lines."""
    content_type, printed = print_form(decision.layout, label, request.app.state.settings_store)
    if content_type is not ContentType.KEPT_LABEL:
        # The generic label is fitted to the lines the item has, as P5a did.
        content_type = ContentType(decision_content_type(decision.layout, lines, defaults, None))
    return content_type, printed


async def _default_printer_id(session: AsyncSession) -> str:
    """The default tape printer for the fingerprint; ``none`` when there is none (park only)."""
    try:
        return await resolve_default_printer_id(session)
    except HTTPException:
        return "none"


def _take_cap(request: Request, run: _Run) -> None:
    """Consume one cap token, once per run (a lost creation race repeats the run)."""
    if run.cap_taken:
        return
    allowed, retry_after = cap_limiter.check_and_consume_with_retry_after(
        CAP_KEY, limit_per_minute=CAP_PER_MINUTE
    )
    if not allowed:
        raise _refuse(
            request,
            status.HTTP_429_TOO_MANY_REQUESTS,
            "rate_limit_exceeded",
            "Too many labels at once; try again shortly.",
            "rate_limited",
            headers={"Retry-After": str(retry_after)},
        )
    run.cap_taken = True


async def _prepared(
    request: Request,
    session: AsyncSession,
    decisions: list[ResolvedDecision],
    *,
    rule_id: UUID | None,
    label: RawLabelData,
    lines: tuple[str, str, str],
    defaults: LabelDefaults,
) -> list[PreparedDecision]:
    """``prepare`` plus the web-address check of a roll or tape print, before anything is stored."""
    auth = kept_webhook_context(request.client.host if request.client else "")
    try:
        prepared = await prepare(
            request, session, auth, decisions, rule_id=rule_id, texts=KEPT_TEXTS
        )
    except HTTPException as refused:
        detail: object = refused.detail
        if isinstance(detail, dict):
            record_call(request, outcome="rejected", reason=str(detail.get("error_code")))
            raise
        # The generic "no enabled tape printer" answer of the shared default-printer lookup.
        raise _refuse(
            request,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            KEPT_TEXTS.printer_code,
            KEPT_TEXTS.printer_text,
            "kept_label_printer_unavailable",
        ) from None
    await session.commit()  # no read transaction stays open behind the writes

    async def check_web_address() -> None:
        if label.qr_payload is not None:
            return
        seen: dict[int, int | None] = {}
        for p in prepared:
            if not isinstance(p.target, TapeTarget):
                continue
            content_type, printed = _form_of(request, p.decision, label, lines, defaults)
            if content_type is ContentType.KEPT_LABEL:
                # The variant that prints depends on the tape: read it now, before anything is
                # reserved. A tape that cannot be read in time skips the check and the deferred
                # job decides at the tape it then finds (ADR 0090).
                tape_mm = await early_tape_mm(request, p.target.service, seen)
                needed = tape_mm is not None and needs_web_address(
                    content_type, printed.kept, tape_mm
                )
            else:
                needed = has_qr(content_type)
            if needed:
                raise WebAddressRequiredError("web address required")

    from app.api.routes.lookup import answered  # imported late: the routes import this module

    try:
        await answered(check_web_address())
    except HTTPException:
        record_call(request, outcome="rejected", reason="web_address_required")
        raise
    return prepared


# --- the units ---------------------------------------------------------------------------------


async def _park_unit(
    request: Request,
    session: AsyncSession,
    *,
    d0: str,
    parks: list[PreparedDecision],
    label: RawLabelData,
    lines: tuple[str, str, str],
    payload: KeptLabelPayload,
    defaults: LabelDefaults,
) -> tuple[list[UUID], Literal["added", "updated"], int]:
    """Park every ``inbox`` decision: all lines and the unit's final row in one transaction.

    The snapshot is the label without its QR payload: a parked line never holds a code, so the
    print path builds it from the web address as it is then (``stored_code_link``).
    """
    state = request.app.state
    limits = InboxLimits.from_store(state.settings_store)
    snapshot = to_snapshot(label).model_copy(update={"qr_payload": None})
    refreshable = IntegrationRegistry.get(SOURCE_APP).is_configured()
    copies = copies_for_line(payload)
    ids: list[UUID] = []
    merged_all = True
    reason: Literal["added", "updated"] = "updated"
    revision = 0
    async with write_transaction(session):
        for p in parks:
            content_type, _ = _form_of(request, p.decision, label, lines, defaults)
            kept_layout = (
                park_layout(
                    p.decision.layout,
                    label.kept,
                    kept_defaults_of(state.settings_store, payload.kind),
                )
                if content_type is ContentType.KEPT_LABEL
                else None
            )
            stored_layout = kept_layout or {
                "kind": "content_type",
                "content_type": content_type.value,
            }
            result = await add_label_line(
                session,
                NewLabelLine(
                    source_app=SOURCE_APP,
                    item_ref=payload.short_code,
                    layout=stored_layout,
                    snapshot=snapshot,
                    copies=copies,
                    refreshable=refreshable,
                    origin="webhook",
                    origin_detail=SOURCE_APP,
                    origin_rule_id=p.rule_id,
                    intended_printer_id=p.intended_printer_id,
                ),
                limits=limits,
            )
            if result.item_id not in ids:
                ids.append(result.item_id)
            revision = result.revision
            if result.outcome == "parked":
                reason = "added"
                merged_all = False
        await once.finalize_unit_locked(
            session, d0=d0, unit="park", item_ids=ids, job_ids=[], all_merged=merged_all
        )
        await session.commit()
    return ids, reason, revision


async def _print_accept(
    request: Request,
    p: PreparedDecision,
    *,
    label: RawLabelData,
    content_type: ContentType,
    payload: KeptLabelPayload,
    defaults: LabelDefaults,
) -> UUID:
    """One accepted print: a deferred job on a roll or tape, one cell on a page printer."""
    source_ip = request.client.host if request.client else None
    target = p.target
    if isinstance(target, PageTarget):
        sheet_job: UUID = await request.app.state.grocy_sheet_labels.accept(
            target.printer,
            sheet_type=target.sheet_type,
            raw=label,
            content_type=content_type,
            ref=payload.short_code,
            api_key_id=None,
            source_ip=source_ip,
            source=SOURCE_APP,
        )
        return sheet_job
    assert isinstance(target, TapeTarget)
    # A Kept label takes its direction from the facts and the tape (``kept_label_direction``);
    # the generic path of a stored ``content_type`` layout prints as rc.2 did: the kind's
    # direction (``auto`` is none) and its Classic preset.
    options = (
        PrintOptions()
        if content_type is ContentType.KEPT_LABEL
        else PrintOptions.model_validate(
            {
                "orientation": None if defaults.orientation == "auto" else defaults.orientation,
                "layout_preset": defaults.classic_layout_preset,
            }
        )
    )
    job: UUID = await target.service.accept_deferred_job(
        label,
        content_type=content_type,
        source_app=SOURCE_APP,
        api_key_id=None,
        source_ip=source_ip,
        options=options,
    )
    return job


async def _release(session: AsyncSession, d0: str, unit: str, run: _Run) -> None:
    """Release a unit that never took effect; it no longer counts as claimed (cap refund)."""
    try:
        if await once.release_unit(session, d0=d0, unit=unit):
            run.claimed -= 1
    except Exception as exc:
        log_failure(logger, "a Kept unit could not be released", exc=exc)


# --- the run -----------------------------------------------------------------------------------


async def process_delivery(
    request: Request,
    session: AsyncSession,
    verified: VerifiedDelivery,
    payload: KeptLabelPayload,
    *,
    on_rule: Callable[[UUID | None], None],
) -> DeliveryResult:
    """Everything after the payload is validated (spec 6.1 step 10 and 11, 6.3, 6.4).

    ``on_rule`` is told the deciding rule as soon as it is known, so a call refused afterwards is
    still logged with it. Raises the route's refusals (``HTTPException``).
    """
    delivery_id = request.headers.get("kept-delivery", "")
    binding = binding_of(verified.raw, payload)
    run = _Run()
    try:
        async with _locks(request).hold(delivery_id=delivery_id, digest=verified.digest) as held:
            return await _drive(
                request, session, verified, payload, on_rule, held, delivery_id, binding, run
            )
    except HTTPException:
        raise
    except Exception as exc:
        # An unexpected failure before or around the units: a fixed answer and a type-only log
        # line, never the framework's traceback. Nothing is released here: a request that got
        # this far created only aliases that must stay, and the units handle their own failures.
        log_failure(logger, "a Kept label delivery failed", exc=exc)
        raise _refuse(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "kept_label_failed",
            "The delivery could not be recorded.",
            "storage_failed",
        ) from None
    finally:
        # The token is given back whenever no unit was claimed: a duplicate, a refusal or an
        # unexpected exception before the first claim all leave nothing for the cap to pay for.
        if run.cap_taken and run.claimed == 0:
            cap_limiter.refund(CAP_KEY, 1)


async def _drive(
    request: Request,
    session: AsyncSession,
    verified: VerifiedDelivery,
    payload: KeptLabelPayload,
    on_rule: Callable[[UUID | None], None],
    held: once.HeldLocks,
    delivery_id: str,
    binding: str,
    run: _Run,
) -> DeliveryResult:
    digest = verified.digest
    settings = request.app.state.settings_store
    rule_set: RuleSet = await load_rule_set(session, SOURCE_APP, skip_corrupt=True)
    rules_version = str(rule_set.version)
    source = RULE_SOURCES[SOURCE_APP]
    # The same normalisation as the rule tester (``declared_properties``): one bound per property.
    rule_id, decisions, _skipped = decide(
        rule_set, declared_properties(source, source.extract_properties(payload))
    )
    on_rule(rule_id)
    label, lines = label_from_payload(payload, store=settings)
    defaults = label_defaults_for(settings, payload.kind, lines, has_facts=label.kept is not None)
    parks = [d for d in decisions if d.target == "inbox"]
    prints = [d for d in decisions if d.target == "print_now"]
    copies = copies_for_line(payload)
    fingerprint = once.fingerprint_of(decisions, await _default_printer_id(session))
    expected = once.ExpectedUnits(
        park=bool(parks), print_copies=tuple(copies for _ in prints), fingerprint=fingerprint
    )
    await session.commit()

    prepared: list[PreparedDecision] | None = None
    d0: str | None = None
    fresh = False
    for _attempt in range(_ATTEMPTS):
        found = await once.resolve(session, delivery_id=delivery_id, binding=binding, digest=digest)
        if found is not None:
            await held.lock_d0(found)
            # Re-resolve under the lock: another request may have changed what the aliases say.
            again = await once.resolve(
                session, delivery_id=delivery_id, binding=binding, digest=digest
            )
            if again is not None and again != found:
                await held.lock_d0(again)
                found = again
            if not await once.has_state(session, found):
                found = None  # an alias without a state row is none
        if found is not None:
            by_id = await once.resolved_by_delivery_id(
                session, delivery_id=delivery_id, binding=binding, digest=digest
            )
            await once.attach_digest(
                session,
                d0=found,
                digest=digest,
                delivery_id=delivery_id if by_id else None,
                binding=binding if by_id else None,
            )
            settled = await once.settle_open(
                session,
                d0=found,
                rules_version=rules_version,
                fingerprint=fingerprint,
                expected=expected,
            )
            if isinstance(settled, once.Duplicate):
                return DeliveryResult("duplicate", settled.item_ids, settled.job_ids)
            if isinstance(settled, once.RulesChanged):
                raise _refuse(
                    request,
                    status.HTTP_409_CONFLICT,
                    "kept_rules_changed",
                    _RULES_CHANGED,
                    "rules_changed_partial",
                )
            d0 = found
            expected = await once.expected_of(session, d0)
        _take_cap(request, run)
        if prepared is None:
            prepared = await _prepared(
                request,
                session,
                decisions,
                rule_id=rule_id,
                label=label,
                lines=lines,
                defaults=defaults,
            )
        if d0 is not None:
            break
        reserved = await once.reserve(
            session,
            delivery_id=delivery_id,
            binding=binding,
            digest=digest,
            rules_version=rules_version,
            expected=expected,
        )
        if isinstance(reserved, once.Created):
            d0 = reserved.d0
            fresh = True
            await held.lock_d0(d0)  # the creator holds its own delivery lock before any unit
            break
    if d0 is None or prepared is None:
        raise _refuse(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "kept_label_failed",
            "The delivery could not be recorded.",
            "storage_failed",
        )
    return await _run_units(
        request,
        session,
        d0,
        expected,
        prepared,
        payload,
        label,
        lines,
        defaults,
        delivery_id,
        run,
        fresh,
    )


async def _run_units(
    request: Request,
    session: AsyncSession,
    d0: str,
    expected: once.ExpectedUnits,
    prepared: list[PreparedDecision],
    payload: KeptLabelPayload,
    label: RawLabelData,
    lines: tuple[str, str, str],
    defaults: LabelDefaults,
    delivery_id: str,
    run: _Run,
    fresh: bool,
) -> DeliveryResult:
    parks = [p for p in prepared if p.decision.target == "inbox"]
    prints = [p for p in prepared if p.decision.target == "print_now"]
    incomplete = False
    done = False
    try:
        for name in expected.units():
            # Everything that can fail without touching storage is computed before the claim, so
            # a claimed unit is released by the ``try`` below or stays for a reason.
            p: PreparedDecision | None = None
            content_type: ContentType | None = None
            printed: RawLabelData | None = None
            if name != "park":
                p = prints[int(name.split(":")[1])]
                content_type, printed = _form_of(request, p.decision, label, lines, defaults)
            claim = await once.claim_unit(session, d0=d0, unit=name)
            if isinstance(claim, once.AlreadyFinal):
                run.results[name] = (claim.item_ids, claim.job_ids)
                continue
            if isinstance(claim, once.Reserved):
                incomplete = True
                continue
            run.claimed += 1
            if name == "park":
                try:
                    ids, reason, revision = await _park_unit(
                        request,
                        session,
                        d0=d0,
                        parks=parks,
                        label=label,
                        lines=lines,
                        payload=payload,
                        defaults=defaults,
                    )
                except Exception:
                    await _release(session, d0, name, run)  # the transaction rolled back whole
                    raise
                run.results[name] = (ids, [])
                run.parked_event = (ids, reason, revision)
                continue
            assert p is not None and content_type is not None and printed is not None
            try:
                job_id = await _print_accept(
                    request,
                    p,
                    label=printed,
                    content_type=content_type,
                    payload=payload,
                    defaults=defaults,
                )
            except Exception:
                await _release(session, d0, name, run)  # the accept never returned
                raise
            # From here the unit is never released: the job exists, a retry must skip it.
            run.accepted_jobs.append(job_id)
            await once.finalize_unit(session, d0=d0, unit=name, item_ids=[], job_ids=[job_id])
            run.results[name] = ([], [job_id])
        if not incomplete:
            outcome = _stored_outcome(expected)
            done = await once.finalize_delivery(
                session,
                d0=d0,
                outcome=outcome,
                all_merged=outcome == "parked" and await once.park_merged(session, d0),
            )
    except HTTPException:
        raise
    except Exception as exc:
        await _abort(session, exc, d0=d0, delivery_id=delivery_id)
        await _announce(request, session, run)  # a committed park unit is in the inbox already
        if run.took_effect():
            # Part of the label is out: the answer says so, so the person checks the printer
            # instead of reading a plain failure. A repeat with the same delivery id resumes.
            raise _incomplete(request, run) from None
        if isinstance(exc, HubStoppingError):
            raise _stopping(request) from None
        if isinstance(exc, InboxFullError):
            raise _refuse(
                request,
                status.HTTP_409_CONFLICT,
                "inbox_full",
                "The print inbox is full; make room and print the label again from Kept.",
                "inbox_full",
            ) from None
        raise _refuse(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "kept_label_failed",
            "The delivery could not be recorded.",
            "storage_failed",
        ) from None
    if incomplete or not done:
        await _announce(request, session, run)
        raise _incomplete(request, run)
    await _announce(request, session, run)
    item_ids = [i for name in expected.units() for i in run.results.get(name, ([], []))[0]]
    job_ids = [j for name in expected.units() for j in run.results.get(name, ([], []))[1]]
    if run.claimed == 0 and not fresh and expected.units():
        return DeliveryResult("duplicate", item_ids, job_ids)
    return DeliveryResult(_answer_outcome(expected), item_ids, job_ids)


def _answer_outcome(
    expected: once.ExpectedUnits,
) -> Literal["printed", "parked", "mixed", "skipped"]:
    if not expected.park and not expected.print_copies:
        return "skipped"
    outcome = combine(printed=bool(expected.print_copies), parked=expected.park, duplicate=False)
    assert outcome in ("printed", "parked", "mixed")
    return outcome


def _stored_outcome(expected: once.ExpectedUnits) -> once.AnswerOutcome:
    return _answer_outcome(expected)


async def _abort(session: AsyncSession, exc: Exception, *, d0: str, delivery_id: str) -> None:
    """A known failure: log its type, undo what is undoable, never raise.

    ``release_failed`` removes nothing once any unit row exists, so a delivery that did part of
    its work stays resumable; one that did nothing leaves no row behind.
    """
    log_failure(logger, "a Kept label delivery failed", exc=exc)
    try:
        await session.rollback()
        await once.release_failed(session, d0=d0, delivery_id=delivery_id, digest="")
    except Exception as release_exc:
        log_failure(logger, "a failed Kept delivery could not be released", exc=release_exc)


async def _announce(request: Request, session: AsyncSession, run: _Run) -> None:
    """Publish the inbox event after the delivery is final; a failure here is only logged."""
    if run.parked_event is None:
        return
    ids, reason, revision = run.parked_event
    try:
        summary = await inbox_summary(session)
        publish_changed(
            getattr(request.app.state, "event_bus", None),
            revision=revision or summary.revision,
            reason=reason,
            item_ids=ids,
            lines=summary.lines,
            labels=summary.labels,
            waiting=summary.waiting,
        )
    except Exception as exc:
        log_failure(logger, "the inbox event of a Kept delivery was not published", exc=exc)


__all__ = [
    "ADMISSION",
    "ADMISSION_WAIT_S",
    "CAP_KEY",
    "CAP_PER_MINUTE",
    "KEPT_TEXTS",
    "DeliveryResult",
    "admission",
    "binding_of",
    "cap_limiter",
    "process_delivery",
]
