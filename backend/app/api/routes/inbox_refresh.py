# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Refresh data and accept (P3 Task 24, spec 8.5, M7).

``POST /inbox/refresh`` looks the refreshable lines up again through the lookup gate under one
deadline and writes **no** snapshot; it stores a candidate per changed line and answers the
diff. ``POST /inbox/refresh/{id}/accept`` writes the stored candidate of each named (or every)
changed line, all or nothing, if the line still has the version the refresh saw. The render route
draws the stored or the candidate data so the client never handles candidate data.

Every answer carries display fields only (never a ``qr_payload``, ADR 0033), and no error body
repeats a looked-up value or an upstream message. At most one refresh runs per hub: an in-process
lock (F25), never derived from the stored rows.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.api.inbox_body import INBOX_BODY_LIMIT, body_openapi_extra, capped_json
from app.api.print_errors import print_error_http
from app.api.routes.inbox_preview import draw_label_response, resolve_medium
from app.auth.dependencies import AuthContext, charge_lookup_fan_out
from app.auth.scope_deps import require_print, require_read
from app.db.session import get_session
from app.inbox.claims import InboxItemPrintingError
from app.inbox.events import InboxSummary, inbox_summary, publish_changed
from app.inbox.layouts import validate_layout
from app.inbox.refresh import (
    LookedUp,
    NotChangedError,
    RefreshExpiredError,
    RefreshNotFoundError,
    RefreshRunningError,
    classify,
    look_up_lines,
    purge_expired,
    store_refresh,
)
from app.inbox.service import (
    InboxItemChangedError,
    InboxItemNotFoundError,
    bump_revision,
    claim_is_live,
    lines_by_id,
)
from app.inbox.snapshot import snapshot_hash, snapshot_to_label
from app.integrations.kept.label import print_form
from app.integrations.links import bound_settings
from app.models.inbox import InboxItem, InboxRefresh, InboxRefreshItem
from app.repositories.write_lock import write_transaction
from app.schemas.inbox import InboxItemRead, item_read
from app.schemas.inbox_refresh import (
    InboxAcceptRequest,
    InboxAcceptResponse,
    InboxRefreshRead,
    InboxRefreshRequest,
    RefreshChange,
    RefreshItemRead,
    RefreshSummaryRead,
)
from app.schemas.print_request import RawLabelData
from app.services.lookup_gate import BatchDeadline
from app.services.lookup_service import AppLookupService
from app.services.print_error_codes import KNOWN_PRINT_ERROR_TYPES

_log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/inbox/refresh", tags=["inbox"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
ReadAuth = Annotated[AuthContext, Depends(require_read)]
PrintAuth = Annotated[AuthContext, Depends(require_print)]

_lookup_service = AppLookupService()

_COMMON: dict[int | str, dict[str, Any]] = {
    404: {"description": "`refresh_not_found` or `inbox_item_not_found`."},
    409: {"description": "`refresh_running`, `refresh_expired`, `inbox_item_changed`, ..."},
    413: {"description": "`body_too_large`: the body is larger than 256 KiB."},
}


def _error(
    status: int, code: str, message: str, detail: dict[str, Any] | None = None
) -> HTTPException:
    return HTTPException(
        status_code=status,
        detail={"error_code": code, "error_message": message, "error_detail": detail},
    )


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _run_lock(request: Request) -> asyncio.Lock:
    """The one refresh lock of this hub process (no ``await`` between the check and the take)."""
    state = request.app.state
    lock: asyncio.Lock | None = getattr(state, "inbox_refresh_lock", None)
    if lock is None:
        lock = state.inbox_refresh_lock = asyncio.Lock()
    return lock


def _summary(outcomes: list[LookedUp]) -> RefreshSummaryRead:
    count = dict.fromkeys(("changed", "unchanged", "unavailable", "deleted", "no_source"), 0)
    for outcome in outcomes:
        count[outcome.status] += 1
    return RefreshSummaryRead(
        total=len(outcomes),
        errors=sum(o.error for o in outcomes),
        refused=sum(o.reason is not None for o in outcomes),
        **count,
    )


@router.post(
    "",
    response_model=InboxRefreshRead,
    summary="Refresh the data of inbox lines",
    description=(
        "Looks every refreshable line (or the named ones) up again through the lookup gate under "
        "one deadline and answers what would change. **No snapshot is written.** `changes` lists "
        "only the differing display fields; a changed link is the flag `link_changed` without "
        "values. `unavailable` is a failing or unreachable source, `deleted` the source's "
        "not-found, `no_source` a line that has nothing to look up. At most one refresh runs "
        "(`409 refresh_running`). The refresh lives 15 minutes. Scope `print`."
    ),
    openapi_extra=body_openapi_extra(InboxRefreshRequest),
    responses={**_COMMON, 429: {"description": "`rate_limit_exceeded`, with Retry-After."}},
)
async def refresh_lines(
    request: Request,
    session: SessionDep,
    auth: PrintAuth,
    body: Annotated[
        InboxRefreshRequest, Depends(capped_json(InboxRefreshRequest, INBOX_BODY_LIMIT))
    ],
) -> InboxRefreshRead:
    lock = _run_lock(request)
    if lock.locked():
        raise RefreshRunningError
    async with lock:
        if body.item_ids is None:
            lines = list(
                (await session.execute(select(InboxItem).order_by(col(InboxItem.created_at))))
                .scalars()
                .all()
            )
        else:
            ids = list(dict.fromkeys(body.item_ids))
            found = await lines_by_id(session, ids)
            if len(found) != len(ids):
                raise InboxItemNotFoundError
            lines = [found[i] for i in ids]
        # No read transaction stays open while the sources answer.
        await session.commit()

        wanted = {
            (line.source_app, line.item_ref)
            for line in lines
            if line.refreshable and line.item_ref is not None and line.kind == "label"
        }
        if wanted:
            charge_lookup_fan_out(auth, len(wanted))
        results = await look_up_lines(lines, lookup=_lookup_service, deadline=BatchDeadline())
        outcomes = {
            line.id: classify(line, results.get((line.source_app, line.item_ref or "")))
            for line in lines
        }
        now = datetime.now(UTC)
        async with write_transaction(session):
            await purge_expired(session, now=now)
            refresh = await store_refresh(session, lines, outcomes, now=now)
        await session.commit()

    ordered = [outcomes[line.id] for line in lines]
    return InboxRefreshRead(
        refresh_id=refresh.id,
        expires_at=refresh.expires_at,
        summary=_summary(ordered),
        items=[_item_answer(line, outcomes[line.id]) for line in lines],
    )


def _item_answer(line: InboxItem, outcome: LookedUp) -> RefreshItemRead:
    """One line of the answer: the status, the display diff and the flag, never a link."""
    diff = outcome.diff
    return RefreshItemRead(
        item_id=line.id,
        item_version=line.version,
        status=outcome.status,
        reason=outcome.reason,
        changes=[
            RefreshChange(field=c.field, label=c.label, before=c.before, after=c.after)
            for c in (diff.changes if diff is not None else [])
        ],
        link_changed=diff.link_changed if diff is not None else False,
    )


async def _load_refresh(
    session: AsyncSession, refresh_id: UUID, now: datetime
) -> tuple[InboxRefresh, dict[UUID, InboxRefreshItem]]:
    refresh = await session.get(InboxRefresh, refresh_id)
    if refresh is None:
        raise RefreshNotFoundError
    if _aware(refresh.expires_at) <= now:
        raise RefreshExpiredError
    rows = (
        (
            await session.execute(
                select(InboxRefreshItem).where(col(InboxRefreshItem.refresh_id) == refresh_id)
            )
        )
        .scalars()
        .all()
    )
    return refresh, {row.item_id: row for row in rows}


async def _changed_error(
    session: AsyncSession, exc: InboxItemChangedError, freshness: str
) -> HTTPException:
    """409 with the line as the API shows it (display fields, never the model raw)."""
    current = await session.get(InboxItem, exc.item_id, populate_existing=True)
    if current is None:  # printed or removed in between
        return _error(404, "inbox_item_not_found", "The inbox line does not exist.")
    detail = item_read(current, freshness=freshness).model_dump(mode="json")
    return _error(409, exc.error_code, exc.message, detail)


@router.post(
    "/{refresh_id}/accept",
    response_model=InboxAcceptResponse,
    summary="Accept the changes of a refresh",
    description=(
        "Writes the candidate the refresh stored for each named `changed` line (or for every "
        "`changed` line with `all: true`) as its snapshot, bumps `version` and sets "
        "`snapshot_at`. The body names lines by id and the `item_version` the refresh answered; "
        "it carries no data. All or nothing: a line that was edited, printed or claimed since the "
        "refresh answers `409 inbox_item_changed` / `inbox_item_printing` and nothing is "
        "written. `409 refresh_expired`, `404 refresh_not_found`, `422 not_changed` (a named "
        "line has no change to accept). Scope `print`."
    ),
    openapi_extra=body_openapi_extra(InboxAcceptRequest),
    responses={
        **_COMMON,
        422: {"description": "`not_changed`: a named line has no change to accept."},
    },
)
async def accept_changes(
    refresh_id: Annotated[UUID, Path()],
    request: Request,
    session: SessionDep,
    _auth: PrintAuth,
    body: Annotated[InboxAcceptRequest, Depends(capped_json(InboxAcceptRequest, INBOX_BODY_LIMIT))],
) -> InboxAcceptResponse:
    now = datetime.now(UTC)
    try:
        async with write_transaction(session):
            _refresh, rows = await _load_refresh(session, refresh_id, now)
            if body.items is not None:
                targets: list[InboxRefreshItem] = []
                for ref in body.items:
                    row = rows.get(ref.item_id)
                    if row is None or row.status != "changed" or row.candidate is None:
                        raise NotChangedError
                    if ref.item_version != row.item_version:
                        raise InboxItemChangedError(row.item_id)
                    targets.append(row)
                targets = list({t.item_id: t for t in targets}.values())
            else:
                targets = [r for r in rows.values() if r.status == "changed" and r.candidate]
            lines = await lines_by_id(session, [t.item_id for t in targets])
            for target in targets:
                line = lines.get(target.item_id)
                if line is None:
                    raise InboxItemNotFoundError
                if claim_is_live(line, now):  # a print holds it: never change data mid-print
                    raise InboxItemPrintingError
            for target in targets:
                if lines[target.item_id].version != target.item_version:
                    raise InboxItemChangedError(target.item_id)
            for target in targets:
                _write_candidate(lines[target.item_id], target, now)
                session.add(lines[target.item_id])
            if targets:
                await bump_revision(session)
            await session.flush()
        await session.commit()
    except InboxItemChangedError as exc:
        raise await _changed_error(
            session, exc, str(request.app.state.settings_store.get("inbox.freshness"))
        ) from None

    accepted = [lines[t.item_id] for t in targets]
    summary: InboxSummary = await inbox_summary(session)
    if accepted:
        publish_changed(
            getattr(request.app.state, "event_bus", None),
            revision=summary.revision,
            reason="accepted",
            item_ids=[line.id for line in accepted],
            lines=summary.lines,
            labels=summary.labels,
            waiting=summary.waiting,
        )
    freshness = str(request.app.state.settings_store.get("inbox.freshness"))
    reads: list[InboxItemRead] = [item_read(line, freshness=freshness) for line in accepted]
    return InboxAcceptResponse(revision=summary.revision, items=reads)


def _write_candidate(line: InboxItem, row: InboxRefreshItem, now: datetime) -> None:
    """The stored candidate becomes the line's snapshot (the only snapshot write of a refresh)."""
    candidate = RawLabelData.model_validate(row.candidate)
    line.snapshot = candidate.model_dump(mode="json", exclude_none=True)
    line.snapshot_hash = snapshot_hash(candidate)
    line.snapshot_at = now
    line.snapshot_complete = True
    line.version += 1
    line.updated_at = now


@router.get(
    "/{refresh_id}/items/{item_id}/render",
    summary="Draw the stored or the candidate data of a refreshed line",
    description=(
        "A PNG of the line as stored (`side=before`) or as the refresh found it "
        "(`side=after`, only for a `changed` line), like `POST /inbox/preview`: the loaded tape "
        "of a tape printer, or the first cell of `sheet_type` for a page printer. The candidate "
        "never leaves the hub as data. A caller without `print` scope gets the stand-in code "
        "(`X-Labelyard-QR: withheld`). `409 inbox_item_changed` if the line changed since the "
        "refresh. Scope `read`."
    ),
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}}, "description": "PNG of the line"},
        **_COMMON,
        422: {"description": "`not_changed` (no candidate), `sheet_type_required`, invalid query"},
    },
)
async def render_refreshed_line(
    refresh_id: Annotated[UUID, Path()],
    item_id: Annotated[UUID, Path()],
    request: Request,
    session: SessionDep,
    auth: ReadAuth,
    side: Annotated[Literal["before", "after"], Query()],
    printer: Annotated[str, Query(min_length=1, max_length=64)],
    sheet_type: Annotated[str | None, Query(max_length=64)] = None,
) -> Response:
    # What the caller named comes first (an unknown refresh is 404 whatever the printer holds);
    # the medium is looked at only for a request that is otherwise valid.
    _refresh, rows = await _load_refresh(session, refresh_id, datetime.now(UTC))
    row = rows.get(item_id)
    line = (await lines_by_id(session, [item_id])).get(item_id)
    if row is None or line is None or line.kind != "label":
        raise InboxItemNotFoundError
    if line.version != row.item_version:
        raise _error(409, "inbox_item_changed", InboxItemChangedError.message)
    if side == "after" and (row.status != "changed" or row.candidate is None):
        raise NotChangedError
    try:
        medium = await resolve_medium(session, auth, printer, sheet_type)
    except KNOWN_PRINT_ERROR_TYPES as exc:
        raise print_error_http(exc, request) from exc
    data = row.candidate if side == "after" else line.snapshot
    label = snapshot_to_label(RawLabelData.model_validate(data or {}), source_app=line.source_app)
    # The line's layout wins over the facts of the data, stored or candidate (Kept, P5b).
    kind, label = print_form(validate_layout(line.layout or {}), label, bound_settings())
    # No read transaction stays open while the label draws.
    await session.commit()
    return await draw_label_response(
        request,
        auth,
        medium,
        label=label,
        kind=kind,
        source_app=line.source_app,
        from_lookup=bool(line.refreshable and line.item_ref),
    )
