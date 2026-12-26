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
from app.api.webhook_call_log import record as record_call
from app.auth.dependencies import AuthContext, charge_lookup_fan_out
from app.auth.scope_deps import require_inbox, require_print, require_read
from app.db.session import get_session
from app.inbox.events import InboxSummary, inbox_summary, publish_changed, warning_days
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
from app.inbox.legacy_cart import legacy_layout
from app.inbox.lookup import lookup_snapshot
from app.inbox.service import (
    MAX_COPIES,
    NO_KEY,
    InboxFullError,
    InboxItemChangedError,
    InboxKeyLimitError,
    InboxLimits,
    LineAuthor,
    NewLabelLine,
    add_label_line,
    clear,
    remove_lines,
    update_item,
)
from app.inbox.snapshot import to_snapshot
from app.integrations.base import StoredRefPlugin
from app.integrations.capabilities import LABEL_DEFAULTS_APPS
from app.integrations.registry import IntegrationRegistry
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
    InboxImportRequest,
    InboxImportResponse,
    InboxImportResult,
    InboxItemIn,
    InboxItemRead,
    InboxLimitsRead,
    InboxPatchRequest,
    InboxRead,
    InboxRemoveRequest,
    InboxRemoveResponse,
    InboxSummaryResponse,
    item_read,
    summary_read,
)
from app.schemas.label_data import LabelData, LabelDefaults, stored_display
from app.schemas.print_request import RawLabelData
from app.services.errors import (
    AmbiguousLookupError,
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupDeadlineError,
    LookupRefusedError,
    LookupTooBroadError,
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
    409: {
        "description": (
            "`inbox_full`; `inbox_key_limit_reached` (a key below admin scope holds at most 80 % "
            "of the inbox; `error_detail` has `held`, `cap` and `scope`); or "
            "`idempotency_conflict` (names the item index only)."
        )
    },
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
        items=[
            item_read(item, image=images.get(item.id), freshness=str(store.get("inbox.freshness")))
            for item in items
        ],
        limits=_limits_read(limits),
        freshness=str(store.get("inbox.freshness")),
        summary=summary_read(summary),
    )


def _limits_read(limits: InboxLimits) -> InboxLimitsRead:
    return InboxLimitsRead(
        max_items=limits.max_items,
        expiry_days=limits.expiry_days,
        warning_days=warning_days(),
    )


@router.get(
    "/summary",
    response_model=InboxSummaryResponse,
    summary="Count the print inbox",
    description=(
        "The `revision`, the limits and the counts of `GET /inbox` without the lines: what a "
        "client that only shows numbers (the notification centre) reads after an event."
    ),
)
async def get_inbox_summary(
    request: Request, session: SessionDep, _auth: ReadAuth
) -> InboxSummaryResponse:
    summary = await inbox_summary(session)
    limits = InboxLimits.from_store(request.app.state.settings_store)
    return InboxSummaryResponse(
        revision=summary.revision, limits=_limits_read(limits), summary=summary_read(summary)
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
    layout: dict[str, Any] | None
    """The layout the caller sent, validated; ``None``: the integration's default."""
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
    """Who an idempotency key belongs to (spec 6.5): the key, else the SSO user, else the source.

    A browser session carries the id of the key it was minted from. The Pangolin Basic bypass and
    a bootstrap session have neither a key nor a user: each is one shared credential, so each is
    one caller, named by its ``auth.source`` (``pangolin-bypass``, ``bootstrap``). The spec's
    literal ``webhook`` belongs to the legacy webhook secret, which does not reach this route.
    """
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
            layout = validate_layout(item.layout) if item.layout is not None else None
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


async def _recorded(
    session: AsyncSession, index: int, scope: str | None, body_hash: str
) -> _Outcome | None:
    """The outcome a record of the idempotency key answers with, or ``None`` without one.

    The one lookup/conflict step of the add and the import route, before the lookups (to answer
    a retry with no upstream call) and again under the write lock; a key reused with a different
    request raises the 409 of line ``index``.
    """
    if scope is None:
        return None
    try:
        hit = await lookup(session, scope, body_hash)
    except IdempotencyConflictError:
        raise _conflict(index) from None
    return None if hit is None else _duplicate(hit)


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


def _default_layout(defaults: LabelDefaults, found: LabelData | None) -> dict[str, Any]:
    """The layout of a line the caller sent none for: a Kept item with facts takes its kind's
    style and direction (``kept_style``, 1.9.0 P5b); any other item the kind's generic type."""
    if found is None or found.kept is None:
        return {"kind": "content_type", "content_type": defaults.classic_content_type}
    layout: dict[str, Any] = {
        "kind": "kept_style",
        "style": defaults.style,
        "orientation": defaults.orientation,
    }
    if defaults.style == "classic":
        layout["classic"] = {
            "content_type": defaults.classic_content_type,
            "layout_preset": defaults.classic_layout_preset,
        }
    return layout


def _effective(p: _Prepared, found: LabelData | None) -> tuple[dict[str, Any], int]:
    """The layout and copies of a line: what the caller sent, else the integration's defaults.

    Only the integration knows how its item is printed (Kept: two copies for a box, one for a place
    or a thing, in the format of the kind), so a caller that sends neither gets those; without
    them and without defaults the line is refused rather than given a guessed layout.
    """
    defaults = found.label_defaults if found is not None else None
    layout = p.layout
    if layout is None:
        if defaults is None:
            raise _error(
                422,
                "invalid_request",
                "The item needs a layout: the integration has no default for it.",
                {"item_index": p.index},
            )
        layout = validate_layout(_default_layout(defaults, found))
    copies = p.item.copies
    if copies is None:
        copies = defaults.copies if defaults is not None else 1
    return layout, copies


def _stored_ref(app: str, identifier: str, found: object) -> str:
    """The reference a line is stored and merged under (one per item, see ``StoredRefPlugin``)."""
    plugin: object = IntegrationRegistry.all().get(app)
    if isinstance(found, LabelData) and isinstance(plugin, StoredRefPlugin):
        return plugin.stored_ref(identifier, found)
    return identifier


def _build_line(
    p: _Prepared,
    found: LabelData | Exception | None,
    *,
    origin: str,
    origin_detail: str | None,
    author: LineAuthor = NO_KEY,
) -> NewLabelLine:
    item = p.item
    if item.lookup is None:
        assert item.data is not None
        layout, copies = _effective(p, None)
        return NewLabelLine(
            source_app="manual",
            item_ref=None,
            layout=layout,
            snapshot=_snapshot(item.data),
            copies=copies,
            refreshable=False,
            origin=origin,
            origin_detail=origin_detail,
            author=author,
        )
    detail = {"item_index": p.index}
    if isinstance(found, LabelData):
        layout, copies = _effective(p, found)
        return NewLabelLine(
            source_app=item.lookup.app,
            item_ref=_stored_ref(item.lookup.app, item.lookup.identifier, found),
            layout=layout,
            snapshot=_snapshot(found),
            copies=copies,
            refreshable=True,
            origin=origin,
            origin_detail=origin_detail,
            author=author,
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
    if isinstance(found, LookupRefusedError):  # before LookupFailedError: it is the subclass
        # What the app knows (the candidates' names and ids) only for a caller who may read.
        known = {} if author.inbox_only else found.detail()
        raise _error(found.status, found.code, found.message, {**detail, **known})
    if isinstance(found, LookupFailedError | LookupDeadlineError):
        defaults_app = item.lookup.app in LABEL_DEFAULTS_APPS
        if p.layout is None and not defaults_app:
            _effective(p, None)  # no default will ever come: the caller's error, answered at once
        # An integration with defaults needs its answer for what the caller left out (the layout,
        # the copies of the kind): down is a transient 503, not a client error and not a guess.
        missing = p.layout is None or p.item.copies is None
        if item.data is None or (defaults_app and missing):
            raise _error(
                503,
                "integration_unavailable",
                "The integration could not be reached.",
                detail,
                headers={"Retry-After": str(RETRY_AFTER_S)},
            )
        # The source is down and the caller sent display data: park from it, incomplete.
        layout, copies = _effective(p, None)
        return NewLabelLine(
            source_app=item.lookup.app,
            item_ref=item.lookup.identifier,
            layout=layout,
            # Display fields only: a client-supplied QR payload or listing is never stored
            # under an integration's name (spec 13.2); a refresh fetches the real data.
            snapshot=_snapshot(
                {
                    **stored_display(item.lookup.app, item.data.title, item.data.primary_id),
                    "secondary": item.data.secondary,
                }
            ),
            copies=copies,
            refreshable=True,
            origin=origin,
            origin_detail=origin_detail,
            snapshot_complete=False,
            author=author,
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
                    # Under the lock: a request that finished meanwhile is seen here.
                    known = await _recorded(session, p.index, p.scope, p.body_hash)
                    if known is not None:
                        written.outcomes[p.index] = known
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
                await session.commit()  # inside: a failing commit is rolled back as well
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
        known = await _recorded(session, p.index, p.scope, p.body_hash)
        if known is not None:
            hits[p.index] = known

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
            # The reads above (authentication, the idempotency pre-check) left a transaction
            # open; end it so a lookup that takes seconds does not hold a WAL snapshot.
            if session.in_transaction():
                await session.rollback()
            charge_lookup_fan_out(auth, len(wanted))
            found = await _fetch_all(wanted)
        origin, origin_detail = await _origin(session, auth)
        lines = {
            p.index: _build_line(
                p,
                found.get((p.item.lookup.app, p.item.lookup.identifier)) if p.item.lookup else None,
                origin=origin,
                origin_detail=origin_detail,
                author=LineAuthor.of(auth),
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
            record_call(request, inbox_item_ids=added)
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


# ------------------------------------------------------------------ importing the old local cart

_IMPORT_RESPONSES: dict[int | str, dict[str, Any]] = {
    403: {"description": "The key has the `inbox` scope only: an import needs `read`."},
    409: {
        "description": (
            "`inbox_full` or `inbox_key_limit_reached`: the lines that fitted are kept; "
            "`error_detail` holds the revision and one result per line, the others with outcome "
            "`refused`."
        )
    },
    413: {"description": "`body_too_large`: the body is larger than 256 KiB."},
    422: {"description": "`invalid_request`: for example more than 500 lines."},
}


@dataclass
class _ImportLine:
    index: int
    app: str
    identifier: str
    name: str
    layout: dict[str, Any]
    copies: int
    scope: str
    body_hash: str


@dataclass
class _Imported:
    outcomes: dict[int, _Outcome] = field(default_factory=dict)
    complete: dict[int, bool] = field(default_factory=dict)
    refused: list[int] = field(default_factory=list)
    limit: InboxFullError | None = None
    """Why lines were refused: the inbox is full, or the key's share of it is."""
    revision: int | None = None


def _import_prepare(body: InboxImportRequest) -> list[_ImportLine]:
    prepared: list[_ImportLine] = []
    for index, item in enumerate(body.lines):
        prepared.append(
            _ImportLine(
                index=index,
                app=item.app,
                identifier=item.id,
                name=item.name,
                layout=legacy_layout(item.app, item.content_type),
                copies=min(MAX_COPIES, max(1, item.copies)),
                # The "import" prefix keeps these records out of the add route's namespace
                # (``<caller>:<key>``): a device id can equal an API key id or an auth source.
                # One record per device, app and id, so two tabs or a retry import once. The
                # hash is the identity too: the same line with other copies is still the same
                # line, never a conflict.
                scope=scope_key("import", f"{body.device_id}:{item.app}:{item.id}"),
                body_hash=request_hash({"app": item.app, "id": item.id}),
            )
        )
    return prepared


_IMPORT_REFUSALS: tuple[tuple[type[Exception], str], ...] = (
    (UnknownAppError, "integration_unknown_app"),  # before LookupFailedError: its subclass
    (AppLookupNotFoundError, "app-lookup-not-found"),
    (AmbiguousLookupError, "app-lookup-ambiguous"),  # before LookupFailedError: its subclass
    (LookupTooBroadError, "app-lookup-too-broad"),
    (IntegrationNotConfiguredError, "integration_not_configured"),
)


def _import_refusal(found: LabelData | Exception | None) -> str | None:
    """Why a looked-up line is refused: the source does not know it (nothing is stored)."""
    if isinstance(found, Exception):
        for cls, code in _IMPORT_REFUSALS:
            if isinstance(found, cls):
                return code
    return None


def _import_line(
    p: _ImportLine,
    found: LabelData | Exception | None,
    *,
    origin: str,
    origin_detail: str | None,
    author: LineAuthor,
) -> NewLabelLine:
    """A looked-up line; when the source is down (only then) the name only, incomplete (B31)."""
    if isinstance(found, Exception) and not isinstance(
        found, LookupFailedError | LookupDeadlineError
    ):
        raise found  # not a lookup error class: a bug, answered 500 and logged
    return NewLabelLine(
        source_app=p.app,
        item_ref=_stored_ref(p.app, p.identifier, found),
        layout=p.layout,
        snapshot=_snapshot(
            found if isinstance(found, LabelData) else stored_display(p.app, p.name, None)
        ),
        copies=p.copies,
        refreshable=True,
        origin=origin,
        origin_detail=origin_detail,
        snapshot_complete=isinstance(found, LabelData),
        author=author,
    )


async def _import_write(
    session: AsyncSession,
    prepared: list[_ImportLine],
    lines: dict[int, NewLabelLine],
    limits: InboxLimits,
) -> _Imported:
    """One transaction: lines in order until the inbox is full; the rest are refused."""
    for attempt in range(_MAX_WRITE_ATTEMPTS):
        done = _Imported()
        try:
            async with write_transaction(session):
                for p in prepared:
                    # The hash is the identity here, so a conflict cannot arise.
                    known = await _recorded(session, p.index, p.scope, p.body_hash)
                    if known is not None:
                        done.outcomes[p.index] = known
                        continue
                    if done.refused:
                        done.refused.append(p.index)  # the inbox is full: no line is skipped
                        continue
                    try:
                        result = await add_label_line(session, lines[p.index], limits=limits)
                    except InboxFullError as exc:
                        done.limit = exc
                        done.refused.append(p.index)  # raised before any change to the line
                        continue
                    done.revision = result.revision
                    done.complete[p.index] = lines[p.index].snapshot_complete
                    done.outcomes[p.index] = _Outcome(
                        result.item_id, result.outcome, False, result.revision
                    )
                    recorded = await remember(
                        session,
                        p.scope,
                        p.body_hash,
                        item_id=result.item_id,
                        outcome=result.outcome,
                    )
                    if recorded.replayed:
                        raise _LostRaceError
                await session.commit()
            return done
        except _LostRaceError:
            _log.info("inbox import lost an idempotency race (attempt %d)", attempt + 1)
    raise RuntimeError("inbox import kept losing the idempotency race")


async def _stored_completeness(session: AsyncSession, ids: list[UUID]) -> dict[UUID, bool]:
    if not ids:
        return {}
    rows = (await session.execute(select(InboxItem).where(col(InboxItem.id).in_(ids)))).scalars()
    return {row.id: row.snapshot_complete for row in rows}


@router.post(
    "/import",
    response_model=InboxImportResponse,
    summary="Import the browser's old local cart (once)",
    description=(
        "Moves up to 500 lines of the old `lph.cart` into the print inbox. Each line is "
        "looked up for a snapshot; when the source cannot answer, the line is stored with its "
        "name only and `snapshot_complete: false`. Lines merge by identity. One record per "
        "`device_id`, app and id makes a second import of the same device (two tabs, a retry "
        "after a lost answer) a duplicate. When the inbox is full the lines that fitted are "
        "kept and the answer is 409 `inbox_full` with a result per line. Scope `read`; a key "
        "with the `inbox` scope only is refused."
    ),
    openapi_extra=body_openapi_extra(InboxImportRequest),
    responses=_IMPORT_RESPONSES,
)
async def import_cart(
    request: Request,
    session: SessionDep,
    auth: ReadAuth,
    body: Annotated[InboxImportRequest, Depends(capped_json(InboxImportRequest, INBOX_BODY_LIMIT))],
) -> InboxImportResponse:
    state = request.app.state
    prepared = _import_prepare(body)
    # Idempotency first: a retry answers from the records with no upstream call.
    done = _Imported()
    for p in prepared:
        known = await _recorded(session, p.index, p.scope, p.body_hash)
        if known is not None:
            done.outcomes[p.index] = known
    todo = [p for p in prepared if p.index not in done.outcomes]
    lines: dict[int, NewLabelLine] = {}
    reasons: dict[int, str] = {}
    if todo:
        wanted = {(p.app, p.identifier): None for p in todo}
        charge_lookup_fan_out(auth, len(wanted))
        found = await _fetch_all(wanted)
        origin, origin_detail = await _origin(session, auth)
        for p in todo:
            result = found.get((p.app, p.identifier))
            reason = _import_refusal(result)
            if reason is not None:
                reasons[p.index] = reason
            else:
                lines[p.index] = _import_line(
                    p,
                    result,
                    origin=origin,
                    origin_detail=origin_detail,
                    author=LineAuthor.of(auth),
                )
        todo = [p for p in todo if p.index in lines]
        limits = InboxLimits.from_store(state.settings_store)
        written = await _import_write(session, todo, lines, limits)
        written.outcomes = {**done.outcomes, **written.outcomes}
        done = written
    ids = [o.item_id for o in done.outcomes.values() if o.duplicate and o.item_id is not None]
    stored = await _stored_completeness(session, ids)
    over_share = isinstance(done.limit, InboxKeyLimitError)
    full = "inbox_key_limit_reached" if over_share else "inbox_full"
    results: list[InboxImportResult] = []
    for p in prepared:
        outcome = done.outcomes.get(p.index)
        if outcome is None:  # refused: the source does not know it, or the inbox was full
            results.append(
                InboxImportResult(
                    index=p.index,
                    outcome="refused",
                    item_id=None,
                    duplicate=False,
                    snapshot_complete=None,
                    reason=reasons.get(p.index, full),  # type: ignore[arg-type]
                )
            )
            continue
        results.append(
            InboxImportResult(
                index=p.index,
                outcome=outcome.outcome,  # type: ignore[arg-type]
                item_id=outcome.item_id,
                duplicate=outcome.duplicate,
                snapshot_complete=(
                    stored.get(outcome.item_id)
                    if outcome.duplicate and outcome.item_id is not None
                    else done.complete.get(p.index)
                ),
            )
        )
    revision = done.revision if done.revision is not None else await _current_revision(session)
    added = [o.item_id for o in done.outcomes.values() if not o.duplicate and o.item_id]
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
    if done.refused:
        raise _error(
            409,
            full,
            "This API key's share of the print inbox is used up; the lines that fitted were "
            "imported."
            if over_share
            else "The print inbox is full; the lines that fitted were imported.",
            {
                "revision": revision,
                "results": [r.model_dump(mode="json") for r in results],
            },
        )
    return InboxImportResponse(revision=revision, results=results)


# ------------------------------------------------------------------ changing and removing

_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"description": "`inbox_item_not_found`."}}
_TOO_LARGE: dict[int | str, dict[str, Any]] = {
    413: {"description": "`body_too_large`: the body is larger than 256 KiB."}
}
_ITEM_CHANGED: dict[int | str, dict[str, Any]] = {
    409: {
        "description": "`inbox_item_changed`: the current line is in `error_detail`.",
    }
}

# Only what each route can answer: the one with a query parameter has no body to be too large,
# and the clear route addresses no single line.
_CHANGE_RESPONSES: dict[int | str, dict[str, Any]] = {
    **_NOT_FOUND,
    **_ITEM_CHANGED,
    **_TOO_LARGE,
    422: {"description": "`invalid_request` or `layout_kind_not_supported`."},
}
_PATCH_RESPONSES: dict[int | str, dict[str, Any]] = {
    **_CHANGE_RESPONSES,
    409: {
        "description": (
            "`inbox_item_changed`: the current line is in `error_detail`. `inbox_full` or "
            "`inbox_key_limit_reached`: more copies do not fit. Raising the copies of a line "
            "another key (or a person) holds makes the caller its holder, so the whole line must "
            "fit the caller's share; nothing is changed when it does not."
        )
    },
}
_DELETE_ITEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    **_NOT_FOUND,
    **_ITEM_CHANGED,
    422: {"description": "`invalid_request`: `version` is missing or below 1."},
}
_REMOVE_RESPONSES: dict[int | str, dict[str, Any]] = {
    **_NOT_FOUND,
    **_ITEM_CHANGED,
    **_TOO_LARGE,
    422: {"description": "`invalid_request`."},
}
_CLEAR_RESPONSES: dict[int | str, dict[str, Any]] = {
    409: {"description": "`inbox_changed`: the current revision is in `error_detail`."},
    **_TOO_LARGE,
    422: {"description": "`invalid_request`."},
}


async def _line_detail(session: AsyncSession, item: InboxItem, freshness: str) -> dict[str, Any]:
    """A line as the API shows it, for an error detail: never the model raw (no QR payload)."""
    images = await _image_metadata(session)
    return item_read(item, image=images.get(item.id), freshness=freshness).model_dump(mode="json")


async def _changed_error(
    session: AsyncSession, exc: InboxItemChangedError, freshness: str
) -> HTTPException:
    current = await session.get(InboxItem, exc.item_id, populate_existing=True)
    if current is None:  # removed in between: the caller's line is gone
        return _error(404, "inbox_item_not_found", "The inbox line does not exist.")
    return _error(409, exc.error_code, exc.message, await _line_detail(session, current, freshness))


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
        "is still current; a change bumps `version`. A request that asks for what the line "
        "already is changes nothing: the line comes back as it is, with no new `version`, no "
        "new `revision` and no event. A stale version answers 409 `inbox_item_changed` with "
        "the current line. Scope `print`."
    ),
    openapi_extra=body_openapi_extra(InboxPatchRequest),
    responses=_PATCH_RESPONSES,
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
                author=LineAuthor.of(_auth),
            )
            await session.commit()
    except InboxItemChangedError as exc:
        raise await _changed_error(
            session, exc, str(request.app.state.settings_store.get("inbox.freshness"))
        ) from None
    if item.version != body.version:  # a request that changed nothing announces nothing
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
    return item_read(
        item,
        image=images.get(item.id),
        freshness=str(request.app.state.settings_store.get("inbox.freshness")),
    )


@router.delete(
    "/items/{item_id}",
    response_model=InboxRemoveResponse,
    summary="Remove one line from the print inbox",
    description="Removes the line if `version` is still current. Scope `print`.",
    responses=_DELETE_ITEM_RESPONSES,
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
    responses=_REMOVE_RESPONSES,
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
        raise await _changed_error(
            session, exc, str(request.app.state.settings_store.get("inbox.freshness"))
        ) from None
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
    responses=_CLEAR_RESPONSES,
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
