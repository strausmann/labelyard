# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""POST /api/v1/print/{printer_key}/batch — best-effort batch print."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Path, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.batch_target import (
    DISPATCH_REFUSALS,
    NO_LOOKUP_RAN,
    dispatch_refusal,
    record_batch,
    resolve_tape_target,
)
from app.api.print_errors import print_error_responses
from app.auth.dependencies import (
    AuthContext,
    charge_lookup_fan_out,
    refund_lookup_fan_out,
)
from app.auth.scope_deps import require_print
from app.db.session import get_session

# The repositories moved into ``batch_target``; the module objects stay importable here because
# tests patch them as ``routes.batch.printers_repo`` / ``batches_repo`` (the patch lands on the
# repository module, so it reaches ``batch_target`` too).
from app.repositories import print_batches as batches_repo  # noqa: F401
from app.repositories import printers as printers_repo  # noqa: F401
from app.schemas.print_batch import BatchRequest, BatchResponse
from app.services.batch_dispatch import dispatch_batch
from app.services.cut_resolution import backend_half_cut_supported, resolve_half_cut

# SessionDep locally — Hub has no central app/api/deps.py module.
SessionDep = Annotated[AsyncSession, Depends(get_session)]

# prefix=/api → POST /api/v1/print/{...}/batch. print.py has no prefix
# (POST /api/v1/print), so this is a clean separation.
router = APIRouter(prefix="/api/v1")


@router.post(
    "/print/{printer_key}/batch",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=BatchResponse,
    tags=["print"],
    responses=print_error_responses(
        "wrapped",
        extra={
            400: "`printer_slug_mismatch`: `printer_slug` names another printer.",
            404: "`printer_not_found`.",
            409: "`media_kind_mismatch`: a page printer (IPP).",
            422: "`conflicting_orientation`, or an invalid body.",
            429: "`too-many-queued-runs` or `rate_limit_exceeded`, with Retry-After.",
            503: "`router_not_initialized`, `printer_unreachable` or `service_not_initialized`.",
        },
    ),
    summary="Submit a batch of print jobs",
    description=(
        "Validates all items and enqueues the batch as one tape run — no per-item errors are "
        "returned. The labels (copies included) print in sub-jobs of at most 50; each further "
        "sub-job waits for `POST /api/v1/batches/{batch_id}/continue`. Inside a sub-job the "
        "labels go out in groups of 10 with a status check after each; when a group fails, the "
        "run stops (see `GET /api/v1/batches/{batch_id}`). A tape end stops it when the printer "
        "reports it: a PT sets the SNMP `noPaper` bit; whether a QL-820NWB reports the end of a "
        "DK roll is not verified, so on a QL the check reliably catches only an unreachable "
        "printer and an open cover. Any validation failure "
        "or hardware precondition (printer_offline, cover_open, unsupported_tape, "
        "no_tape_loaded, content_type_data_mismatch) rejects the whole batch "
        "with the appropriate 4xx status code. A page printer (IPP) answers "
        "409 media_kind_mismatch. A printer holds at most "
        "`LABELYARD_MAX_QUEUED_RUNS_PER_PRINTER` (default 5) runs and a key at most "
        "`LABELYARD_MAX_QUEUED_RUNS_PER_KEY` (default 20); a run counts until it is over. "
        "A run that waits for `/continue` or a reprint counts against its key only. Over a "
        "cap the batch answers 429 too-many-queued-runs. Items that carry a `lookup` also "
        "count against the key's rate limit: the request's own token pays for the first lookup, "
        "each further one takes another token (never more than a full bucket), and a batch the "
        "remaining budget cannot cover answers 429 `rate_limit_exceeded` before any lookup; a "
        "batch refused before the first lookup gives the tokens back."
    ),
)
async def create_batch(
    printer_key: Annotated[str, Path(description="Printer slug or UUID")],
    body: BatchRequest,
    http: Request,
    session: SessionDep,
    auth: Annotated[AuthContext, Depends(require_print)],
) -> BatchResponse:
    target = await resolve_tape_target(
        session, http, auth, printer_key, printer_slug=body.printer_slug
    )
    printer, backend, service = target.printer, target.backend, target.service

    # 6. Dispatch. The one resolver decides the cut between the labels (D39): the override,
    # else the printer's "Half cut by default", never on a backend without a half cutter.
    use_half_cut = resolve_half_cut(
        body.half_cut_override,
        printer_default=bool(printer.cut_defaults_half_cut),
        backend_supports=backend_half_cut_supported(backend),
        labels=sum(max(1, int(item.options.copies)) for item in body.items),
    )

    # Every item with a lookup is one integration call; the request's token pays for the first.
    # 429 here, before the printer is asked and before any lookup.
    charged = charge_lookup_fan_out(auth, sum(1 for item in body.items if item.lookup is not None))

    # #277: the queue's tape run carries the batch id, so continue/reprint find it.
    run_id = uuid4()
    label_ids: list[UUID] = []
    try:
        try:
            job_ids = await dispatch_batch(
                service=service,
                items=body.items,
                half_cut=use_half_cut,
                run_id=run_id,
                label_ids=label_ids,
                queue=getattr(http.app.state, "print_queue", None),
                printer_id=printer.id,
                api_key_id=auth.api_key_id,
                source_ip=auth.ip,
            )
        except NO_LOOKUP_RAN:
            # Refused before the first lookup (queue claim, preflight): the client retries.
            refund_lookup_fan_out(auth, charged)
            raise
    except DISPATCH_REFUSALS as exc:
        raise dispatch_refusal(exc, http) from exc

    # 7. Persist tracking row and answer
    return await record_batch(
        session,
        auth,
        printer_id=printer.id,
        run_id=run_id,
        job_ids=job_ids,
        label_ids=label_ids,
    )
