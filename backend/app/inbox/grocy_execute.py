# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Execute the decisions of a rule set for one Grocy label (P3 spec 7, 9; Task 15).

The source-neutral parts (rule choice, ``prepare``, the targets) live in ``app.inbox.execute``
and are imported here. ``run`` parks the ``inbox`` decisions in one write transaction (no plugin
call, no Grocy call: the snapshot is the payload) and then hands the print jobs on.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import Request, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import AuthContext
from app.inbox.events import inbox_summary, publish_changed
from app.inbox.execute import (
    ExecutionResult,
    Outcome,
    PageTarget,
    PreparedDecision,
    RefusalTexts,
    TapeTarget,
    error,
    prepare,
)
from app.inbox.execute import (
    choose as choose,  # re-exported: the Grocy unit tests import it from here
)
from app.inbox.execute import combine as combine
from app.inbox.execute import decide as decide
from app.inbox.idempotency import DuplicateWindow
from app.inbox.rules import (
    ResolvedDecision,
    load_rule_set,
)
from app.inbox.safe_log import log_failure
from app.inbox.service import (
    InboxLimits,
    LineAuthor,
    NewLabelLine,
    add_label_line,
    bump_revision,
    claim_is_live,
    delete_lines,
    lines_by_id,
)
from app.inbox.snapshot import to_snapshot
from app.inbox.sources import RULE_SOURCES
from app.models.inbox import InboxItem
from app.repositories.write_lock import write_transaction
from app.schemas.content_type import ContentType
from app.schemas.grocy_label import (
    GrocyLabelMismatchError,
    GrocyLabelPayload,
    grocycode_ref,
)
from app.schemas.print_request import RawLabelData
from app.services.errors import HUB_STOPPING_CODE, HubStoppingError

logger = logging.getLogger(__name__)

SOURCE_APP = "grocy"
DUPLICATE_WINDOW_S = 10.0
"""A parked body repeated by the same key within this many seconds changes nothing (spec 9).

The window is keyed by caller, body and the rule set's version (``process_label``), so a repeat
that follows a rule change is a new request, and it lives in memory (a restart empties it).
"""
DEFAULT_CONTENT_TYPE = ContentType.QR_TWO_LINES

GROCY_TEXTS = RefusalTexts(
    # Never names the printer or the key: Grocy forwards the message to its user.
    printer_code="grocy_label_printer_unavailable",
    printer_text="The printer for this Grocy label is not available.",
    sheet_code="grocy_label_sheet_type_unavailable",
    sheet_text="The sheet type for Grocy labels is not set, unknown or archived in Labelyard.",
)

# --- running -----------------------------------------------------------------------------------


def _content_type(decision: ResolvedDecision) -> ContentType:
    layout = decision.layout
    if layout is None:
        return DEFAULT_CONTENT_TYPE
    return ContentType(layout["content_type"])


def _window(request: Request) -> DuplicateWindow:
    state = request.app.state
    window: DuplicateWindow | None = getattr(state, "grocy_duplicate_window", None)
    if window is None:
        window = state.grocy_duplicate_window = DuplicateWindow(DUPLICATE_WINDOW_S)
    return window


async def record_failed(
    prepared: list[PreparedDecision],
    code: str,
    *,
    message: str,
    request: Request,
    auth: AuthContext,
    source_ip: str | None,
) -> UUID | None:
    """The ``failed`` job of a label that cannot be built, on the first print-now target.

    ``None`` when no decision prints now: a content error never parks.
    """
    for p in prepared:
        target = p.target
        if isinstance(target, PageTarget):
            page_job: UUID = await request.app.state.grocy_sheet_labels.record_failed(
                target.printer.id,
                code,
                message=message,
                api_key_id=auth.api_key_id,
                source_ip=source_ip,
            )
            return page_job
        if isinstance(target, TapeTarget):
            job_id: UUID = await target.service.record_failed_job(
                code,
                api_key_id=auth.api_key_id,
                source_ip=source_ip,
                source_app=SOURCE_APP,
                message=message,
            )
            return job_id
    return None


@dataclass(frozen=True)
class _Added:
    """What this call did to one line: ``parked`` (a new line) or ``merged`` (copies added).

    ``version`` is the line's version right after the park committed; the undo only acts while
    the line still has it.
    """

    item_id: UUID
    outcome: str
    copies: int
    version: int


def _still_ours(item: InboxItem, a: _Added, now: datetime) -> bool:
    return item.version == a.version and not claim_is_live(item, now)


async def _unpark(
    request: Request,
    session: AsyncSession,
    added: list[_Added],
    *,
    auth: AuthContext,
    body_hash: str,
) -> None:
    """Take back what ``_park`` added, after a print could not be accepted (guarded).

    One write transaction. A line is only touched while it is exactly as this call left it: same
    version and no live claim. Then a new line is deleted and a merged one loses the copies this
    call added; any other outcome has nothing to undo. A line that changed meanwhile stays (it is
    in the inbox, and someone else relies on it); that is logged by id only. Best effort: a
    failure here is logged and never hides the original error.
    """
    state = request.app.state
    undone: list[UUID] = []
    try:
        async with write_transaction(session):
            now = datetime.now(UTC)
            found = await lines_by_id(session, [a.item_id for a in added])
            # Every guard is read before anything is written: a delete expires the session's
            # rows, and a lazy attribute load on an expired row fails in async code.
            plan: list[tuple[_Added, InboxItem]] = []
            for a in added:
                if a.outcome not in ("parked", "merged"):
                    continue
                item = found.get(a.item_id)
                if item is None or not _still_ours(item, a, now):
                    logger.warning(
                        "inbox line %s changed after its Grocy park; left in place", a.item_id
                    )
                    continue
                plan.append((a, item))
            for a, item in plan:
                if a.outcome == "merged" and a.copies:  # a merge that added nothing
                    item.copies = max(1, item.copies - a.copies)
                    item.version += 1
                    undone.append(a.item_id)
            gone = [a.item_id for a, _item in plan if a.outcome == "parked"]
            if gone:
                await delete_lines(session, gone)
                undone.extend(gone)
            if undone:
                await bump_revision(session)
        await session.commit()
        if not undone:
            return
        _window(request).forget(str(auth.api_key_id), body_hash)
        summary = await inbox_summary(session)
        publish_changed(
            getattr(state, "event_bus", None),
            revision=summary.revision,
            reason="removed",
            item_ids=undone,
            lines=summary.lines,
            labels=summary.labels,
            waiting=summary.waiting,
        )
    except Exception as exc:
        # Type names only: the original print error is chained to this one and can carry payload.
        log_failure(logger, "the lines of a failed Grocy label could not be taken back", exc=exc)


async def _versioned(session: AsyncSession, parks: list[tuple[UUID, str, int]]) -> list[_Added]:
    """One entry per line with the version the park left and the copies this call added.

    Called inside the park's write transaction, before the commit: no other writer can have
    touched a line between its write and this read.

    Two decisions of one call can land on the same line: the line counts as new when any of them
    created it, and the copies add up.
    """
    if not parks:
        return []
    found = await lines_by_id(session, [item_id for item_id, _o, _c in parks])
    per_line: dict[UUID, _Added] = {}
    for item_id, result_outcome, added_copies in parks:
        item = found.get(item_id)
        if item is None:
            continue
        before = per_line.get(item_id)
        outcome = (
            "parked"
            if result_outcome == "parked" or (before and before.outcome == "parked")
            else result_outcome
        )
        copies = added_copies + (before.copies if before else 0)
        per_line[item_id] = _Added(item_id, outcome, copies, item.version)
    return list(per_line.values())


async def _park(
    request: Request,
    session: AsyncSession,
    parked: list[PreparedDecision],
    label: RawLabelData,
    payload: GrocyLabelPayload,
    *,
    auth: AuthContext,
    body_hash: str,
) -> tuple[list[UUID], bool, list[_Added]]:
    """Park every ``inbox`` decision in one write transaction.

    Returns ``(line ids, newly parked, what was added)``.

    A repeat of the same body by the same key inside the window finds the first answer and
    writes nothing. The event goes out after the commit.
    """
    state = request.app.state
    window = _window(request)
    caller = str(auth.api_key_id)
    limits = InboxLimits.from_store(state.settings_store)
    snapshot = to_snapshot(label)  # the one bounds step
    ref = grocycode_ref(payload.grocycode)
    ids: list[UUID] = []
    parks: list[tuple[UUID, str, int]] = []
    added: list[_Added] = []
    fresh = True
    reserved = False
    reason: Literal["added", "updated"] = "updated"
    revision = 0
    try:
        async with write_transaction(session):
            earlier = window.recall(caller, body_hash)
            if isinstance(earlier, list):
                ids, fresh = earlier, False
            else:
                for p in parked:
                    result = await add_label_line(
                        session,
                        NewLabelLine(
                            source_app=SOURCE_APP,
                            item_ref=ref,
                            layout=p.decision.layout
                            or {"kind": "content_type", "content_type": DEFAULT_CONTENT_TYPE.value},
                            snapshot=snapshot,
                            copies=p.decision.copies,
                            refreshable=False,
                            origin="webhook",
                            origin_detail=SOURCE_APP,
                            origin_rule_id=p.rule_id,
                            intended_printer_id=p.intended_printer_id,
                            author=LineAuthor.of(auth),
                        ),
                        limits=limits,
                    )
                    ids.append(result.item_id)
                    parks.append((result.item_id, result.outcome, result.added_copies))
                    revision = result.revision
                    if result.outcome == "parked":
                        reason = "added"
                added = await _versioned(session, parks)  # still under the lock, before commit
                window.remember(caller, body_hash, ids)
                reserved = True
        await session.commit()
    except BaseException:
        if reserved:
            window.forget(caller, body_hash)  # a failed request is not a duplicate
        raise
    if fresh:
        summary = await inbox_summary(session)
        publish_changed(
            getattr(state, "event_bus", None),
            revision=revision or summary.revision,
            reason=reason,
            item_ids=ids,
            lines=summary.lines,
            labels=summary.labels,
            waiting=summary.waiting,
        )
    return ids, fresh, added


async def run(
    request: Request,
    session: AsyncSession,
    prepared: list[PreparedDecision],
    *,
    label: RawLabelData,
    payload: GrocyLabelPayload,
    auth: AuthContext,
    body_hash: str,
    source_ip: str | None,
) -> ExecutionResult:
    """Park the ``inbox`` decisions (all or nothing), then accept the print jobs.

    Parking comes first, so a full inbox refuses the whole call before anything prints. If
    accepting a print then fails (a storage error), the lines this call parked are taken back and
    the error propagates; jobs accepted before the failure stay (they are queued and will print).
    ``cut`` of a decision is not wired: only ``printer_default`` exists in P3.

    **The stop signal between two copies** (``HubStoppingError``): the copies accepted so far are
    queued and print after the restart, so the call is not a refusal. It ends with what was
    accepted (outcome ``printed``, their job ids, reason ``hub_stopping``) and the rest is not
    accepted. A refusal as a whole would have the sender, or a replay, print the queued copies a
    second time. When no copy was accepted yet it is a plain refusal (the parked lines are taken
    back and the error propagates).
    """
    parked = [p for p in prepared if p.decision.target == "inbox"]
    item_ids: list[UUID] = []
    fresh = False
    added: list[_Added] = []
    if parked:
        item_ids, fresh, added = await _park(
            request, session, parked, label, payload, auth=auth, body_hash=body_hash
        )
    job_ids: list[UUID] = []
    stopped = False
    try:
        for p in prepared:
            if stopped:
                break
            if p.decision.target != "print_now" or p.target is None:
                continue
            for _ in range(p.decision.copies):
                try:
                    job_ids.append(await _accept(request, p, label, payload, auth, source_ip))
                except HubStoppingError:
                    if not job_ids:
                        raise
                    stopped = True
                    break
    except BaseException:
        if added:
            await _unpark(request, session, added, auth=auth, body_hash=body_hash)
        raise
    return ExecutionResult(
        outcome=combine(printed=bool(job_ids), parked=fresh, duplicate=bool(parked) and not fresh),
        item_ids=item_ids,
        job_ids=job_ids,
        reason=HUB_STOPPING_CODE if stopped else None,
    )


async def _accept(
    request: Request,
    p: PreparedDecision,
    label: RawLabelData,
    payload: GrocyLabelPayload,
    auth: AuthContext,
    source_ip: str | None,
) -> UUID:
    content_type = _content_type(p.decision)
    target = p.target
    if isinstance(target, PageTarget):
        sheet_job: UUID = await request.app.state.grocy_sheet_labels.accept(
            target.printer,
            sheet_type=target.sheet_type,
            raw=label,
            content_type=content_type,
            ref=grocycode_ref(payload.grocycode),
            api_key_id=auth.api_key_id,
            source_ip=source_ip,
        )
        return sheet_job
    assert isinstance(target, TapeTarget)
    tape_job: UUID = await target.service.accept_deferred_job(
        label,
        content_type=content_type,
        source_app=SOURCE_APP,
        api_key_id=auth.api_key_id,
        source_ip=source_ip,
    )
    return tape_job


# --- the route's gates and flow, shared by the webhook and the replay ----------------------------

ENABLED_KEY = "integrations.grocy.label.enabled"

_CONTENT_ERROR_MESSAGES = {
    "grocy_label_invalid": "Grocy sent a label request the hub cannot read.",
    "grocy_label_mismatch": "The name field does not match the label type of the Grocycode.",
}


def require_enabled(request: Request) -> None:
    """The first gate of the Grocy label webhook: it answers 503 until it is switched on."""
    if not request.app.state.settings_store.get(ENABLED_KEY):
        raise error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "grocy_label_disabled",
            "The Grocy label printer webhook is switched off in Labelyard.",
        )


@dataclass(frozen=True)
class LabelResult:
    """What one label call decided and did (the route answers with it, the call log keeps it)."""

    outcome: Outcome
    item_ids: list[UUID]
    job_ids: list[UUID]
    reason: str | None = None
    """The content error that made the label ``rejected``, or ``hub_stopping`` when the stop signal
    ended the copies after some were queued (``run``); ``None`` otherwise."""

    @property
    def job_id(self) -> UUID | None:
        return self.job_ids[0] if self.job_ids else None


async def process_label(
    request: Request,
    session: AsyncSession,
    auth: AuthContext,
    document: object,
    *,
    body_hash: str,
    on_rule: Callable[[UUID | None], None],
) -> LabelResult:
    """Everything after the body is read: decide, prepare, content check, park and print.

    ``on_rule`` is told the deciding rule as soon as it is known, so a call refused afterwards
    (503, 403, 409) is still logged with it. Raises the route's refusals (HTTPException,
    ``InboxApiError``). One function for the webhook and the replay, so they cannot drift.
    """
    rule_set = await load_rule_set(session, SOURCE_APP, skip_corrupt=True)
    # The rule set's version is part of the duplicate key: a body repeated right after an admin
    # changed the rules is decided afresh, not answered with the earlier result.
    body_hash = f"{body_hash}:{rule_set.version}"
    properties = RULE_SOURCES[SOURCE_APP].extract_properties(document)
    rule_id, decisions, skipped = decide(rule_set, properties)
    on_rule(rule_id)
    if skipped:
        await session.commit()
        return LabelResult("skipped", [], [])
    prepared = await prepare(request, session, auth, decisions, rule_id=rule_id, texts=GROCY_TEXTS)
    source_ip = request.client.host if request.client else None
    await session.commit()  # no read transaction stays open behind the job insert

    error_code: str | None = None
    try:
        payload = GrocyLabelPayload.model_validate(document)
        label = payload.to_raw_label()
    except GrocyLabelMismatchError:
        error_code = "grocy_label_mismatch"
    except ValidationError:
        error_code = "grocy_label_invalid"
    if error_code is not None:
        job_id = await record_failed(
            prepared,
            error_code,
            message=_CONTENT_ERROR_MESSAGES[error_code],
            request=request,
            auth=auth,
            source_ip=source_ip,
        )
        return LabelResult("rejected", [], [] if job_id is None else [job_id], reason=error_code)

    result = await run(
        request,
        session,
        prepared,
        label=label,
        payload=payload,
        auth=auth,
        body_hash=body_hash,
        source_ip=source_ip,
    )
    return LabelResult(result.outcome, result.item_ids, result.job_ids, reason=result.reason)


def body_hash_of(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()
