# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Paperless connections and ASN series (1.9.0 P4, #151, spec 10.7, ADR 0083).

A print key reads the list of connections (no address, no token) and the series of a connection.
Every write and the probe need the admin scope. The tokens of these connections are in practice
Paperless superuser tokens: a token is never in an answer, a log line, an error or the OpenAPI
document, and a validation error names field paths only (``app.api.error_handlers``).
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.sheet_common import actor
from app.asn import series as series_service
from app.asn.connections import PaperlessConnections
from app.asn.errors import ERRORS
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_admin, require_print
from app.db.session import get_session
from app.schemas.asn import (
    ConnectionCreate,
    ConnectionDetail,
    ConnectionPatch,
    ConnectionView,
    ProbeAnswer,
    ProbeIn,
    SeriesIn,
    SeriesPatch,
    SeriesRow,
)

router = APIRouter(prefix="/api/v1/asn/connections", tags=["asn"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
PrintDep = Annotated[AuthContext, Depends(require_print)]
AdminDep = Annotated[AuthContext, Depends(require_admin)]
ConnectionPath = Annotated[
    str, Path(max_length=64, description="The connection's identifier; `default` is the settings.")
]


_DETAIL_NOTES = {
    "asn_series_overlap": (
        "`error_detail.overlaps` names the series the range runs into: `series_id`, `name`, "
        "`range_from` and `range_to`."
    ),
    "asn_series_range_invalid": "`error_detail.field` names the range field that is wrong.",
}


def _codes(*codes: str) -> dict[int | str, dict[str, Any]]:
    """The documented refusals: one entry per status, the fixed texts of its codes."""
    grouped: dict[int, list[str]] = {}
    for code in codes:
        note = f" {_DETAIL_NOTES[code]}" if code in _DETAIL_NOTES else ""
        grouped.setdefault(ERRORS[code][0], []).append(f"`{code}`: {ERRORS[code][1]}{note}")
    return {code: {"description": " ".join(texts)} for code, texts in grouped.items()}


def _holder(request: Request) -> PaperlessConnections:
    holder: PaperlessConnections = request.app.state.paperless_connections
    return holder


# -- connections ---------------------------------------------------------------------------------


@router.get("", response_model=list[ConnectionView], summary="List the Paperless connections")
async def list_connections(
    request: Request, session: SessionDep, _auth: PrintDep
) -> list[ConnectionView]:
    """`default` first, then the others. Each carries its last known probe state (`checking` while
    none is known: the answer never waits for Paperless, ask again), the visibility warning of a
    connected probe, the `address_shared` warning and the number of its series; never an
    address."""
    return await _holder(request).list(session)


@router.post(
    "",
    response_model=ConnectionDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Add a Paperless connection",
    responses=_codes(
        "asn_invalid_value",
        "paperless_connection_slug_reserved",
        "paperless_connection_limit",
        "paperless_connection_exists",
        "paperless_connection_address_in_use",
    ),
)
async def create_connection(
    body: ConnectionCreate, request: Request, session: SessionDep, auth: AdminDep
) -> ConnectionDetail:
    return await _holder(request).create(session, body, actor=actor(auth))


@router.get(
    "/{connection}",
    response_model=ConnectionDetail,
    summary="One Paperless connection with its address",
    responses=_codes("paperless_connection_not_found"),
)
async def get_connection(
    connection: ConnectionPath, request: Request, session: SessionDep, _auth: AdminDep
) -> ConnectionDetail:
    return await _holder(request).detail(session, connection)


@router.patch(
    "/{connection}",
    response_model=ConnectionDetail,
    summary="Change a Paperless connection",
    description=(
        "The fields that are sent replace the stored ones. A changed address (scheme, host, "
        "port or path) needs the token again. The identifier never changes."
    ),
    responses=_codes(
        "asn_invalid_value",
        "paperless_token_required",
        "paperless_connection_address_in_use",
        "paperless_connection_slug_immutable",
        "paperless_connection_default_in_settings",
        "paperless_connection_not_found",
        "asn_write_conflict",
    ),
)
async def update_connection(
    connection: ConnectionPath,
    body: ConnectionPatch,
    request: Request,
    session: SessionDep,
    auth: AdminDep,
) -> ConnectionDetail:
    return await _holder(request).update(session, connection, body, actor=actor(auth))


@router.delete(
    "/{connection}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a Paperless connection that has no series and no reservations",
    responses=_codes("paperless_connection_in_use", "paperless_connection_not_found"),
)
async def delete_connection(
    connection: ConnectionPath, request: Request, session: SessionDep, auth: AdminDep
) -> Response:
    await _holder(request).delete(session, connection, actor=actor(auth))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{connection}/probe",
    response_model=ProbeAnswer,
    summary="Test a Paperless connection, with its saved values or with unsaved ones",
    description=(
        "Without a body the saved values are tested. With a body the typed values are tested "
        "over the saved ones; the saved token is sent to the saved address only, so a changed "
        "address needs a token here too. A connected answer also carries the visibility "
        "warning; it never changes the outcome."
    ),
    responses=_codes(
        "asn_invalid_value",
        "paperless_token_required",
        "paperless_connection_default_in_settings",
        "paperless_connection_not_found",
    ),
)
async def probe_connection(
    connection: ConnectionPath,
    request: Request,
    session: SessionDep,
    _auth: AdminDep,
    body: ProbeIn | None = None,
) -> ProbeAnswer:
    # The check of the key left a read transaction on this request's session: end it, so that no
    # pooled connection waits while Paperless answers (ADR 0069, rule 3).
    if session.in_transaction():
        await session.commit()
    return await _holder(request).probe(connection, body)


# -- series --------------------------------------------------------------------------------------


@router.get(
    "/{connection}/series",
    response_model=list[SeriesRow],
    summary="List the series of a connection",
    description=(
        "A connection without series answers an empty list; it cannot print until one is added."
    ),
    responses=_codes("paperless_connection_not_found"),
)
async def list_series(
    connection: ConnectionPath, request: Request, session: SessionDep, _auth: PrintDep
) -> list[SeriesRow]:
    return await series_service.list_series(session, _holder(request), connection)


_SERIES_RULES = (
    "asn_marker_has_digits",
    "asn_marker_invalid",
    "asn_series_range_invalid",
    "asn_series_padding_invalid",
    "asn_series_overlap",
    "asn_invalid_value",
)


@router.post(
    "/{connection}/series",
    response_model=SeriesRow,
    status_code=status.HTTP_201_CREATED,
    summary="Add a series",
    responses=_codes(
        *_SERIES_RULES, "asn_series_limit", "paperless_connection_not_found", "asn_write_conflict"
    ),
)
async def create_series(
    connection: ConnectionPath,
    body: SeriesIn,
    request: Request,
    session: SessionDep,
    auth: AdminDep,
) -> SeriesRow:
    return await series_service.create_series(
        session, _holder(request), connection, body, actor=actor(auth)
    )


@router.patch(
    "/{connection}/series/{series_id}",
    response_model=SeriesRow,
    summary="Change a series",
    description=(
        "A marker change keeps every reservation (the marker is presentation). A range change "
        "is refused when it leaves a reservation of the series outside the range."
    ),
    responses=_codes(
        *_SERIES_RULES,
        "asn_series_range_excludes_reservations",
        "asn_series_not_found",
        "paperless_connection_not_found",
        "asn_write_conflict",
    ),
)
async def update_series(
    connection: ConnectionPath,
    series_id: UUID,
    body: SeriesPatch,
    request: Request,
    session: SessionDep,
    auth: AdminDep,
) -> SeriesRow:
    return await series_service.update_series(
        session, _holder(request), connection, series_id, body, actor=actor(auth)
    )


@router.delete(
    "/{connection}/series/{series_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a series that holds no number",
    description=(
        "A series whose reservations are all released is deleted together with those rows; any "
        "other reservation (pending, printed, seen, lost) refuses the delete."
    ),
    responses=_codes(
        "asn_series_in_use",
        "asn_series_not_found",
        "paperless_connection_not_found",
        "asn_write_conflict",
    ),
)
async def delete_series(
    connection: ConnectionPath,
    series_id: UUID,
    request: Request,
    session: SessionDep,
    auth: AdminDep,
) -> Response:
    await series_service.delete_series(
        session, _holder(request), connection, series_id, actor=actor(auth)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
