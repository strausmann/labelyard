# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN job's view of the sheet archive (1.9.0 P4, #151, spec 10.1, ADR 0084).

``GET /api/v1/asn/sheets?type=<key>`` lists the sheets of a type that the ASN job printed (tagged
``asn``) and that still have a free cell: what "use up a started sheet" offers. It needs the
``print`` scope. The sheet list shows every sheet, ASN sheets included, and carries the flag;
this route is the narrow one the job's picker reads.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.identity_hold import ensure_sheet_not_held
from app.api.print_errors import with_hub_stopping
from app.api.routes.sheet_common import actor, mapped, usable_printer
from app.api.routes.sheet_print import LookupDep
from app.asn import job, service
from app.asn.connections import PaperlessConnections
from app.asn.errors import RETRY_AFTER_S, documented
from app.asn.numbers import MAX_RANGE_END
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_print
from app.db import engine as db_engine
from app.db.session import get_session
from app.models.printer import Printer
from app.schemas.asn import (
    NUMBERS_LISTED_MAX,
    AsnJobIn,
    AsnJobOut,
    AsnLookupFailed,
    AsnNumbers,
    AsnPreview,
    AsnPreviewIn,
    AsnReading,
    AsnSheetRow,
    NumberChange,
    NumberMode,
    PrefixCheck,
    PrefixConfirmIn,
    ReleaseIn,
    SeriesSummary,
)
from app.sheets import sheet_service as ss

router = APIRouter(prefix="/api/v1/asn", tags=["asn"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
PrintDep = Annotated[AuthContext, Depends(require_print)]


@router.get(
    "/sheets",
    response_model=list[AsnSheetRow],
    summary="List the ASN sheets of a type that still have room",
    description=(
        "The active sheets of the sheet type that the ASN job printed and that have at least "
        "one free cell, the fullest first (the job uses a started sheet up). Each row names the "
        "free and the total cells and when a label of the sheet last printed. A sheet the job "
        "did not print is never listed: it is an ordinary sheet and takes the other labels."
    ),
    responses={404: {"description": "The sheet type does not exist (`sheet_type_not_found`)."}},
)
async def list_asn_sheets(
    session: SessionDep,
    _auth: PrintDep,
    type_key: Annotated[
        str, Query(alias="type", max_length=64, description="The sheet type's key.")
    ],
) -> list[AsnSheetRow]:
    with mapped():
        rows = await ss.list_asn_sheets(session, type_key)
    return [
        AsnSheetRow(
            id=r.id,
            code=r.code,
            free_cells=r.free_cells,
            total_cells=r.total_cells,
            last_printed_at=r.last_printed_at,
        )
        for r in rows
    ]


# -- the numbers (Task 27, spec 10.2, 10.3, 10.5, ADR 0082) ----------------------------------------

ConnectionPath = Annotated[
    str, Path(max_length=64, description="The connection's identifier; `default` is the settings.")
]
NumberPath = Annotated[
    int, Path(ge=1, le=MAX_RANGE_END, description="The ASN: an integer from 1 to 4294967295.")
]

_READING_NOTE = (
    "While the shared read of a big archive still runs (a read of 100,000 numbers takes over a "
    'minute) the request waits at most 20 seconds and answers HTTP 202 `{"state": '
    '"reading"}`; ask again, the repeat joins the running read or takes its result for 30 '
    "seconds."
)
_CLOSES_SEEN = (
    "Reading the assigned numbers also closes the printed numbers that Paperless now holds as "
    "`seen`: an idempotent bookkeeping write that only ever moves `printed` to `seen`. A `seen` "
    "number counts as assigned and stays held, also when its document is deleted later."
)


_RETRY_AFTER_HEADER: dict[str, Any] = {
    "Retry-After": {
        "description": f"Seconds to wait before asking again ({RETRY_AFTER_S}).",
        "schema": {"type": "string"},
    }
}
_RETRY_AFTER = {"Retry-After": str(RETRY_AFTER_S)}


def _with_retry_after(
    responses: dict[int | str, dict[str, Any]],
) -> dict[int | str, dict[str, Any]]:
    """Document the ``Retry-After`` that every 409 ``asn_busy`` of a numbers read carries."""
    responses[409] = {**responses[409], "headers": _RETRY_AFTER_HEADER}
    return responses


def _numbers_failures() -> dict[int | str, dict[str, Any]]:
    """The refusals of the numbers route; the 502 names its body, which may carry the last known
    numbers of the series (mockup p4-07b, ``down``)."""
    responses = _with_retry_after(
        documented(
            "paperless_connection_not_found",
            "asn_series_not_found",
            "asn_too_many_documents",
            "integration_not_configured",
            "integration_lookup_failed",
            "asn_busy",
            notes={
                "integration_lookup_failed": (
                    "The `error_detail` carries `last_known` (the `fill_gaps` numbers of the last "
                    "complete read and its time `read_at`), or `null` for it when the hub has "
                    "none; the page marks them as not live. The text stays fixed."
                )
            },
        )
    )
    responses[502] = {**responses[502], "model": AsnLookupFailed}
    return responses


def _holder(request: Request) -> PaperlessConnections:
    holder: PaperlessConnections = request.app.state.paperless_connections
    return holder


def _summary_turn(request: Request) -> asyncio.Lock:
    """The one lock of the app that makes the series summaries read one after the other."""
    state = request.app.state
    turn: asyncio.Lock | None = getattr(state, "asn_summary_turn", None)
    if turn is None:
        turn = state.asn_summary_turn = asyncio.Lock()
    return turn


@router.get(
    "/numbers",
    response_model=AsnNumbers,
    summary="The numbers of a series: counts, the free list of a mode and the stale list",
    description=(
        "Counts the sets of the series' range (`assigned`, `printed`, `lost`, `free`; each number "
        "is in exactly one), lists the first `count` free numbers of the mode as typed runs and "
        "an open tail (never a sentence: the client writes the text from the runs, `head` and "
        "`padding`) and lists the printed numbers not seen in Paperless for the connection's "
        "stale days, with sheet and cell. `fill_gaps` reads the series' range in Paperless; "
        "`continue` reads only its highest number, so it works over the cap of 100,000 "
        "documents, but then `assigned`, `free`, `gaps`, `stale` and `stale_total` are `null` "
        "and nothing is compared (`reconciled` is false): read the stale list with "
        "`fill_gaps`. `highest` is the highest number held or assigned in the range (in "
        "`continue` also the number below Paperless's own next number when that lies in the "
        "range, as the preview and the job count it), "
        "`lost_numbers` lists the lowest lost numbers (the total is `counts.lost`), and "
        "`counts.printed_sheets` says on how many sheets the printed numbers are. "
        + _CLOSES_SEEN
        + " "
        + _READING_NOTE
    ),
    responses={
        202: {
            "model": AsnReading,
            "description": "The shared read of the range still runs: ask again.",
            "headers": _RETRY_AFTER_HEADER,
        },
        **_numbers_failures(),
    },
)
async def get_numbers(
    request: Request,
    session: SessionDep,
    _auth: PrintDep,
    connection: Annotated[str, Query(max_length=64, description="The connection's identifier.")],
    series: Annotated[UUID, Query(description="The series.")],
    mode: Annotated[
        NumberMode, Query(description="How a job would pick its numbers.")
    ] = "fill_gaps",
    count: Annotated[
        int, Query(ge=1, le=NUMBERS_LISTED_MAX, description="How many free numbers to list.")
    ] = 20,
) -> AsnNumbers | JSONResponse:
    result = await service.numbers_of_series(
        session, _holder(request), connection, series, mode=mode, count=count
    )
    if isinstance(result, AsnReading):
        return JSONResponse(
            status_code=202, content=result.model_dump(mode="json"), headers=_RETRY_AFTER
        )
    return result


@router.get(
    "/connections/{connection}/series/summary",
    response_model=list[SeriesSummary],
    summary="What the series picker needs: the next free number and whether a series is used up",
    description=(
        "One typed row per series of the connection, by range start: the lowest free number, "
        "`exhausted` (no free number in the range at all) and `continue_exhausted` (nothing left "
        "above the highest number: a series can be exhausted for `continue` while `fill_gaps` "
        "still finds a gap), how many numbers are free, how many of those are gaps below the "
        "highest taken number (`gaps`) and that highest number (`highest`). Each range is read "
        "in Paperless, one after the other, and so are the summaries of two connections. "
        "`next_free`, `gaps` and `highest` count the documents the token can see. "
        + _CLOSES_SEEN
        + " The summary waits at most 20 seconds in all: HTTP 202 then answers the rows read so "
        "far and `state: reading` for the others (their `exhausted`, `continue_exhausted`, "
        "`gaps` and `highest` are `null`); ask again, the ranges already read are cached."
    ),
    responses={
        202: {
            "model": list[SeriesSummary],
            "description": "Some series are still `reading`: ask again.",
            "headers": _RETRY_AFTER_HEADER,
        },
        **_with_retry_after(
            documented(
                "paperless_connection_not_found",
                "asn_too_many_documents",
                "integration_not_configured",
                "integration_lookup_failed",
                "asn_busy",
            )
        ),
    },
)
async def get_series_summary(
    connection: ConnectionPath, request: Request, session: SessionDep, _auth: PrintDep
) -> list[SeriesSummary] | JSONResponse:
    rows = await service.summary_of_connection(
        session, _holder(request), connection, _summary_turn(request)
    )
    if any(row.state == "reading" for row in rows):
        return JSONResponse(
            status_code=202,
            content=[r.model_dump(mode="json") for r in rows],
            headers=_RETRY_AFTER,
        )
    return rows


@router.post(
    "/connections/{connection}/numbers/{number}/lost",
    response_model=NumberChange,
    summary="Mark a printed number lost: it is never used again",
    description=(
        "For a number whose label is printed and was not seen in Paperless. A lost number is "
        "held for good: no later job takes it and `release` does not free it. Paperless is asked "
        "about exactly this number first; when it holds it, the number is closed as `seen` and "
        "the call is `asn_number_state_conflict`. A `pending` number belongs to a running job, a "
        "`seen` one is assigned, a `released` one is free: all are `asn_number_state_conflict` "
        "with the state in `error_detail`. The same call again answers `changed: false`. "
        "Audited."
    ),
    responses=_with_retry_after(
        documented(
            "paperless_connection_not_found",
            "asn_number_not_found",
            "asn_number_state_conflict",
            "asn_busy",
            "integration_not_configured",
            "integration_lookup_failed",
        )
    ),
)
async def mark_number_lost(
    connection: ConnectionPath,
    number: NumberPath,
    request: Request,
    session: SessionDep,
    auth: PrintDep,
) -> NumberChange:
    return await service.change_number(
        session,
        _holder(request),
        connection,
        number,
        "lost",
        confirmed=True,
        actor=actor(auth),
    )


@router.post(
    "/connections/{connection}/numbers/{number}/release",
    response_model=NumberChange,
    summary="Release a printed number after confirming that the old label is destroyed",
    description=(
        "Makes the number free again. The old label may still exist, and a number printed twice "
        "makes one of its documents unfindable, so the body must carry "
        "`confirm_label_destroyed: true`; without it the call is refused "
        "(`asn_release_needs_confirmation`) and nothing is read or changed: the confirmation is "
        "checked before the connection or the number is looked up, so an unknown connection "
        "with no confirmation answers 422 and not 404. Paperless is asked "
        "about exactly this number first; when it holds it, the number is closed as `seen` and "
        "never freed. A `lost` number stays lost, a `pending` one belongs to a running job, a "
        "`seen` one is assigned: all are `asn_number_state_conflict` with the state in "
        "`error_detail`. The same call again answers `changed: false`, unless a new job took "
        "the number meanwhile. Audited."
    ),
    responses=_with_retry_after(
        documented(
            "paperless_connection_not_found",
            "asn_number_not_found",
            "asn_release_needs_confirmation",
            "asn_number_state_conflict",
            "asn_busy",
            "integration_not_configured",
            "integration_lookup_failed",
        )
    ),
)
async def release_number(
    connection: ConnectionPath,
    number: NumberPath,
    request: Request,
    session: SessionDep,
    auth: PrintDep,
    body: ReleaseIn | None = None,
) -> NumberChange:
    return await service.change_number(
        session,
        _holder(request),
        connection,
        number,
        "release",
        confirmed=body is not None and body.confirm_label_destroyed,
        actor=actor(auth),
    )


# -- the preview and the job (Task 28, spec 10.1, 10.2, 10.5; ADR 0082, 0084) ---------------------

_SHEET_ERRORS: dict[int, str] = {
    403: "The key may not use this printer (`printer_not_allowed`).",
    404: "Unknown printer (`printer_not_found`) or sheet type (`sheet_type_not_found`).",
    409: (
        "Not a page printer (`media_kind_mismatch`) or the printer is switched off "
        "(`printer_disabled`)."
    ),
    422: (
        "A sheet type without QR codes or with round cells cannot carry ASN labels "
        "(`content_type_data_mismatch`, `qr_payload`)."
    ),
}


def _job_failures(
    *codes: str, notes: dict[str, str] | None = None
) -> dict[int | str, dict[str, Any]]:
    """The refusals of the preview and the job: the ASN codes with their fixed texts, the sheet
    errors of the page machinery, and ``Retry-After`` on the 409s that say "ask again"."""
    responses = documented(*codes, notes=notes)
    for status, text in _SHEET_ERRORS.items():
        merged = " ".join(filter(None, [responses.get(status, {}).get("description"), text]))
        responses[status] = {"description": merged}
    responses[409] = {**responses[409], "headers": _RETRY_AFTER_HEADER}
    return responses


#: What ``error_detail`` carries for the refusals that name more than a field. ``fill`` is what the
#: job asked for (``count``, ``complete`` or ``use_up``), ``mode`` the way of numbering.
_DETAIL_NOTES = {
    "asn_count_above_room": (
        "`error_detail` carries `field` (`count`) and `room`, the most labels the sheet takes "
        "(0 for a sheet type that has no cell for a label)."
    ),
    "asn_series_exhausted": (
        "`error_detail` carries `exhausted`, `available`, `requested`, `mode` and `fill`."
    ),
    "asn_series_short": (
        "`error_detail` carries `exhausted`, `available`, `requested`, `mode` and `fill`."
    ),
}

_PREVIEW_CODES = (
    "paperless_connection_not_found",
    "asn_series_not_found",
    "asn_sheet_not_usable",
    "asn_sheet_full",
    "asn_count_above_room",
    "asn_invalid_value",
    "asn_series_exhausted",
    "asn_series_short",
    "asn_label_qr_too_small",
    "asn_label_text_too_long",
    "asn_too_many_documents",
    "integration_not_configured",
    "integration_lookup_failed",
    "asn_busy",
)
_JOB_CODES = (
    *_PREVIEW_CODES,
    "asn_previewed_invalid",
    "asn_preview_stale",
    "asn_prefix_changed",
    "asn_prefix_mismatch",
    "asn_prefix_unconfirmed",
    "asn_reading",
)


async def _printer_of(
    request: Request, session: AsyncSession, auth: AuthContext, key: str
) -> tuple[Printer, object]:
    """The printer the request names (it exists, the key may use it, it is switched on) and the
    hub's language."""
    printer = await usable_printer(session, auth, key)
    return printer, request.app.state.settings_store.get("general.language")


@router.post(
    "/preview",
    response_model=AsnPreview,
    summary="The numbers an ASN job would take",
    description=(
        "Names the numbers (as typed runs and an open tail, `head` and `padding`; never a "
        "sentence), their count and where the list ends, for a new sheet (`count` labels, or "
        "`complete`) or for the free cells of a started ASN sheet (`use_up`). `fill_gaps` reads "
        "the series' range in Paperless, `continue` only its highest number. The preview is "
        "advisory: the job checks the list again. Nothing is reserved. A type without QR codes "
        "and round cells are refused the way the job refuses them. "
        + _CLOSES_SEEN
        + " "
        + _READING_NOTE
    ),
    responses={
        202: {
            "model": AsnReading,
            "description": "The shared read of the range still runs: ask again.",
            "headers": _RETRY_AFTER_HEADER,
        },
        **_job_failures(*_PREVIEW_CODES, notes=_DETAIL_NOTES),
    },
)
async def preview_job(
    body: AsnPreviewIn, request: Request, session: SessionDep, auth: PrintDep
) -> AsnPreview | JSONResponse:
    printer, _language = await _printer_of(request, session, auth, body.printer_id)
    with mapped():
        result = await job.preview(
            session, db_engine.async_session, _holder(request), printer=printer, body=body
        )
    if isinstance(result, AsnReading):
        return JSONResponse(
            status_code=202, content=result.model_dump(mode="json"), headers=_RETRY_AFTER
        )
    return result


@router.post(
    "/jobs",
    status_code=202,
    response_model=AsnJobOut,
    summary="Print the ASN labels of a preview onto a sheet",
    description=(
        "Prints exactly the numbers the person saw (`previewed`), in the order of the cells, onto "
        "a new ASN sheet or the free cells of a started one, as one page job. The job checks the "
        "list instead of computing it again: first without any request (every number an integer "
        "from 1 to 4294967295 inside the series' range, no duplicate, at most 1000: "
        "`asn_previewed_invalid`), then in Paperless, outside every lock (the "
        "numbers it holds now; for `continue` the highest number), then under the write lock "
        "against the hub's own records, in the transaction that reserves the cells. The numbers "
        "are held as `pending` with the cells, together or not at all. A list that is not free any "
        "more, or has fewer or more numbers than the cells to fill, is `asn_preview_stale` and "
        "carries a fresh preview in `error_detail.preview` "
        '(`{"state": "reading"}` while a big range is still read); nothing is reserved and no '
        "number is ever replaced silently. A prefix Paperless cannot report needs the person's "
        "confirmation first (`asn_prefix_unconfirmed`)."
    ),
    responses=with_hub_stopping(
        _job_failures(
            *_JOB_CODES,
            notes={
                **_DETAIL_NOTES,
                "asn_preview_stale": (
                    '`error_detail.preview` is a fresh `AsnPreview`, or `{"state": "reading"}`, '
                    "or `null`."
                ),
            },
        )
    ),
)
async def start_job(
    body: AsnJobIn,
    request: Request,
    session: SessionDep,
    auth: PrintDep,
    lookup: LookupDep,
) -> AsnJobOut:
    printer, language = await _printer_of(request, session, auth, body.printer_id)
    ensure_sheet_not_held(getattr(request.app.state, "print_queue", None), printer.id)  # #231
    with mapped():
        return await job.run(
            session,
            db_engine.async_session,
            _holder(request),
            printer=printer,
            body=body,
            lookup=lookup,
            queue=request.app.state.print_queue,
            actor=actor(auth),
            api_key_id=auth.api_key_id,
            source_ip=auth.ip,
            language=None if language is None else str(language),
            bus=getattr(request.app.state, "event_bus", None),
        )


# -- the prefix check (Task 29, spec 10.1, 10.5) ---------------------------------------------


@router.get(
    "/connections/{connection}/prefix-check",
    response_model=PrefixCheck,
    summary="Compare the prefix of a connection with the one Paperless expects",
    description=(
        "The badge of the ASN job. `configured` is the prefix of the connection's labels; "
        "`expected` is what Paperless reports (`GET /api/config/`): the prefix set in its admin, "
        "or `ASN` when none is set and the environment variable is not named there. `state` is "
        "`match`, `mismatch` or `cannot_be_checked`: the variable is named, the token may not "
        "view the configuration, the Paperless is older, or the answer is no text (`expected` "
        "is then `null`). A `mismatch` has a `mismatch_kind`: `different` (both values are in "
        "the answer) or `not_writable` (Paperless uses a prefix Labelyard can never print, "
        "which is not 1 to 32 visible ASCII characters; `expected` is `null`, the text is not "
        "echoed). Neither is ever confirmed. For `cannot_be_checked` the first ASN job asks for "
        "a confirmation (`confirmed`, see the confirmation route). Paperless is asked live on "
        "every call; nothing is cached. The wait for a free lookup slot (at most 10 seconds, "
        "else `asn_busy`: Paperless was not asked) is apart from the read (at most 20 seconds, "
        'else `integration_lookup_failed`). A page that shows "checked 2 minutes ago" keeps '
        "`checked_at` of the answer and does not poll to refresh the age: each call is one "
        "request to Paperless. `expected` is text of another system: at most 32 printable ASCII "
        "characters, never logged.\n\n"
        "A check writes only this bookkeeping, idempotently: it deletes the stored confirmation "
        "when it sees `match` or `mismatch` (the confirmation was given for a prefix that could "
        "not be read), and when it sees `cannot_be_checked` it deletes a confirmation of another "
        "prefix or another address, so that moving away and back does not revive it. The one "
        "case left open: when the address of the `default` connection is edited in the settings "
        "and edited back and no check ran in between, the stored confirmation is again the one "
        "of exactly this prefix at exactly this address and counts."
    ),
    responses=documented(
        "paperless_connection_not_found",
        "asn_prefix_changed",
        "asn_busy",
        "integration_not_configured",
        "integration_lookup_failed",
    ),
)
async def get_prefix_check(
    connection: ConnectionPath, request: Request, session: SessionDep, _auth: PrintDep
) -> PrefixCheck:
    return await service.prefix_check(session, _holder(request), connection)


@router.post(
    "/connections/{connection}/prefix-confirmation",
    response_model=PrefixCheck,
    summary="Confirm that the prefix of a connection is the one Paperless uses",
    description=(
        "For a prefix that cannot be checked: the person confirms that the prefix they saw "
        "matches `PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX`. The body carries that prefix (at most "
        "32 characters, else 422); one that is not the connection's current prefix, or an "
        "address, prefix or client that changed while Paperless was asked or while the write "
        "waited for its lock, is refused (`asn_prefix_changed`) instead of confirming another "
        "value. A `mismatch`, also a prefix Labelyard cannot print (`not_writable`), is never "
        "confirmed (`asn_prefix_mismatch`, nothing is stored). When Paperless can be read and "
        "agrees (`match`) a POST stores nothing and the answer says `confirmed: false`: nobody "
        "was asked a question, and a stored row would count again the day the prefix cannot be "
        "read. The confirmation counts only while the prefix and the address of the connection "
        "are the ones it was given for; a later check that reads the prefix deletes it. The "
        "answer is the check, as the route above answers it, within the same bounds "
        "(`asn_busy`, `integration_lookup_failed`). Audited."
    ),
    responses=documented(
        "paperless_connection_not_found",
        "asn_prefix_changed",
        "asn_prefix_mismatch",
        "asn_busy",
        "integration_not_configured",
        "integration_lookup_failed",
    ),
)
async def confirm_prefix(
    connection: ConnectionPath,
    body: PrefixConfirmIn,
    request: Request,
    session: SessionDep,
    auth: PrintDep,
) -> PrefixCheck:
    return await service.confirm_prefix(
        session, _holder(request), connection, body.prefix, actor=actor(auth)
    )
