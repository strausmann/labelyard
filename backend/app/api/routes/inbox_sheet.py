# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Sheet preview and print from the inbox (P3 Task 11, spec 8.4).

``POST /api/v1/inbox/sheet/preview/{printer_key}`` (``read``) plans the selected lines onto one
sheet and draws them; it writes nothing and claims nothing. ``POST
/api/v1/inbox/sheet/print/{printer_key}`` (``print``) does what the existing sheet route does for
the same items, around an inbox claim:

1. the printer is resolved and the caller's access checked (nothing is claimed yet),
2. one short transaction claims the lines (a stale version answers 409 ``inbox_item_changed``, a
   line another print holds 409 ``inbox_item_printing``),
3. the lines are resolved per the freshness setting (lookups are charged to the key first),
4. the sheet route's own ``print_sheets`` reserves the cells and queues the page job,
5. only after the queue accepted it, a second short transaction removes the printed lines and
   reduces a partly placed line to its remainder (B40).

A sheet run is one sheet: the items it does not take are the leftover (``next_sheet``), and no
second placement is ever added. A line the sheet type cannot show is set aside
(``not_printable``) and the rest is placed. The claim is released on every exit before step 5.
Events go out after their commit (``claims`` publishes them).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.identity_hold import ensure_sheet_not_held
from app.api.inbox_body import INBOX_BODY_LIMIT, body_openapi_extra, capped_json
from app.api.print_errors import with_hub_stopping
from app.api.routes.inbox_print import (
    SelectionTooLargeError,
    lookup_service,
    lookups_needed,
    release_quietly,
    resolve_all,
)
from app.api.routes.sheet_common import actor, mapped, usable_printer
from app.auth.dependencies import AuthContext, charge_lookup_fan_out
from app.auth.scope_deps import require_print, require_read
from app.db import engine as db_engine
from app.db.session import get_session
from app.inbox.claims import (
    ClaimedLine,
    LineRef,
    PrintedLine,
    claim_lines,
    claimed_view,
    finish_print,
)
from app.inbox.layouts import KEPT_STYLE_KIND, InboxApiError
from app.inbox.resolve import FALLBACK_ERRORS, LinePreviewCache, ResolvedLine, resolve_line
from app.inbox.safe_log import log_failure
from app.inbox.service import InboxItemNotFoundError, lines_by_id
from app.inbox.sheet_plan import Expansion, expand, next_sheet, placed_counts
from app.integrations.links import preview_label_data, preview_qr_for
from app.models.job import Job
from app.models.printer import is_page_printer
from app.schemas.content_type import ContentType
from app.schemas.inbox import (
    MAX_PRINT_LABELS,
    InboxNotPrintable,
    InboxPrintDataSource,
    InboxRemoveRef,
    InboxSheetMapEntry,
    InboxSheetNext,
    InboxSheetPreview,
    InboxSheetPrintResponse,
    InboxSheetRequest,
    NotPrintableReason,
)
from app.schemas.label_data import LabelData, name_and_other
from app.schemas.sheet_print import SheetPreview, SheetPrintRequest, SheetPrintResponse
from app.services import render_slots
from app.services.errors import AmbiguousLookupError, LookupTooBroadError
from app.services.lookup_gate import BatchDeadline
from app.sheets import print_service
from app.sheets.cell_render import DEFAULT_CELL_RENDERER
from app.sheets.errors import (
    CellLabelTooLargeError,
    ItemContentMismatchError,
    MediaKindMismatchError,
    SheetApiError,
)

_log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/inbox", tags=["inbox"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
ReadAuth = Annotated[AuthContext, Depends(require_read)]
PrintAuth = Annotated[AuthContext, Depends(require_print)]
PrinterKey = Annotated[str, Path(max_length=100, description="Printer slug or UUID.")]

_PREVIEW_RETRY_AFTER_S = 1
_PREVIEW_CACHE_ATTR = "inbox_sheet_preview_cache"


class NothingPrintableError(InboxApiError):
    """Every selected line is set aside (``not_printable``): there is nothing to put on a sheet."""

    status = 422
    error_code = "nothing_printable"
    message = "None of the selected lines can be printed onto a sheet."


# ------------------------------------------------------------------ what both routes share


@dataclass
class _Resolved:
    """The lines of one request after resolving: what goes on the sheet and what is set aside."""

    lines: list[ClaimedLine]
    printable: list[ResolvedLine]
    resolved: list[ResolvedLine]
    excluded: dict[UUID, NotPrintableReason] = field(default_factory=dict)
    excluded_detail: dict[UUID, dict[str, object]] = field(default_factory=dict)

    def not_printable(self) -> list[InboxNotPrintable]:
        return [
            InboxNotPrintable(
                inbox_item_id=line.id,
                reason=self.excluded[line.id],
                detail=self.excluded_detail.get(line.id),
            )
            for line in self.lines
            if line.id in self.excluded
        ]

    def data_sources(self) -> list[InboxPrintDataSource]:
        return [
            InboxPrintDataSource(item_id=entry.line.id, data_source=entry.data_source)
            for entry in self.resolved
            if entry.line.id not in self.excluded  # set aside after resolving: not on the sheet
        ]


_CONTENT_TYPE_VALUES = frozenset(c.value for c in ContentType)


def _has_content_type(line: ClaimedLine) -> bool:
    """Whether the layout names a content type the hub knows (``expand`` builds the enum)."""
    layout = line.layout
    if layout is None:
        return False
    if layout.get("kind") == KEPT_STYLE_KIND:
        return True  # a Kept style draws the Kept label, or the generic one without facts
    value = layout.get("content_type")
    return isinstance(value, str) and value in _CONTENT_TYPE_VALUES


def _set_aside(
    lines: Sequence[ClaimedLine],
) -> tuple[list[ClaimedLine], dict[UUID, NotPrintableReason]]:
    """Image lines and lines without a content type: not printable here (B44, no image print)."""
    excluded: dict[UUID, NotPrintableReason] = {}
    labels: list[ClaimedLine] = []
    for line in lines:
        if line.kind != "label":
            excluded[line.id] = "image_print_not_available"
        elif not _has_content_type(line):
            excluded[line.id] = "content_type_not_supported"
        else:
            labels.append(line)
    return labels, excluded


def _check_size(lines: Sequence[ClaimedLine]) -> None:
    labels = sum(line.copies for line in lines if line.kind == "label")
    if labels > MAX_PRINT_LABELS:
        raise SelectionTooLargeError(labels)


def _unique_refs(refs: Sequence[InboxRemoveRef]) -> list[LineRef]:
    return list({ref.id: LineRef(ref.id, ref.version) for ref in refs}.values())


def _page_printer(printer: Any) -> None:
    if not is_page_printer(printer):
        raise MediaKindMismatchError().to_http()


def _sheet_request(body: InboxSheetRequest, expansion: Expansion) -> SheetPrintRequest:
    return SheetPrintRequest(
        items=expansion.items,
        placements=body.placements,
        tray=body.tray,
        expected_cells=body.expected_cells,
    )


async def _plan[T](
    resolved: _Resolved, call: Callable[[Expansion], Awaitable[T]]
) -> tuple[Expansion, T] | None:
    """Run ``call`` on the expanded printable lines; a line the sheet type cannot show is set
    aside and the rest planned again.

    The existing route names the offending item (``item_index``) before anything is drawn,
    reserved or queued, so a retry is cheap and bounded by the number of lines. ``None`` when no
    printable line is left.
    """
    for _ in range(len(resolved.printable) + 1):
        printable = [r for r in resolved.printable if r.line.id not in resolved.excluded]
        if not printable:
            return None
        expansion = expand(printable)
        try:
            return expansion, await call(expansion)
        except (ItemContentMismatchError, CellLabelTooLargeError) as exc:
            index = (exc.detail or {}).get("item_index")
            if not isinstance(index, int) or not 0 <= index < len(expansion.owners):
                raise
            owner = expansion.owners[index]
            resolved.excluded[expansion.lines[owner.line_index].line.id] = (
                "content_type_not_supported"
            )
    raise AssertionError("every pass sets one line aside")  # pragma: no cover


def _item_map(expansion: Expansion, placed: int) -> list[InboxSheetMapEntry]:
    out: list[InboxSheetMapEntry] = []
    for index, owner in enumerate(expansion.owners[:placed]):
        entry = expansion.lines[owner.line_index]
        item = expansion.items[index]
        out.append(
            InboxSheetMapEntry(
                index=index,
                inbox_item_id=entry.line.id,
                copy=owner.copy,  # the wire name (alias of ``copy_no``)
                source_app=entry.line.source_app,
                title=(
                    None
                    if item.data is None
                    else name_and_other(
                        entry.line.source_app, item.data.title, item.data.primary_id
                    )[0]
                ),
            )
        )
    return out


def _next(expansion: Expansion, placed: int) -> list[InboxSheetNext]:
    return [
        InboxSheetNext(
            inbox_item_id=n.inbox_item_id,
            copies_placed=n.copies_placed,
            copies_total=n.copies_total,
        )
        for n in next_sheet(expansion, placed)
    ]


# ------------------------------------------------------------------ preview


def _cache(request: Request) -> LinePreviewCache:
    """One preview cache per app: a lookup made for one preview serves the next for a minute."""
    cache = getattr(request.app.state, _PREVIEW_CACHE_ATTR, None)
    if cache is None:
        cache = LinePreviewCache()
        setattr(request.app.state, _PREVIEW_CACHE_ATTR, cache)
    return cache


async def _resolve_for_preview(
    lines: list[ClaimedLine], freshness: str, cache: LinePreviewCache
) -> _Resolved:
    """Each line's data per the freshness setting; a failing lookup under ``fresh`` sets the line
    aside as ``unavailable`` instead of failing the preview."""
    labels, excluded = _set_aside(lines)
    deadline = BatchDeadline()
    outcomes = await asyncio.gather(
        *(
            resolve_line(
                line,
                freshness=freshness,
                lookup=lookup_service,
                deadline=deadline,
                cache=cache,
                refuse_without_address=False,  # the sheet decides: its type may draw no code
            )
            for line in labels
        ),
        return_exceptions=True,
    )
    resolved: list[ResolvedLine] = []
    detail: dict[UUID, dict[str, object]] = {}
    for line, outcome in zip(labels, outcomes, strict=True):
        if isinstance(outcome, ResolvedLine):
            resolved.append(outcome)
        elif isinstance(outcome, AmbiguousLookupError | LookupTooBroadError):
            # The print refuses these with the same code (the person must pick the right item),
            # so the preview names the cause instead of a plain "unavailable".
            excluded[line.id] = (
                "app-lookup-ambiguous"
                if isinstance(outcome, AmbiguousLookupError)
                else "app-lookup-too-broad"
            )
            if fields := outcome.detail():
                detail[line.id] = fields
        elif isinstance(outcome, FALLBACK_ERRORS):
            excluded[line.id] = "unavailable"
        elif isinstance(outcome, BaseException):
            raise outcome
    return _Resolved(lines, list(resolved), resolved, excluded, detail)


def _as_shown(auth: AuthContext, settings: Any, entry: ResolvedLine) -> tuple[ResolvedLine, bool]:
    """The line as ``auth`` may see it drawn (ADR 0033) and whether its code is withheld.

    A caller that may print sees the printed code; anyone else gets the web form or a stand-in
    of the same size. The tape preview of Task 10a draws the same way.
    """
    assert entry.label is not None
    drawn, withheld = preview_qr_for(auth, entry.line.source_app, entry.label.qr_payload, settings)
    shown = preview_label_data(auth, entry.label.model_dump(mode="json"), settings)
    shown["qr_payload"] = drawn
    return replace(entry, label=LabelData.model_validate(shown)), withheld


def _too_many_previews() -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        detail={
            "error_code": "too-many-previews",
            "error_message": (
                f"A preview of this key is in progress. Retry after {_PREVIEW_RETRY_AFTER_S} "
                "seconds."
            ),
            "retry_after_seconds": _PREVIEW_RETRY_AFTER_S,
        },
        headers={"Retry-After": str(_PREVIEW_RETRY_AFTER_S)},
    )


_COMMON_ERRORS: dict[int | str, dict[str, Any]] = {
    403: {"description": "The key may not use this printer (`printer_not_allowed`)."},
    404: {
        "description": (
            "`printer_not_found`, `sheet_not_found`, `inbox_item_not_found`, or (print, under "
            "`inbox.freshness` `fresh`) `app-lookup-not-found`."
        )
    },
    409: {
        "description": (
            "Not a page printer (`media_kind_mismatch`), the printer is disabled, the sheet is "
            "discarded or archived, the sheet is reserved for ASN labels "
            "(`sheet_reserved_for_asn`), or the cells do not fit (`insufficient_cells`, "
            "`cells_taken`); on the print also `inbox_item_changed` (a stale version), "
            "`inbox_item_printing` (another print holds a line) and `plan_changed` (the plan "
            "differs from `expected_cells`)."
        )
    },
    413: {"description": "`body_too_large`: the body is larger than 256 KiB."},
    422: {
        "description": (
            "`selection_too_large` (more than 500 labels, copies counted), `nothing_printable` "
            "(every line is set aside), `tray_unknown`, `preview_too_large` (more than one "
            "placement) or an invalid body."
        )
    },
    429: {"description": "`too-many-previews`, `rate_limit_exceeded` (Retry-After)."},
    502: {"description": "`print_interrupted`: the page was queued, then the print stopped."},
    503: {"description": "`integration_unavailable` or `integration_not_configured` (print)."},
}


@router.post(
    "/sheet/preview/{printer_key}",
    response_model=InboxSheetPreview,
    summary="Preview inbox lines placed on a sheet",
    description=(
        "Plans the selected lines onto the one sheet of the run (the sheet route's plan and "
        "pictures) and writes nothing. Lines expand to one item per copy, in the order sent: "
        "`item_map` names the line and copy behind every placed cell. What the sheet does not "
        "take is `next_sheet` (a line may be split: `copies_placed` of `copies_total`); a second "
        "placement is never added. A line the sheet type cannot show, an image line, or (under "
        "`fresh`) a line whose lookup failed is in `not_printable` with its reason, and the rest "
        "is placed. `data_sources` says where each line's data came from. A caller without the "
        "`print` scope sees a stand-in code (`qr_withheld`), never a payload. Scope `read`."
    ),
    openapi_extra=body_openapi_extra(InboxSheetRequest),
    responses=_COMMON_ERRORS,
)
async def preview_inbox_sheet(
    printer_key: PrinterKey,
    request: Request,
    session: SessionDep,
    auth: ReadAuth,
    body: Annotated[InboxSheetRequest, Depends(capped_json(InboxSheetRequest, INBOX_BODY_LIMIT))],
) -> InboxSheetPreview:
    with mapped():
        printer = await usable_printer(session, auth, printer_key)
    _page_printer(printer)
    settings = getattr(request.app.state, "settings_store", None)
    freshness = str(settings.get("inbox.freshness")) if settings is not None else "snapshot"
    language = settings.get("general.language") if settings is not None else None

    refs = _unique_refs(body.items)
    found = await lines_by_id(session, [ref.id for ref in refs])
    if any(ref.id not in found for ref in refs):
        raise InboxItemNotFoundError
    lines = [claimed_view(found[ref.id]) for ref in refs]
    _check_size(lines)
    # No connection is held through the lookups and the drawing.
    await session.commit()

    # Only a line that goes on to be resolved costs a lookup; the ones set aside do not.
    wanted = lookups_needed(_set_aside(lines)[0], freshness)
    if wanted:
        charge_lookup_fan_out(auth, wanted)
    resolved = await _resolve_for_preview(lines, freshness, _cache(request))

    shown: dict[UUID, bool] = {}  # line id -> its code is withheld
    drawn: list[ResolvedLine] = []
    for entry in resolved.printable:
        entry, withheld = _as_shown(auth, settings, entry)
        shown[entry.line.id] = withheld
        drawn.append(entry)
    resolved.printable = drawn

    owner = auth.api_key_id or (auth.source, auth.user, auth.ip)

    async def call(expansion: Expansion) -> SheetPreview:
        return await print_service.preview(
            db_engine.async_session,
            printer=printer,
            request=_sheet_request(body, expansion),
            lookup=lookup_service,
            renderer=DEFAULT_CELL_RENDERER,
            language=None if language is None else str(language),
            item_hints=expansion.hints,
        )

    try:
        with (
            print_service.preview_slot(
                owner, render_slots.owner_of(auth.api_key_id, auth.session_id)
            ),
            mapped(),
        ):
            planned = await _plan(resolved, call)
    except print_service.TooManyPreviewsError:
        raise _too_many_previews() from None

    if planned is None:
        return InboxSheetPreview(
            pages=[],
            free_after=[],
            expected_cells=[],
            reprint_hints=[],
            reprint_totals=[],
            placed=0,
            remaining=0,
            item_map=[],
            next_sheet=[],
            not_printable=resolved.not_printable(),
            data_sources=resolved.data_sources(),
        )
    expansion, preview = planned
    withheld_items = {
        index
        for index, owner_ in enumerate(expansion.owners)
        if shown.get(expansion.lines[owner_.line_index].line.id)
    }
    for page in preview.pages:
        for cell in page.cells:
            if cell.state == "new" and cell.item_index in withheld_items:
                cell.qr_withheld = True
    return InboxSheetPreview(
        **{name: getattr(preview, name) for name in SheetPreview.model_fields},
        item_map=_item_map(expansion, preview.placed),
        next_sheet=_next(expansion, preview.placed),
        not_printable=resolved.not_printable(),
        data_sources=resolved.data_sources(),
    )


# ------------------------------------------------------------------ print


@dataclass
class _Run:
    """What the print loop knows when something fails: the plan and the pages already queued."""

    expansion: Expansion | None = None
    queued_job_ids: list[str] = field(default_factory=list)


async def _settle(
    session: AsyncSession,
    claim_id: UUID,
    printed: list[PrintedLine],
    job_ids: list[str],
    bus: Any,
) -> tuple[list[UUID], list[UUID]]:
    """Remove the printed lines after the queue accepted: ``(kept_changed, unsettled)``.

    The page is queued, so a failure here must not become an error answer that invites a retry
    and a second print. A failed settlement rolled back, so claim and versions are intact and one
    retry is safe. If that fails too, the lines stay and are reported as ``unsettled``; their
    claim stays held (it expires after five minutes), so an immediate reprint answers 409.
    """
    for attempt in (1, 2):
        try:
            result = await finish_print(session, claim_id, printed, job_ids=job_ids, bus=bus)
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
    return [], [p.item_id for p in printed]


def _printed(expansion: Expansion, placed: int) -> list[PrintedLine]:
    """The lines with copies among the first ``placed`` items, with how many (B40)."""
    counts = placed_counts(expansion, placed)
    return [
        PrintedLine(entry.line.id, counts[entry.line.id], entry.line.version)
        for entry in expansion.lines
        if entry.line.id in counts
    ]


async def _queued_items(job_ids: list[str]) -> int:
    """How many items the named page jobs hold: the cells of their payloads.

    A print that stopped after some pages were queued counts only those pages as printed; the
    pages are queued in plan order, so the count is a prefix of the expanded items.
    """
    try:
        ids = [UUID(j) for j in job_ids]
    except ValueError:
        return 0
    async with db_engine.async_session() as s:
        rows = (await s.execute(select(Job).where(Job.id.in_(ids)))).scalars().all()  # type: ignore[attr-defined]
    return sum(len((row.payload.get("detail") or {}).get("cells") or []) for row in rows)


async def _unwind(session: AsyncSession, claim_id: UUID, run: _Run, bus: Any) -> None:
    """After a failed print: settle what was queued, release the claim of everything else."""
    if run.queued_job_ids and run.expansion is not None:
        try:
            placed = await _queued_items(run.queued_job_ids)
        except Exception as exc:
            log_failure(_log, "claim %s: the queued pages could not be counted", claim_id, exc=exc)
            placed = 0
        if placed:
            await _settle(
                session, claim_id, _printed(run.expansion, placed), run.queued_job_ids, bus
            )
            return
    await release_quietly(session, claim_id, bus)


@router.post(
    "/sheet/print/{printer_key}",
    status_code=202,
    response_model=InboxSheetPrintResponse,
    summary="Print inbox lines onto a sheet",
    description=(
        "Prints the selected lines onto the one sheet of the run, as the sheet print does for the "
        "same items (send the preview's `expected_cells` to be refused with `plan_changed` if "
        "the plan moved). Each line is resolved per the `inbox.freshness` setting; under `fresh` "
        "a failing lookup refuses the print and nothing is printed. Only lines the queue accepted "
        "leave the inbox: a fully placed line is removed, a partly placed line keeps the "
        "unplaced copies as its `copies` with a new `version`, and `next_sheet` and "
        "`not_printable` lines stay. A line another print holds answers 409 "
        "`inbox_item_printing`, a stale version 409 `inbox_item_changed`. Scope `print`."
    ),
    openapi_extra=body_openapi_extra(InboxSheetRequest),
    responses=with_hub_stopping(_COMMON_ERRORS),
)
async def print_inbox_sheet(
    printer_key: PrinterKey,
    request: Request,
    session: SessionDep,
    auth: PrintAuth,
    body: Annotated[InboxSheetRequest, Depends(capped_json(InboxSheetRequest, INBOX_BODY_LIMIT))],
) -> InboxSheetPrintResponse:
    with mapped():
        printer = await usable_printer(session, auth, printer_key)
    _page_printer(printer)
    queue = getattr(request.app.state, "print_queue", None)
    ensure_sheet_not_held(queue, printer.id)  # #231
    bus = getattr(request.app.state, "event_bus", None)
    settings = request.app.state.settings_store
    freshness = str(settings.get("inbox.freshness"))
    language = settings.get("general.language")

    claim_id, lines = await claim_lines(session, _unique_refs(body.items), bus=bus)
    run = _Run()
    try:
        _check_size(lines)
        labels, excluded = _set_aside(lines)
        wanted = lookups_needed(labels, freshness)  # the set-aside lines cost no lookup
        if wanted:
            charge_lookup_fan_out(auth, wanted)
        # Under ``fresh`` a failing lookup refuses the print (the first failure, in line order).
        resolved_lines = await resolve_all(labels, freshness, refuse_without_address=False)
        resolved = _Resolved(lines, list(resolved_lines), list(resolved_lines), excluded)

        async def call(expansion: Expansion) -> SheetPrintResponse:
            run.expansion = expansion
            try:
                return await print_service.print_sheets(
                    db_engine.async_session,
                    printer=printer,
                    request=_sheet_request(body, expansion),
                    lookup=lookup_service,
                    queue=queue,  # type: ignore[arg-type]
                    actor=actor(auth),
                    api_key_id=auth.api_key_id,
                    source_ip=auth.ip,
                    language=None if language is None else str(language),
                    bus=bus,
                    item_hints=expansion.hints,
                )
            except SheetApiError as exc:
                # The pages already queued are named in the error (``job_ids``): they printed.
                ids = (exc.detail or {}).get("job_ids")
                if isinstance(ids, list):
                    run.queued_job_ids = [str(i) for i in ids]
                raise

        planned = await _plan(resolved, call)
        if planned is None:
            raise NothingPrintableError
        expansion, result = planned
    except BaseException as exc:
        await asyncio.shield(_unwind(session, claim_id, run, bus))
        if isinstance(exc, SheetApiError):
            raise exc.to_http() from None
        raise

    job_ids = [str(page.job_id) for page in result.pages]
    kept, unsettled = await _settle(
        session, claim_id, _printed(expansion, result.placed), job_ids, bus
    )
    return InboxSheetPrintResponse(
        batch_id=result.batch_id,
        pages=result.pages,
        placed=result.placed,
        remaining=result.remaining,
        data_sources=resolved.data_sources(),
        next_sheet=_next(expansion, result.placed),
        not_printable=resolved.not_printable(),
        kept_changed=kept,
        unsettled=unsettled,
    )
