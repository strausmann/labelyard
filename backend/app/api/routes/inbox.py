# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The print inbox API: reading and adding (P3 spec 8.1, 8.2).

``POST /inbox/items`` order per request: (1) shape and layouts are checked, (2) idempotency is
checked first, a cheap short-circuit with no upstream call, (3) the remaining lookups run
through the lookup gate under one deadline, (4) one ``write_transaction`` re-checks the keys,
inserts the lines and records the keys, so nothing partial survives, (5) ``inbox.changed`` is
published after the commit. All or nothing: a refused request stores no line.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.api.inbox_body import INBOX_BODY_LIMIT, body_openapi_extra, capped_json
from app.auth.dependencies import AuthContext, charge_lookup_fan_out
from app.auth.scope_deps import require_inbox, require_print, require_read
from app.db.session import get_session
from app.inbox.events import InboxSummary, inbox_summary, publish_changed
from app.inbox.idempotency import (
    DuplicateWindow,
    IdempotencyConflictError,
    IdempotencyHit,
    lookup,
    remember,
    request_hash,
    scope_key,
)
from app.inbox.layouts import InboxApiError, validate_layout
from app.inbox.lookup import lookup_snapshot
from app.inbox.service import (
    InboxItemChangedError,
    InboxLimits,
    NewLabelLine,
    add_label_line,
    clear,
    remove_lines,
    update_item,
)
from app.inbox.snapshot import to_snapshot
from app.models.inbox import InboxImage, InboxItem, InboxState
from app.repositories import api_keys as api_keys_repo
from app.repositories.write_lock import write_transaction
from app.schemas.inbox import (
    IDEMPOTENCY_KEY_PATTERN,
    InboxAddRequest,
    InboxAddResponse,
    InboxAddResult,
    InboxClearRequest,
    InboxImageRead,
    InboxItemIn,
    InboxItemRead,
    InboxLimitsRead,
    InboxPatchRequest,
    InboxRead,
    InboxRemoveRequest,
    InboxRemoveResponse,
    item_read,
    summary_read,
)
from app.schemas.label_data import LabelData
from app.schemas.print_request import RawLabelData
from app.services.errors import (
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupDeadlineError,
)
from app.services.lookup_gate import BatchDeadline
from app.services.lookup_service import AppLookupService, LookupFailedError, UnknownAppError

_log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/inbox", tags=["inbox"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
ReadAuth = Annotated[AuthContext, Depends(require_read)]
InboxAuth = Annotated[AuthContext, Depends(require_inbox)]
PrintAuth = Annotated[AuthContext, Depends(require_print)]

# Stateless, like the lookup router's service: it reads the plugin registry on every call.
_lookup_service = AppLookupService()

DUPLICATE_WINDOW_S = 60.0
"""Without a key, the same caller and request within this time is a duplicate (spec 8.2)."""
RETRY_AFTER_S = 30
_MAX_WRITE_ATTEMPTS = 3

_ADD_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"description": "`app-lookup-not-found`: the source does not know the item."},
    409: {"description": "`inbox_full` or `idempotency_conflict` (names the item index only)."},
    413: {"description": "`body_too_large`: the body is larger than 256 KiB."},
    422: {
        "description": (
            "`invalid_request`, `integration_unknown_app` or `layout_kind_not_supported`."
        )
    },
    429: {"description": "`rate_limit_exceeded`, with Retry-After."},
    503: {
        "description": (
            "`integration_unavailable` (Retry-After: 30, nothing stored) or "
            "`integration_not_configured`."
        )
    },
}


def _error(
    status_code: int,
    code: str,
    message: str,
    detail: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error_code": code, "error_message": message, "error_detail": detail},
        headers=headers,
    )


# ------------------------------------------------------------------ reading


async def _image_metadata(session: AsyncSession) -> dict[UUID, InboxImageRead]:
    """Image rows without the bytes: a list never loads them."""
    rows = await session.execute(
        select(
            col(InboxImage.item_id),
            col(InboxImage.mime),
            col(InboxImage.width_px),
            col(InboxImage.height_px),
            col(InboxImage.size_bytes),
        )
    )
    return {
        row.item_id: InboxImageRead(
            mime=row.mime,
            width_px=row.width_px,
            height_px=row.height_px,
            size_bytes=row.size_bytes,
        )
        for row in rows
    }


@router.get(
    "",
    response_model=InboxRead,
    summary="List the print inbox",
    description=(
        "The lines of the inbox, oldest first, with the hub-wide `revision`, the limits and the "
        "counts clients resync from. A label line shows the `title` and `primary_id` of its "
        "snapshot only; an image line shows its image metadata and no snapshot."
    ),
)
async def get_inbox(request: Request, session: SessionDep, _auth: ReadAuth) -> InboxRead:
    store = request.app.state.settings_store
    items = (
        (
            await session.execute(
                select(InboxItem).order_by(col(InboxItem.created_at), col(InboxItem.id))
            )
        )
        .scalars()
        .all()
    )
    images = await _image_metadata(session)
    summary = await inbox_summary(session)
    limits = InboxLimits.from_store(store)
    return InboxRead(
        revision=summary.revision,
        items=[item_read(item, image=images.get(item.id)) for item in items],
        limits=InboxLimitsRead(max_items=limits.max_items, expiry_days=limits.expiry_days),
        freshness=str(store.get("inbox.freshness")),
        summary=summary_read(summary),
    )


@router.get(
    "/items/{item_id}/image",
    summary="The image of an image line",
    response_class=Response,
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}}}},
)
async def get_inbox_image(
    item_id: Annotated[UUID, Path()], session: SessionDep, _auth: ReadAuth
) -> Response:
    image = (
        await session.execute(select(InboxImage).where(col(InboxImage.item_id) == item_id))
    ).scalar_one_or_none()
    if image is None:
        raise _error(404, "inbox_item_not_found", "The inbox line has no image.")
    return Response(
        content=image.data,
        media_type=image.mime,
        headers={
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )


# ------------------------------------------------------------------ adding


@dataclass
class _Prepared:
    index: int
    item: InboxItemIn
    layout: dict[str, Any]
    body_hash: str
    scope: str | None


@dataclass
class _Outcome:
    item_id: UUID | None
    outcome: str
    duplicate: bool
    revision: int | None = None


@dataclass
class _Written:
    outcomes: dict[int, _Outcome] = field(default_factory=dict)
    revision: int | None = None
    replay: list[_Outcome] | None = None
    """Set when the keyless window already holds this request: nothing was written."""


class _LostRaceError(Exception):
    """``remember`` lost a unique-key race: the whole write transaction is rolled back."""


def _caller(auth: AuthContext) -> str:
    """Who an idempotency key belongs to (spec 6.5): the key, else the SSO user, else the source."""
    if auth.api_key_id is not None:
        return str(auth.api_key_id)
    if auth.user:
        return f"user:{auth.user}"
    return auth.source


async def _origin(session: AsyncSession, auth: AuthContext) -> tuple[str, str | None]:
    """``api`` with the key's name for a key; ``ui`` for a session, SSO or the bypass (F2)."""
    if auth.source != "api-key" or auth.api_key_id is None:
        return "ui", None
    key = await api_keys_repo.get(session, auth.api_key_id)
    return "api", (key.name[:64] if key is not None else None)


def _effective_keys(body: InboxAddRequest, header: str | None) -> list[str | None]:
    keys = [item.idempotency_key for item in body.items]
    if header is None:
        return keys
    if len(keys) != 1:
        raise _error(
            422, "invalid_request", "The Idempotency-Key header needs a single-item request."
        )
    if keys[0] is not None and keys[0] != header:
        raise _error(
            422, "invalid_request", "The Idempotency-Key header differs from the item's key."
        )
    return [header]


def _prepare(body: InboxAddRequest, keys: list[str | None], caller: str) -> list[_Prepared]:
    prepared: list[_Prepared] = []
    for index, (item, key) in enumerate(zip(body.items, keys, strict=True)):
        try:
            layout = validate_layout(item.layout)
        except InboxApiError as exc:
            exc.detail = {"index": index}
            raise
        body_hash = request_hash(
            {
                "layout": layout,
                "copies": item.copies,
                "lookup": item.lookup.model_dump() if item.lookup else None,
                "data": item.data.model_dump(mode="json", exclude_none=True) if item.data else None,
            }
        )
        prepared.append(
            _Prepared(index, item, layout, body_hash, scope_key(caller, key) if key else None)
        )
    return prepared


def _conflict(index: int) -> HTTPException:
    return _error(
        409,
        "idempotency_conflict",
        "The idempotency key was used with a different request.",
        {"index": index},
    )


def _duplicate(hit: IdempotencyHit) -> _Outcome:
    """A matching record answers as stored, with or without a line (never a second write)."""
    outcome = hit.outcome if hit.outcome in ("parked", "merged", "printed") else "parked"
    return _Outcome(hit.item_id, outcome, True)


def _response(revision: int, outcomes: list[_Outcome], *, replay: bool = False) -> InboxAddResponse:
    return InboxAddResponse(
        revision=revision,
        results=[
            InboxAddResult(
                index=i,
                outcome=o.outcome,  # type: ignore[arg-type]
                item_id=o.item_id,
                duplicate=replay or o.duplicate,
            )
            for i, o in enumerate(outcomes)
        ],
    )


async def _current_revision(session: AsyncSession) -> int:
    state = await session.get(InboxState, 1)
    return state.revision if state is not None else 0


async def _fetch_all(
    wanted: dict[tuple[str, str], None],
) -> dict[tuple[str, str], LabelData | Exception]:
    """Each distinct lookup once, within one deadline; a failure is returned, not raised."""
    deadline = BatchDeadline()

    async def one(key: tuple[str, str]) -> LabelData | Exception:
        try:
            return await lookup_snapshot(_lookup_service, key[0], key[1], deadline)
        except Exception as exc:  # classified per item below; a bug is re-raised there
            return exc

    keys = list(wanted)
    found = await asyncio.gather(*(one(k) for k in keys))
    return dict(zip(keys, found, strict=True))


def _snapshot(label: LabelData | RawLabelData | Mapping[str, Any]) -> RawLabelData:
    try:
        return to_snapshot(label)
    except (ValidationError, TypeError, ValueError, AttributeError):
        # An upstream value of the wrong type: refused, never a 500 (fixed text, no value).
        raise _error(422, "invalid_request", "The looked-up item cannot be stored.") from None


def _build_line(
    p: _Prepared,
    found: LabelData | Exception | None,
    *,
    origin: str,
    origin_detail: str | None,
) -> NewLabelLine:
    item = p.item
    if item.lookup is None:
        assert item.data is not None
        return NewLabelLine(
            source_app="manual",
            item_ref=None,
            layout=p.layout,
            snapshot=_snapshot(item.data),
            copies=item.copies,
            refreshable=False,
            origin=origin,
            origin_detail=origin_detail,
        )
    detail = {"item_index": p.index}
    if isinstance(found, LabelData):
        return NewLabelLine(
            source_app=item.lookup.app,
            item_ref=item.lookup.identifier,
            layout=p.layout,
            snapshot=_snapshot(found),
            copies=item.copies,
            refreshable=True,
            origin=origin,
            origin_detail=origin_detail,
        )
    if isinstance(found, AppLookupNotFoundError):
        raise _error(
            404, "app-lookup-not-found", "The integration does not know this item.", detail
        )
    if isinstance(found, IntegrationNotConfiguredError):
        raise _error(
            503,
            "integration_not_configured",
            "The integration is not configured.",
            detail,
        )
    if isinstance(found, UnknownAppError):  # before LookupFailedError: it is the subclass
        raise _error(
            422, "integration_unknown_app", "The requested integration is not available.", detail
        )
    if isinstance(found, LookupFailedError | LookupDeadlineError):
        if item.data is None:
            raise _error(
                503,
                "integration_unavailable",
                "The integration could not be reached.",
                detail,
                headers={"Retry-After": str(RETRY_AFTER_S)},
            )
        # The source is down and the caller sent display data: park from it, incomplete.
        return NewLabelLine(
            source_app=item.lookup.app,
            item_ref=item.lookup.identifier,
            layout=p.layout,
            # Display fields only: a client-supplied QR payload or listing is never stored
            # under an integration's name (spec 13.2); a refresh fetches the real data.
            snapshot=_snapshot(
                {
                    "title": item.data.title,
                    "primary_id": item.data.primary_id,
                    "secondary": item.data.secondary,
                }
            ),
            copies=item.copies,
            refreshable=True,
            origin=origin,
            origin_detail=origin_detail,
            snapshot_complete=False,
        )
    assert isinstance(found, Exception)
    raise found  # not a lookup error class: a bug, answered 500 and logged


async def _write(
    session: AsyncSession,
    prepared: list[_Prepared],
    lines: dict[int, NewLabelLine],
    limits: InboxLimits,
    window: tuple[DuplicateWindow, str, str] | None = None,
) -> _Written:
    """One transaction: re-check the keys, insert the lines, record the keys.

    ``window`` is (window, caller, request hash) of a keyless request: under the write lock the
    entry is looked at again and, when this request is the first, reserved before the lines are
    written, so a concurrent identical request is answered as a duplicate of it. A request that
    then fails gives the entry back.
    """
    written = _Written()
    for attempt in range(_MAX_WRITE_ATTEMPTS):
        written = _Written()
        reserved = False
        try:
            async with write_transaction(session):
                if window is not None:
                    earlier = window[0].recall(window[1], window[2])
                    if isinstance(earlier, list):
                        written.replay = earlier
                        return written
                for p in prepared:
                    if p.scope is not None:
                        # Under the lock: a request that finished meanwhile is seen here.
                        try:
                            hit = await lookup(session, p.scope, p.body_hash)
                        except IdempotencyConflictError:
                            raise _conflict(p.index) from None
                        if hit is not None:
                            written.outcomes[p.index] = _duplicate(hit)
                            continue
                    result = await add_label_line(session, lines[p.index], limits=limits)
                    written.revision = result.revision
                    written.outcomes[p.index] = _Outcome(
                        result.item_id, result.outcome, False, result.revision
                    )
                    if p.scope is not None:
                        try:
                            recorded = await remember(
                                session,
                                p.scope,
                                p.body_hash,
                                item_id=result.item_id,
                                outcome=result.outcome,
                            )
                        except IdempotencyConflictError:
                            raise _conflict(p.index) from None
                        if recorded.replayed:
                            raise _LostRaceError
                if window is not None:
                    window[0].remember(
                        window[1], window[2], [written.outcomes[p.index] for p in prepared]
                    )
                    reserved = True
            await session.commit()
            return written
        except _LostRaceError:
            # The transaction is rolled back, our line included; the retry finds the winner.
            _log.info("inbox add lost an idempotency race (attempt %d)", attempt + 1)
        except BaseException:
            if reserved and window is not None:
                window[0].forget(window[1], window[2])
            raise
    raise RuntimeError("inbox add kept losing the idempotency race")


@router.post(
    "/items",
    response_model=InboxAddResponse,
    summary="Add lines to the print inbox",
    description=(
        "Adds 1 to 50 lines. Each has a `lookup`, `data` or both: a lookup is resolved now "
        "(through the lookup gate, one deadline) and stored as the snapshot; `data` alone is a "
        "`manual` line; `data` with a lookup is display data used only when the source cannot "
        "be reached (the line is then parked incomplete). All or nothing per request. "
        "A retry with the same `idempotency_key` (or `Idempotency-Key` header for a single "
        "item) adds nothing and answers the first result with `duplicate: true`; without a key "
        "the same request within 60 seconds is a duplicate. The answer never contains the "
        "stored snapshot. Scope `inbox`, which `read`, `print` and `admin` satisfy."
    ),
    openapi_extra=body_openapi_extra(InboxAddRequest),
    responses=_ADD_RESPONSES,
)
async def add_items(
    request: Request,
    session: SessionDep,
    auth: InboxAuth,
    body: Annotated[InboxAddRequest, Depends(capped_json(InboxAddRequest, INBOX_BODY_LIMIT))],
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", pattern=IDEMPOTENCY_KEY_PATTERN)
    ] = None,
) -> InboxAddResponse:
    caller = _caller(auth)
    prepared = _prepare(body, _effective_keys(body, idempotency_key), caller)
    state = request.app.state
    window: DuplicateWindow | None = None
    window_hash: str | None = None
    if all(p.scope is None for p in prepared):
        window = getattr(state, "inbox_duplicate_window", None)
        if window is None:
            window = state.inbox_duplicate_window = DuplicateWindow(DUPLICATE_WINDOW_S)
        window_hash = request_hash([p.body_hash for p in prepared])
        earlier = window.recall(caller, window_hash)
        if isinstance(earlier, list):
            return _response(await _current_revision(session), earlier, replay=True)

    # Idempotency first: a retry answers from the record with no upstream call.
    hits: dict[int, _Outcome] = {}
    for p in prepared:
        if p.scope is None:
            continue
        try:
            hit = await lookup(session, p.scope, p.body_hash)
        except IdempotencyConflictError:
            raise _conflict(p.index) from None
        if hit is not None:
            hits[p.index] = _duplicate(hit)

    todo = [p for p in prepared if p.index not in hits]
    outcomes: dict[int, _Outcome] = dict(hits)
    revision: int | None = None
    if todo:
        wanted = {
            (p.item.lookup.app, p.item.lookup.identifier): None
            for p in todo
            if p.item.lookup is not None
        }
        found: dict[tuple[str, str], LabelData | Exception] = {}
        if wanted:
            charge_lookup_fan_out(auth, len(wanted))
            found = await _fetch_all(wanted)
        origin, origin_detail = await _origin(session, auth)
        lines = {
            p.index: _build_line(
                p,
                found.get((p.item.lookup.app, p.item.lookup.identifier)) if p.item.lookup else None,
                origin=origin,
                origin_detail=origin_detail,
            )
            for p in todo
        }
        limits = InboxLimits.from_store(state.settings_store)
        guard = (window, caller, window_hash) if window is not None and window_hash else None
        written = await _write(session, todo, lines, limits, guard)
        if written.replay is not None:
            return _response(await _current_revision(session), written.replay, replay=True)
        outcomes.update(written.outcomes)
        revision = written.revision
        added = [o.item_id for o in written.outcomes.values() if not o.duplicate and o.item_id]
        if added:
            summary: InboxSummary = await inbox_summary(session)
            publish_changed(
                getattr(state, "event_bus", None),
                revision=summary.revision,
                reason="added",
                item_ids=added,
                lines=summary.lines,
                labels=summary.labels,
                waiting=summary.waiting,
            )
    if revision is None:
        revision = await _current_revision(session)
    return _response(revision, [outcomes[p.index] for p in prepared])


# ------------------------------------------------------------------ changing and removing

_CHANGE_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"description": "`inbox_item_not_found`."},
    409: {
        "description": (
            "`inbox_item_changed` (the current line is in `error_detail`) or `inbox_changed`."
        )
    },
    413: {"description": "`body_too_large`: the body is larger than 256 KiB."},
    422: {"description": "`invalid_request` or `layout_kind_not_supported`."},
}


async def _line_detail(session: AsyncSession, item: InboxItem) -> dict[str, Any]:
    """A line as the API shows it, for an error detail: never the model raw (no QR payload)."""
    images = await _image_metadata(session)
    return item_read(item, image=images.get(item.id)).model_dump(mode="json")


async def _changed_error(session: AsyncSession, exc: InboxItemChangedError) -> HTTPException:
    current = await session.get(InboxItem, exc.item_id, populate_existing=True)
    if current is None:  # removed in between: the caller's line is gone
        return _error(404, "inbox_item_not_found", "The inbox line does not exist.")
    return _error(409, exc.error_code, exc.message, await _line_detail(session, current))


async def _publish_removed(request: Request, session: AsyncSession, removed: list[UUID]) -> int:
    summary: InboxSummary = await inbox_summary(session)
    publish_changed(
        getattr(request.app.state, "event_bus", None),
        revision=summary.revision,
        reason="removed",
        item_ids=removed,
        lines=summary.lines,
        labels=summary.labels,
        waiting=summary.waiting,
    )
    return summary.revision


@router.patch(
    "/items/{item_id}",
    response_model=InboxItemRead,
    summary="Change a line of the print inbox",
    description=(
        "Changes `copies` and/or `layout` (the tagged layout reference) of a line if `version` "
        "is still current; a change bumps `version`. A stale version answers 409 "
        "`inbox_item_changed` with the current line. Scope `print`."
    ),
    openapi_extra=body_openapi_extra(InboxPatchRequest),
    responses=_CHANGE_RESPONSES,
)
async def patch_item(
    item_id: Annotated[UUID, Path()],
    request: Request,
    session: SessionDep,
    _auth: PrintAuth,
    body: Annotated[InboxPatchRequest, Depends(capped_json(InboxPatchRequest, INBOX_BODY_LIMIT))],
) -> InboxItemRead:
    limits = InboxLimits.from_store(request.app.state.settings_store)
    try:
        async with write_transaction(session):
            item = await update_item(
                session,
                item_id,
                body.version,
                copies=body.copies,
                layout=body.layout,
                limits=limits,
            )
        await session.commit()
    except InboxItemChangedError as exc:
        raise await _changed_error(session, exc) from None
    summary: InboxSummary = await inbox_summary(session)
    publish_changed(
        getattr(request.app.state, "event_bus", None),
        revision=summary.revision,
        reason="updated",
        item_ids=[item.id],
        lines=summary.lines,
        labels=summary.labels,
        waiting=summary.waiting,
    )
    images = await _image_metadata(session)
    return item_read(item, image=images.get(item.id))


@router.delete(
    "/items/{item_id}",
    response_model=InboxRemoveResponse,
    summary="Remove one line from the print inbox",
    description="Removes the line if `version` is still current. Scope `print`.",
    responses=_CHANGE_RESPONSES,
)
async def delete_item(
    item_id: Annotated[UUID, Path()],
    request: Request,
    session: SessionDep,
    _auth: PrintAuth,
    version: Annotated[int, Query(ge=1)],
) -> InboxRemoveResponse:
    return await _remove(request, session, [(item_id, version)])


@router.post(
    "/remove",
    response_model=InboxRemoveResponse,
    summary="Remove several lines from the print inbox",
    description=(
        "Removes the listed lines, all or nothing: one unknown line (404) or stale version "
        "(409 `inbox_item_changed`) removes none. Scope `print`."
    ),
    openapi_extra=body_openapi_extra(InboxRemoveRequest),
    responses=_CHANGE_RESPONSES,
)
async def remove_items(
    request: Request,
    session: SessionDep,
    _auth: PrintAuth,
    body: Annotated[InboxRemoveRequest, Depends(capped_json(InboxRemoveRequest, INBOX_BODY_LIMIT))],
) -> InboxRemoveResponse:
    return await _remove(request, session, [(ref.id, ref.version) for ref in body.items])


async def _remove(
    request: Request, session: AsyncSession, refs: list[tuple[UUID, int]]
) -> InboxRemoveResponse:
    try:
        async with write_transaction(session):
            removed = await remove_lines(session, refs)
        await session.commit()
    except InboxItemChangedError as exc:
        raise await _changed_error(session, exc) from None
    revision = await _publish_removed(request, session, removed)
    return InboxRemoveResponse(revision=revision, removed=removed)


@router.delete(
    "",
    response_model=InboxRemoveResponse,
    summary="Clear the print inbox",
    description=(
        "Removes every line if `revision` is the current inbox revision, otherwise 409 "
        "`inbox_changed` with the current revision. Scope `print`."
    ),
    openapi_extra=body_openapi_extra(InboxClearRequest),
    responses=_CHANGE_RESPONSES,
)
async def clear_inbox(
    request: Request,
    session: SessionDep,
    _auth: PrintAuth,
    body: Annotated[InboxClearRequest, Depends(capped_json(InboxClearRequest, INBOX_BODY_LIMIT))],
) -> InboxRemoveResponse:
    async with write_transaction(session):
        removed = await clear(session, body.revision)
    await session.commit()
    if not removed:
        return InboxRemoveResponse(revision=await _current_revision(session), removed=[])
    revision = await _publish_removed(request, session, removed)
    return InboxRemoveResponse(revision=revision, removed=removed)
