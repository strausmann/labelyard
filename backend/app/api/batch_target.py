# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the two tape batch routes share: the target, the refusals and the tracking row.

``POST /api/v1/print/{printer_key}/batch`` and ``POST /api/v1/inbox/print/{printer_key}`` both
resolve a tape printer, check the caller's access, find the backend and its service, submit one
batch through ``dispatch_batch`` and answer the same refusals. The code lives here once (moved
out of ``routes/batch.py`` unchanged, P3 Task 10); the routes keep their own bodies, the cut
decision and what they do around the dispatch.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.print_errors import print_error_http
from app.api.tape_guard import require_tape_printer_http
from app.auth.dependencies import AuthContext, check_printer_access
from app.models.print_batch import PrintBatch
from app.models.printer import Printer
from app.printer_backends.exceptions import (
    ConflictingOrientationError,
    NoTapeLoadedError,
    PrinterCoverOpenError,
    PrinterOfflineError,
    PrinterTargetRefusedError,
    SnmpQueryError,
    TapeMismatchError,
)
from app.repositories import print_batches as batches_repo
from app.repositories import printers as printers_repo
from app.schemas.print_batch import BatchResponse
from app.services.print_error_codes import KNOWN_PRINT_ERROR_TYPES
from app.services.print_queue import (
    MAX_LABELS_PER_TAPE_JOB,
    QUEUED_RUN_RETRY_AFTER_S,
    TooManyQueuedRunsError,
)
from app.services.print_service import PrintService

# What dispatch_batch raises before it looks anything up: the queue claim and the preflight.
NO_LOOKUP_RAN = (
    TooManyQueuedRunsError,
    PrinterCoverOpenError,
    TapeMismatchError,
    PrinterOfflineError,
    PrinterTargetRefusedError,
    SnmpQueryError,
    NoTapeLoadedError,
    ConflictingOrientationError,
)


@dataclass(frozen=True)
class TapeTarget:
    """The printer a tape batch goes to, with the backend and the service that print on it."""

    printer: Printer
    backend: object
    service: PrintService


async def resolve_tape_target(
    session: AsyncSession,
    http: Request,
    auth: AuthContext,
    printer_key: str,
    *,
    printer_slug: str | None = None,
) -> TapeTarget:
    """The printer for ``printer_key`` and what prints on it, or the route's refusal.

    404 ``printer_not_found``; 400 ``printer_slug_mismatch`` when ``printer_slug`` names another
    printer; 403 when the key may not use the printer; 409 ``media_kind_mismatch`` for a page
    printer; 503 ``router_not_initialized``, ``printer_unreachable`` or
    ``service_not_initialized``. Nothing is claimed or stored before it returns.
    """
    # 1. Resolve printer (404 if unknown slug/uuid)
    printer = await printers_repo.resolve_by_slug_or_uuid(session, printer_key)
    if printer is None:
        raise HTTPException(404, detail={"error_code": "printer_not_found"})

    # 2. Konsistenz-Check: body.printer_slug muss zur URL passen (wenn gesetzt)
    if printer_slug is not None and printer_slug != printer.slug:
        raise HTTPException(
            400,
            detail={
                "error_code": "printer_slug_mismatch",
                "error_message": (
                    f"body.printer_slug={printer_slug!r} matches neither URL slug={printer.slug!r}."
                ),
            },
        )

    # 3. ACL: api-key may be restricted to a subset of printer_ids
    check_printer_access(auth, printer.id)

    # 3b. Tape jobs only: a page printer (IPP) prints sheets, not tape labels.
    require_tape_printer_http(printer)

    # 4. R3-Drift #10: backend_router direkt aus app.state — KEIN get_app_state.
    backend_router = getattr(http.app.state, "backend_router", None)
    if backend_router is None:
        raise HTTPException(503, detail={"error_code": "router_not_initialized"})

    backend = backend_router.get(printer.slug)
    if backend is None:
        raise HTTPException(
            503,
            detail={
                "error_code": "printer_unreachable",
                "error_message": f"No backend registered for slug={printer.slug!r}.",
            },
        )

    # 5. R4-A-C2-Fix (Volle Multi-Printer): pro-Drucker PrintService via service_for().
    try:
        service = backend_router.service_for(printer.slug)
    except KeyError as err:
        raise HTTPException(
            503,
            detail={
                "error_code": "service_not_initialized",
                "error_message": f"No PrintService registered for slug={printer.slug!r}.",
            },
        ) from err
    return TapeTarget(printer=printer, backend=backend, service=service)


DISPATCH_REFUSALS: tuple[type[Exception], ...] = (
    TooManyQueuedRunsError,
    ConflictingOrientationError,
    *KNOWN_PRINT_ERROR_TYPES,
)
"""What ``dispatch_batch`` raises that a route answers (the first two before the shared table)."""


def dispatch_refusal(exc: Exception, http: Request) -> HTTPException:
    """The route answer for an error of :data:`DISPATCH_REFUSALS`."""
    if isinstance(exc, TooManyQueuedRunsError):
        # 263-76: the rate-limit answer's shape; nothing was looked up, drawn or stored.
        return HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error_code": "too-many-queued-runs",
                "error_message": (
                    f"{exc} Retry after {QUEUED_RUN_RETRY_AFTER_S} seconds, or continue or "
                    "discard a waiting run."
                ),
                "retry_after_seconds": QUEUED_RUN_RETRY_AFTER_S,
            },
            headers={"Retry-After": str(QUEUED_RUN_RETRY_AFTER_S)},
        )
    if isinstance(exc, ConflictingOrientationError):
        # 422: a batch prints with one orientation (#258)
        return HTTPException(
            422,
            detail={
                "error_code": "conflicting_orientation",
                "error_message": "The batch items ask for different orientations.",
                "error_detail": {"orientations": list(exc.orientations)},
            },
        )
    # The shared table (#378): status, code, fixed text and detail under ``detail``.
    return print_error_http(exc, http)


async def record_batch(
    session: AsyncSession,
    auth: AuthContext,
    *,
    printer_id: UUID,
    run_id: UUID,
    job_ids: list[UUID],
    label_ids: list[UUID],
) -> BatchResponse:
    """Persist the tracking row of an accepted batch and answer it."""
    # auth.subject_id does NOT exist — use api_key_id or source
    created_by = str(auth.api_key_id) if auth.api_key_id else auth.source
    batch_row = PrintBatch(
        id=run_id,
        printer_id=printer_id,
        job_ids=[str(jid) for jid in job_ids],
        created_by=created_by,
    )
    await batches_repo.create(session, batch_row)
    return batch_response(printer_id, run_id, job_ids, label_ids)


def batch_response(
    printer_id: UUID, run_id: UUID, job_ids: list[UUID], label_ids: list[UUID]
) -> BatchResponse:
    """The answer for an accepted batch (also used when its tracking row could not be stored)."""
    return BatchResponse(
        batch_id=run_id,
        printer_id=printer_id,
        queued_at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        job_ids=[str(jid) for jid in job_ids],
        label_job_ids=[str(jid) for jid in label_ids],
        sub_job_size=MAX_LABELS_PER_TAPE_JOB,
    )
