# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tape print from the print inbox: ``POST /api/v1/inbox/print/{printer_key}`` (P3 spec 8.4).

The client sends line ids and the versions it saw. Order of one request:

1. the printer is resolved and the caller's access checked (the batch route's code, nothing is
   claimed yet),
2. one short transaction claims the lines (a stale version answers 409 ``inbox_item_changed``, a
   line another print holds 409 ``inbox_item_printing``),
3. the lines are resolved per the freshness setting (lookups are charged to the key first; no
   lookup, render or network call runs inside a write transaction),
4. one batch goes through ``dispatch_batch`` (the batch route's path),
5. only after the queue accepted it, a second short transaction removes the printed lines.

The claim is released on every exit before step 5, so a refused print keeps every line. A crash
between 4 and 5 leaves a printed line in the inbox; it never loses an unprinted one. Events go out
after their commit (``claims`` publishes them).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.batch_target import (
    DISPATCH_REFUSALS,
    batch_response,
    dispatch_refusal,
    record_batch,
    resolve_tape_target,
)
from app.api.inbox_body import INBOX_BODY_LIMIT, body_openapi_extra, capped_json
from app.api.print_errors import print_error_responses
from app.auth.dependencies import AuthContext, charge_lookup_fan_out
from app.auth.scope_deps import require_print
from app.db.session import get_session
from app.inbox.claims import (
    ClaimedLine,
    LineRef,
    PrintedLine,
    claim_lines,
    finish_print,
    release_claim,
)
from app.inbox.layouts import InboxApiError
from app.inbox.resolve import ResolvedLine, read_once, resolve_line
from app.inbox.safe_log import log_failure
from app.inbox.service import InboxLineError
from app.inbox.snapshot import to_snapshot
from app.integrations.kept.label import print_form
from app.integrations.links import bound_settings
from app.schemas.content_type import ContentType
from app.schemas.inbox import (
    MAX_PRINT_LABELS,
    InboxPrintDataSource,
    InboxPrintRequest,
    InboxPrintResponse,
)
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.schemas.print_request import PrintOptions, PrintRequest, RawLabelData
from app.services.batch_dispatch import BatchItemMeta, dispatch_batch
from app.services.cut_resolution import backend_half_cut_supported, resolve_half_cut
from app.services.errors import (
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupDeadlineError,
    LookupRefusedError,
)
from app.services.lookup_gate import BatchDeadline
from app.services.lookup_service import AppLookupService, LookupFailedError, UnknownAppError

_log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/inbox", tags=["inbox"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
PrintAuth = Annotated[AuthContext, Depends(require_print)]

# Stateless, like the add route's service: it reads the plugin registry on every call.
lookup_service = AppLookupService()

RETRY_AFTER_S = 30
FRESH_MODES = ("fresh", "fresh_with_fallback")


class ImageLinesNotPrintableError(InboxApiError):
    """An image line is selected: printing images arrives with the compatible endpoint (P5)."""

    status = 422
    error_code = "image_lines_not_printable"
    message = "Image lines cannot be printed yet."


class SelectionTooLargeError(InboxApiError):
    status = 422
    error_code = "selection_too_large"
    message = "The selection holds more labels than one print takes."

    def __init__(self, labels: int) -> None:
        super().__init__()
        self.detail = {"labels": labels, "max": MAX_PRINT_LABELS}


def _error(
    status_code: int, code: str, message: str, detail: dict[str, Any] | None = None, **headers: str
) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error_code": code, "error_message": message, "error_detail": detail},
        headers=headers or None,
    )


def lookup_refusal(exc: Exception, item_id: UUID) -> Exception:
    """The answer for a lookup error under ``fresh``: fixed text, never the upstream's."""
    detail = {"item_id": str(item_id)}
    if isinstance(exc, AppLookupNotFoundError):
        return _error(
            404, "app-lookup-not-found", "The integration does not know this item.", detail
        )
    if isinstance(exc, IntegrationNotConfiguredError):
        return _error(
            503, "integration_not_configured", "The integration is not configured.", detail
        )
    if isinstance(exc, UnknownAppError):  # before LookupFailedError: it is the subclass
        return _error(
            422, "integration_unknown_app", "The requested integration is not available.", detail
        )
    if isinstance(exc, LookupRefusedError):  # before LookupFailedError: it is the subclass
        return _error(exc.status, exc.code, exc.message, {**detail, **exc.detail()})
    if isinstance(exc, LookupFailedError | LookupDeadlineError):
        return _error(
            503,
            "integration_unavailable",
            "The integration could not be reached.",
            detail,
            **{"Retry-After": str(RETRY_AFTER_S)},
        )
    return exc  # not a lookup error class: a bug, answered 500 and logged


def lookups_needed(lines: list[ClaimedLine], freshness: str) -> int:
    if freshness not in FRESH_MODES:
        return 0
    return sum(1 for line in lines if line.kind == "label" and line.refreshable and line.item_ref)


async def resolve_all(
    lines: list[ClaimedLine],
    freshness: str,
    *,
    refuse_without_address: bool = True,
    read_tape: Callable[[], Awaitable[int | None]] | None = None,
) -> list[ResolvedLine]:
    """Each line's data, looked up under one deadline; the first failure (in line order) wins."""
    deadline = BatchDeadline()
    outcomes = await asyncio.gather(
        *(
            resolve_line(
                line,
                freshness=freshness,
                lookup=lookup_service,
                deadline=deadline,
                refuse_without_address=refuse_without_address,
                read_tape=read_tape,
            )
            for line in lines
        ),
        return_exceptions=True,
    )
    for line, outcome in zip(lines, outcomes, strict=True):
        if isinstance(outcome, Exception):
            raise lookup_refusal(outcome, line.id) from None
        if isinstance(outcome, BaseException):
            raise outcome
    return [o for o in outcomes if isinstance(o, ResolvedLine)]


@dataclass(frozen=True)
class _Built:
    items: list[PrintRequest]
    meta: list[BatchItemMeta]


def _line_form(line: ClaimedLine, label: RawLabelData) -> tuple[ContentType, RawLabelData]:
    """The content type and the label a label line prints: its layout wins over the facts.

    A Kept style line prints the Kept label (the facts with the line's style and direction), a
    line without facts its generic label, a stored ``content_type`` line as stored. A row
    without a usable layout is a 422 (no writer produces one: ``validate_layout`` runs on every
    write), with the claim released, instead of a ``KeyError`` 500.
    """
    if not line.layout:
        raise InboxLineError
    try:
        return print_form(line.layout, label, bound_settings())
    except (KeyError, ValueError):
        raise InboxLineError from None


def _build(
    resolved: list[ResolvedLine],
    orientation: LabelOrientation | None = None,
    layout_preset: QlLayoutPreset | None = None,
) -> _Built:
    """One ``PrintRequest`` per line: the label clipped to the print bounds, the line's copies."""
    items: list[PrintRequest] = []
    meta: list[BatchItemMeta] = []
    for entry in resolved:
        line = entry.line
        assert entry.label is not None  # image lines were refused before
        content_type, data = _line_form(line, to_snapshot(entry.label))
        items.append(
            PrintRequest(
                content_type=content_type,
                data=data,
                options=PrintOptions(
                    copies=line.copies, orientation=orientation, layout_preset=layout_preset
                ),
            )
        )
        meta.append(
            BatchItemMeta(
                line.source_app,
                line.item_ref,
                entry.data_source,
                from_lookup=bool(line.refreshable and line.item_ref),
            )
        )
    return _Built(items, meta)


async def release_quietly(session: AsyncSession, claim_id: UUID, bus: Any) -> None:
    try:
        await release_claim(session, claim_id, bus=bus)
    except Exception as exc:
        # The claim expires on its own (five minutes); the original error is what the caller sees.
        # Type names only: that original error is chained to this one and can carry payload.
        log_failure(_log, "claim %s could not be released", claim_id, exc=exc)


async def _settle(
    session: AsyncSession,
    claim_id: UUID,
    lines: list[ClaimedLine],
    job_ids: list[UUID],
    bus: Any,
) -> tuple[list[UUID], list[UUID]]:
    """Remove the printed lines after the queue accepted: `(kept_changed, unsettled)`, no error.

    The batch is queued, so a failure here must not become an error answer that invites a retry
    and a second print. A failed settlement rolled back, so claim and versions are intact and one
    retry is safe. If that fails too, the lines stay and are reported as ``unsettled`` (printed,
    not removed); their claim stays held (expires after five minutes), so an immediate reprint
    answers 409 ``inbox_item_printing``.
    """
    printed = [PrintedLine(line.id, line.copies, line.version) for line in lines]
    for attempt in (1, 2):
        try:
            result = await finish_print(
                session, claim_id, printed, job_ids=[str(j) for j in job_ids], bus=bus
            )
        except Exception as exc:
            log_failure(
                _log,
                "claim %s: the printed lines could not be removed (try %d)",
                claim_id,
                attempt,
                exc=exc,
            )
            continue
        return result.kept_changed, []
    return [], [line.id for line in lines]


@router.post(
    "/print/{printer_key}",
    status_code=202,
    response_model=InboxPrintResponse,
    summary="Print inbox lines on a tape printer",
    description=(
        "Prints the listed lines as one batch (the batch route's path: the 50-label sub-jobs and "
        "their confirmation apply). `items` are line ids with the versions the client read. "
        "Each line is resolved per the `inbox.freshness` setting; the answer says per line "
        "where its data came from (`data_sources`). Only lines the queue accepted leave the "
        "inbox; a line changed or removed meanwhile stays and is listed in `kept_changed`. A "
        "refused print keeps every line. A line whose version is stale answers 409 "
        "`inbox_item_changed`, a line another print holds 409 `inbox_item_printing`, a page "
        "printer 409 `media_kind_mismatch`. `orientation` and `layout_preset` are the batch "
        "route's: omitted, the printer's stored default applies. More than 500 labels (copies "
        "counted) answer 422 "
        "`selection_too_large`, an image line 422 `image_lines_not_printable`. Scope `print`."
    ),
    openapi_extra=body_openapi_extra(InboxPrintRequest),
    responses=print_error_responses(
        "wrapped",
        extra={
            404: "`printer_not_found`, `inbox_item_not_found` or `app-lookup-not-found`.",
            409: (
                "`inbox_item_changed`, `inbox_item_printing` or `media_kind_mismatch` "
                "(a page printer)."
            ),
            413: "`body_too_large`: the body is larger than 256 KiB.",
            422: "`selection_too_large`, `image_lines_not_printable` or an invalid body.",
            429: "`too-many-queued-runs` or `rate_limit_exceeded`, with Retry-After.",
            503: "`integration_unavailable` (nothing printed) or the printer is unreachable.",
        },
    ),
)
async def print_inbox(
    printer_key: Annotated[str, Path(description="Printer slug or UUID")],
    request: Request,
    session: SessionDep,
    auth: PrintAuth,
    body: Annotated[InboxPrintRequest, Depends(capped_json(InboxPrintRequest, INBOX_BODY_LIMIT))],
) -> InboxPrintResponse:
    target = await resolve_tape_target(session, request, auth, printer_key)
    printer = target.printer
    printer_id = printer.id  # read before any rollback expires the row
    bus = getattr(request.app.state, "event_bus", None)
    freshness = str(request.app.state.settings_store.get("inbox.freshness"))
    refs = list({ref.id: LineRef(ref.id, ref.version) for ref in body.items}.values())

    claim_id, lines = await claim_lines(session, refs, bus=bus)
    queued = False  # once the queue accepted the batch, the claim is finish_print's
    try:
        if any(line.kind != "label" for line in lines):
            raise ImageLinesNotPrintableError
        labels = sum(line.copies for line in lines)
        if labels > MAX_PRINT_LABELS:
            raise SelectionTooLargeError(labels)

        # The request's token pays for the first lookup; 429 here, before any lookup runs.
        wanted = lookups_needed(lines, freshness)
        if wanted:
            charge_lookup_fan_out(auth, wanted)
        # A Kept style line needs the address only where the variant on this printer's tape draws
        # it (ADR 0090); the tape is read once, and only for a line that has no address to print.
        read_tape = read_once(target.service.loaded_tape_mm)

        built = _build(
            await resolve_all(lines, freshness, read_tape=read_tape),
            body.orientation,
            body.layout_preset,
        )

        use_half_cut = resolve_half_cut(
            body.half_cut_override,
            printer_default=bool(printer.cut_defaults_half_cut),
            backend_supports=backend_half_cut_supported(target.backend),
            labels=labels,
        )
        run_id = uuid4()
        label_ids: list[UUID] = []
        try:
            job_ids = await dispatch_batch(
                service=target.service,
                items=built.items,
                half_cut=use_half_cut,
                run_id=run_id,
                label_ids=label_ids,
                queue=getattr(request.app.state, "print_queue", None),
                printer_id=printer.id,
                api_key_id=auth.api_key_id,
                source_ip=auth.ip,
                item_meta=built.meta,
            )
        except DISPATCH_REFUSALS as exc:
            # The lookups above are not refunded: they ran. The queue is asked after them, so a
            # refused queue wastes them (accepted, spec 8.4 note).
            raise dispatch_refusal(exc, request) from exc
        queued = True
        try:
            batch = await record_batch(
                session,
                auth,
                printer_id=printer.id,
                run_id=run_id,
                job_ids=job_ids,
                label_ids=label_ids,
            )
        except Exception:
            # The queue has the batch: the labels print. Only the tracking row is lost, which must
            # neither become an error answer (a retry would print twice) nor leave the claim to
            # expire with the printed lines still in the inbox. Settle them as usual.
            _log.exception("claim %s: the batch tracking row could not be stored", claim_id)
            await session.rollback()
            batch = batch_response(printer_id, run_id, job_ids, label_ids)
    except BaseException:
        if not queued:
            await asyncio.shield(release_quietly(session, claim_id, bus))
        raise

    kept, unsettled = await _settle(session, claim_id, lines, job_ids, bus)
    return InboxPrintResponse(
        **batch.model_dump(),
        data_sources=[
            InboxPrintDataSource(item_id=line.id, data_source=meta.data_source)
            for line, meta in zip(lines, built.meta, strict=True)
        ],
        kept_changed=kept,
        unsettled=unsettled,
    )
