# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""ASN series: the validation rules and the writes (1.9.0 P4, #151, spec 10.7, ADR 0083).

A series belongs to one connection and has a letters-only marker, a range inside the ASN space
and a padding. Series are explicit rows: there is no implicit series (operator ruling).

**The marker rule, one for all three places** (the API, the table CHECK ``ck_asn_series_marker``
and the label text ``app.asn.text``): the marker is up to eight letters A to Z. The API takes it in
either case and stores it in upper case (:func:`normalise_marker`); the table and the label text
accept capitals only, so a lower-case marker cannot reach either. A
digit is refused first with its own code (``asn_marker_has_digits``): Paperless removes every
non-digit after the prefix and parses the rest as an integer, so a digit in a marker would change
the number. Any other character (a space, an accented letter) is ``asn_marker_invalid``.

Every write runs in ``write_transaction`` (the one write lock) and checks and writes inside it, so
two writes at once cannot both pass: two overlapping series, the delete of a connection while a
series is added, the delete of a series while a number of it is reserved. An ``IntegrityError`` is
answered as ``asn_write_conflict``, never as a 500.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Final
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.asn.audit import audit
from app.asn.errors import AsnApiError, SeriesInvalidError
from app.asn.text import MAX_NUMBER, MAX_PADDING, MIN_PADDING, asn_text, normalise_marker
from app.models.asn import ASN_HELD_STATES, AsnReservation, AsnSeries
from app.repositories.write_lock import write_transaction
from app.schemas.asn import NAME_MAX, SeriesIn, SeriesPatch, SeriesRow
from app.sheets.text import sanitise_text

if TYPE_CHECKING:
    from app.asn.connections import PaperlessConnections

#: The most series a connection holds. It equals the number of ranges the Paperless client keeps a
#: read for at the same time (``MAX_RANGE_KEYS``), so the series of one connection can all be read.
MAX_SERIES_PER_CONNECTION: Final = 16
#: The position in a range whose number is the example of a label (the 107th, as the mockups show).
EXAMPLE_POSITION: Final = 107


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_series(
    connection_id: str,
    candidate: SeriesIn,
    existing: Sequence[AsnSeries],
    *,
    editing: UUID | None = None,
) -> None:
    """Refuse a series that breaks a rule; returns nothing when it is fine.

    Order: marker, range, padding, overlap. ``existing`` may hold the series of every connection:
    only those of ``connection_id`` count, because another connection is another integer space.
    ``editing`` is the id of the series being changed; it does not overlap itself.

    Raises:
        SeriesInvalidError: ``asn_marker_has_digits``, ``asn_marker_invalid``,
            ``asn_series_range_invalid``, ``asn_series_padding_invalid`` or
            ``asn_series_overlap``.
    """
    marker = candidate.marker
    if any(ch.isdigit() for ch in marker):
        raise SeriesInvalidError("asn_marker_has_digits", field="marker")
    try:
        normalise_marker(marker)
    except ValueError:
        raise SeriesInvalidError("asn_marker_invalid", field="marker") from None
    low, high = candidate.range_from, candidate.range_to
    # The error names the field that is wrong: a start outside the ASN space is the start's fault;
    # an end outside it, or below the start, is the end's.
    if not _is_int(low) or not 1 <= low <= MAX_NUMBER:
        raise SeriesInvalidError("asn_series_range_invalid", field="range_from")
    if not _is_int(high) or not low <= high <= MAX_NUMBER:
        raise SeriesInvalidError("asn_series_range_invalid", field="range_to")
    if not _is_int(candidate.padding) or not MIN_PADDING <= candidate.padding <= MAX_PADDING:
        raise SeriesInvalidError("asn_series_padding_invalid", field="padding")
    # The lowest series the range runs into is named, so that the answer does not flicker.
    for other in sorted(existing, key=lambda s: (s.range_from, str(s.id))):
        if other.connection_id != connection_id or other.id == editing:
            continue
        if low <= other.range_to and other.range_from <= high:  # touching ends overlap too
            raise SeriesInvalidError(
                "asn_series_overlap",
                field="range_from",
                extra={
                    "overlaps": {
                        "series_id": str(other.id),
                        "name": other.name,
                        "range_from": other.range_from,
                        "range_to": other.range_to,
                    }
                },
            )


def example_text(prefix: str, series: AsnSeries) -> str:
    """The label text of the 107th number of the series (the last one in a shorter range)."""
    number = min(series.range_from + EXAMPLE_POSITION - 1, series.range_to)
    return asn_text(prefix, series.marker, number, series.padding)


def to_row(series: AsnSeries, prefix: str) -> SeriesRow:
    return SeriesRow(
        id=series.id,
        name=series.name,
        marker=series.marker,
        range_from=series.range_from,
        range_to=series.range_to,
        padding=series.padding,
        example=example_text(prefix, series),
    )


def _clean_name(name: str) -> str:
    try:
        return sanitise_text(name, max_len=NAME_MAX, required=True)
    except ValueError:
        raise AsnApiError("asn_invalid_value", field="name") from None


async def _series_of(session: AsyncSession, connection_id: str) -> list[AsnSeries]:
    result = await session.execute(
        select(AsnSeries)
        .where(col(AsnSeries.connection_id) == connection_id)
        .order_by(col(AsnSeries.range_from), col(AsnSeries.id))
    )
    return list(result.scalars())


async def _get_locked(session: AsyncSession, connection_id: str, series_id: UUID) -> AsnSeries:
    row = await session.get(AsnSeries, series_id)
    if row is None or row.connection_id != connection_id:
        raise AsnApiError("asn_series_not_found")
    return row


async def list_series(
    session: AsyncSession, connections: PaperlessConnections, connection_id: str
) -> list[SeriesRow]:
    """The series of a connection by range start; empty for a connection without any."""
    connections.require(connection_id)
    prefix = connections.prefix(connection_id)
    return [to_row(s, prefix) for s in await _series_of(session, connection_id)]


async def create_series(
    session: AsyncSession,
    connections: PaperlessConnections,
    connection_id: str,
    body: SeriesIn,
    *,
    actor: str,
) -> SeriesRow:
    name = _clean_name(body.name)
    candidate = body.model_copy(update={"name": name})
    validate_series(connection_id, candidate, [])  # the cheap refusals before the lock
    try:
        async with write_transaction(session):
            await connections.ensure_row_locked(session, connection_id)
            existing = await _series_of(session, connection_id)
            if len(existing) >= MAX_SERIES_PER_CONNECTION:
                raise AsnApiError("asn_series_limit")
            validate_series(connection_id, candidate, existing)
            row = AsnSeries(
                connection_id=connection_id,
                name=name,
                marker=normalise_marker(candidate.marker),
                range_from=candidate.range_from,
                range_to=candidate.range_to,
                padding=candidate.padding,
            )
            session.add(row)
            await session.flush()
            await session.commit()
    except IntegrityError:
        raise AsnApiError("asn_write_conflict") from None
    audit("series created", actor=actor, connection=connection_id, series=row.id)
    return to_row(row, connections.prefix(connection_id))


async def update_series(
    session: AsyncSession,
    connections: PaperlessConnections,
    connection_id: str,
    series_id: UUID,
    body: SeriesPatch,
    *,
    actor: str,
) -> SeriesRow:
    sent = body.model_fields_set
    try:
        async with write_transaction(session):
            await connections.ensure_row_locked(session, connection_id)
            row = await _get_locked(session, connection_id, series_id)
            merged = SeriesIn(
                name=_clean_name(body.name) if body.name is not None else row.name,
                marker=body.marker if body.marker is not None else row.marker,
                range_from=body.range_from if body.range_from is not None else row.range_from,
                range_to=body.range_to if body.range_to is not None else row.range_to,
                padding=body.padding if body.padding is not None else row.padding,
            )
            existing = await _series_of(session, connection_id)
            validate_series(connection_id, merged, existing, editing=row.id)
            if (merged.range_from, merged.range_to) != (row.range_from, row.range_to) and (
                await _reservations_outside(session, row.id, merged.range_from, merged.range_to)
            ):
                raise AsnApiError("asn_series_range_excludes_reservations", field="range_from")
            row.name, row.marker = merged.name, normalise_marker(merged.marker)
            row.range_from, row.range_to, row.padding = (
                merged.range_from,
                merged.range_to,
                merged.padding,
            )
            session.add(row)
            await session.flush()
            await session.commit()
    except IntegrityError:
        raise AsnApiError("asn_write_conflict") from None
    audit(
        "series changed",
        actor=actor,
        connection=connection_id,
        series=series_id,
        fields=sorted(sent),
    )
    return to_row(row, connections.prefix(connection_id))


async def delete_series(
    session: AsyncSession,
    connections: PaperlessConnections,
    connection_id: str,
    series_id: UUID,
    *,
    actor: str,
) -> None:
    """Delete a series that holds no number.

    A number in a held state (``pending``, ``printed``, ``seen``, ``lost``) keeps the series. A
    series whose reservations are all ``released`` is deleted, and those rows go with it in the
    same transaction under the write lock: a released number is free again, so it holds nothing.
    The composite foreign key of ``asn_reservations`` refuses a delete that leaves a row behind
    too; the explicit check comes first so that the person gets the 422 and not an
    ``IntegrityError``.
    """
    try:
        async with write_transaction(session):
            await connections.ensure_row_locked(session, connection_id)
            row = await _get_locked(session, connection_id, series_id)
            if await _held_count(session, row.id):
                raise AsnApiError("asn_series_in_use")
            await session.execute(
                delete(AsnReservation).where(col(AsnReservation.series_id) == row.id)
            )  # what is left is released
            await session.delete(row)
            await session.flush()
            await session.commit()
    except IntegrityError:
        raise AsnApiError("asn_write_conflict") from None
    connections.last_known.forget_series(connection_id, series_id)
    audit("series deleted", actor=actor, connection=connection_id, series=series_id)


async def _held_count(session: AsyncSession, series_id: UUID) -> int:
    """The numbers of the series in a held state (a ``released`` number holds nothing)."""
    result = await session.execute(
        select(func.count())
        .select_from(AsnReservation)
        .where(
            and_(
                col(AsnReservation.series_id) == series_id,
                col(AsnReservation.state).in_(ASN_HELD_STATES),
            )
        )
    )
    return int(result.scalar_one())


async def _reservations_outside(session: AsyncSession, series_id: UUID, low: int, high: int) -> int:
    """Held reservations of the series (a ``released`` number is free) outside ``low..high``."""
    result = await session.execute(
        select(func.count())
        .select_from(AsnReservation)
        .where(
            and_(
                col(AsnReservation.series_id) == series_id,
                col(AsnReservation.state).in_(ASN_HELD_STATES),
                or_(col(AsnReservation.number) < low, col(AsnReservation.number) > high),
            )
        )
    )
    return int(result.scalar_one())
