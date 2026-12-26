# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Seed an ASN job the way Task 28's job will leave it, without that job (1.9.0 P4, #151).

``seed_asn_job`` writes what a created ASN page job holds: the job row, ``reserved`` cells of
source ``paperless-asn`` (``ref`` is the number) on a tagged sheet, and one ``pending`` reservation
per number with the sheet, cell and job it belongs to. The tests then end the job, sweep, release or
resolve it through the real code and read both tables back. Every number, name and key is invented.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.asn.settle import ASN_CELL_SOURCE
from app.models.asn import AsnReservation, AsnSeries
from app.models.job import Job
from app.models.sheet import Sheet, SheetCell
from app.repositories.write_lock import write_transaction
from app.sheets import sheet_service as ss
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

Factory = async_sessionmaker[AsyncSession]

CONNECTION = "default"
RANGE = (1, 100_000)


@dataclass(frozen=True)
class SeededAsnJob:
    """What ``seed_asn_job`` wrote: the job, the sheet and the cell of every number."""

    job_id: UUID
    sheet_id: UUID
    sheet_code: str
    series_id: UUID
    connection_id: str
    cells: dict[int, int]  # cell_no -> number

    @property
    def numbers(self) -> list[int]:
        return [self.cells[c] for c in sorted(self.cells)]


async def seed_series(session: AsyncSession, connection_id: str = CONNECTION) -> UUID:
    """The one series of a connection (created once), wide enough for every test number."""
    found = (
        (
            await session.execute(
                select(AsnSeries).where(col(AsnSeries.connection_id) == connection_id)
            )
        )
        .scalars()
        .first()
    )
    if found is not None:
        return found.id
    series = AsnSeries(
        connection_id=connection_id,
        name="Everything",
        marker="",
        range_from=RANGE[0],
        range_to=RANGE[1],
        padding=5,
    )
    session.add(series)
    await session.commit()
    return series.id


async def tagged_sheet(
    session: AsyncSession, type_key: str, *, marked: int = 0, actor: str = "tester"
) -> tuple[UUID, str]:
    """A sheet the ASN job printed (tagged), with ``marked`` cells already used by hand."""
    async with write_transaction(session):
        sheet, _t, _v = await ss.create_sheet_locked(
            session,
            type_key=type_key,
            version=None,
            id_placement="manual",
            marks=dict.fromkeys(range(1, marked + 1), "hand"),
            note=None,
            actor=actor,
            asn=True,
        )
        await session.commit()
    return sheet.id, sheet.code


async def seed_asn_job(
    session: AsyncSession,
    type_key: str,
    *,
    numbers: Sequence[int] = (101, 102),
    first_cell: int = 1,
    sheet: tuple[UUID, str] | None = None,
    connection_id: str = CONNECTION,
    job_state: str | None = "printing",
    job_id: UUID | None = None,
    result: dict[str, Any] | None = None,
    error: str | None = None,
    finished_at: datetime | None = None,
    age: timedelta = timedelta(hours=1),
    reservations: bool = True,
    cells_written: bool = True,
    reservation_age: timedelta = timedelta(0),
) -> SeededAsnJob:
    """One page job with ``len(numbers)`` reserved ASN cells, from ``first_cell`` on.

    ``job_state=None`` writes no ``jobs`` row (the job was purged, or never saved). ``age``
    backdates the cells so a sweep's grace period has passed. ``reservations=False`` leaves the
    numbers without a row (a cell whose reservation is missing). ``cells_written=False`` is the
    opposite: the reservations name a cell but no cell row exists (what a crash between two
    transactions of an older version could leave), and ``reservation_age`` backdates their
    ``created_at``.
    """
    series_id = await seed_series(session, connection_id)
    sheet_id, sheet_code = sheet if sheet is not None else await tagged_sheet(session, type_key)
    job = job_id or uuid4()
    if job_state is not None:
        session.add(
            Job(
                id=job,
                printer_id=uuid4(),
                state=job_state,
                payload={"kind": "sheet_page", "detail": {"margin_id": False}},
                result=result,
                error=error,
                finished_at=finished_at,
            )
        )
    cells: dict[int, int] = {}
    stamp = datetime.now(UTC) - age
    for offset, number in enumerate(numbers):
        cell_no = first_cell + offset
        cells[cell_no] = number
        if cells_written:
            session.add(
                SheetCell(
                    sheet_id=sheet_id,
                    cell_no=cell_no,
                    state="reserved",
                    job_id=job,
                    source=ASN_CELL_SOURCE,
                    purpose=f"ASN {number}",
                    ref=str(number),
                    marked_by_hand=False,
                    updated_at=stamp,
                    updated_by="tester",
                )
            )
        if reservations:
            session.add(
                AsnReservation(
                    connection_id=connection_id,
                    number=number,
                    series_id=series_id,
                    state="pending",
                    sheet_id=sheet_id,
                    sheet_code=sheet_code,
                    cell_no=cell_no,
                    job_id=job,
                    created_at=datetime.now(UTC) - reservation_age,
                )
            )
    await session.commit()
    return SeededAsnJob(job, sheet_id, sheet_code, series_id, connection_id, cells)


async def reservation_states(factory: Factory, connection_id: str = CONNECTION) -> dict[int, str]:
    """``{number: state}`` of every reservation of the connection."""
    async with factory() as s:
        rows = (
            await s.execute(
                select(AsnReservation).where(col(AsnReservation.connection_id) == connection_id)
            )
        ).scalars()
        return {r.number: r.state for r in rows}


async def reservation_rows(factory: Factory) -> list[AsnReservation]:
    async with factory() as s:
        return list((await s.execute(select(AsnReservation))).scalars().all())


async def cell_states(factory: Factory, sheet_id: UUID | None = None) -> dict[int, str]:
    """``{cell_no: state}`` of the ASN cells (of one sheet, if given)."""
    async with factory() as s:
        stmt = select(SheetCell).where(col(SheetCell.source) == ASN_CELL_SOURCE)
        if sheet_id is not None:
            stmt = stmt.where(col(SheetCell.sheet_id) == sheet_id)
        return {c.cell_no: c.state for c in (await s.execute(stmt)).scalars()}


async def mark_seen(factory: Factory, number: int, connection_id: str = CONNECTION) -> None:
    """What the Paperless read of Task 27 does to a printed number that now exists there."""
    async with factory() as s:
        row = await s.get(AsnReservation, (connection_id, number))
        assert row is not None
        row.state = "seen"
        await s.commit()


async def sheet_row(factory: Factory, sheet_id: UUID) -> Sheet | None:
    async with factory() as s:
        return await s.get(Sheet, sheet_id)
