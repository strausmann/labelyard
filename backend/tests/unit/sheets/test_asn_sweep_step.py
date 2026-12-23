# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The sweep step for a ``pending`` ASN reservation that no cell stands behind (Task 28a).

With ``on_reserved`` the cells and the reservations of a job commit together, so this is the
repair for what an older version, a failed migration or a manual edit may still leave. The sweep
iterates reserved cells only, so such a row would stay ``pending`` for good. It becomes
``printed``: held, never free, listed in the stale list (a number that may have been printed is
not freed by a guess). Task 26 re-review N3: this is not pass 2 of the settlement and the two do
not overlap.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
import pytest_asyncio
from app.asn.numbers import held_numbers
from app.models.asn import AsnReservation
from app.sheets import type_service as ts
from app.sheets.outcome import sweep_orphan_reservations, sweep_reservations
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.helpers.asn import (
    CONNECTION,
    RANGE,
    cell_states,
    mark_seen,
    reservation_rows,
    reservation_states,
    seed_asn_job,
    tagged_sheet,
)
from tests.unit.sheets.test_reservation import G48, KEY, _fields

Factory = async_sessionmaker[AsyncSession]
OLD = timedelta(hours=1)  # well past the sweep grace of 30 seconds


@pytest_asyncio.fixture
async def session(async_session_factory: Factory) -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as s:
        await ts.create_type(s, _fields(), G48, actor="tester")
        yield s


async def test_a_pending_reservation_without_a_reserved_cell_becomes_printed_after_the_sweep_grace(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    await seed_asn_job(session, KEY, job_state=None, cells_written=False, reservation_age=OLD)

    report = await sweep_reservations(async_session_factory)

    assert report.held == 2
    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}
    assert await held_numbers(session, CONNECTION, RANGE) == frozenset({101, 102})  # never free
    assert await cell_states(async_session_factory) == {}  # and no cell was invented


async def test_the_info_line_of_a_sweep_that_held_rows_says_how_many(
    session: AsyncSession, async_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    """Only the warning of the step said it; the one line that every sweep with work writes did
    not, so a sweep that held rows and did nothing else wrote no info line at all (N-b)."""
    await seed_asn_job(session, KEY, job_state=None, cells_written=False, reservation_age=OLD)

    with caplog.at_level("INFO", logger="app.sheets.outcome"):
        await sweep_reservations(async_session_factory)

    lines = [r.getMessage() for r in caplog.records if r.name == "app.sheets.outcome"]
    assert any("2 held" in line for line in lines), lines


async def test_the_rows_of_a_queued_job_with_cells_are_left_out_in_sql_not_read_every_sweep(
    session: AsyncSession, async_session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job that waits for hours (printer off, hub restarted) keeps reserved cells and pending
    rows. The step used to read those rows on every sweep to skip them in Python (N-c)."""
    await seed_asn_job(session, KEY, job_state="queued", reservation_age=OLD, age=OLD)
    seen: list[str] = []
    real = AsyncSession.execute

    async def recording(self: AsyncSession, statement: Any, *a: Any, **k: Any) -> Any:
        seen.append(str(statement).lower())
        return await real(self, statement, *a, **k)

    monkeypatch.setattr(AsyncSession, "execute", recording)

    report = await sweep_reservations(async_session_factory)

    assert report.held == 0
    pending = [
        s for s in seen if "from asn_reservations" in s and "state" in s and "created_at" in s
    ]
    assert pending and all("not in" in s for s in pending)
    assert await reservation_states(async_session_factory) == {101: "pending", 102: "pending"}


async def test_the_startup_sweep_repairs_the_same_rows(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    await seed_asn_job(session, KEY, job_state="done", cells_written=False, reservation_age=OLD)

    await sweep_orphan_reservations(async_session_factory, grace=timedelta(seconds=30))

    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}


async def test_a_young_pending_reservation_without_a_cell_is_left_alone(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """Its job may be between the insert of the cells and the commit."""
    await seed_asn_job(
        session, KEY, job_state=None, cells_written=False, reservation_age=timedelta(seconds=5)
    )

    report = await sweep_reservations(async_session_factory)

    assert report.held == 0
    assert await reservation_states(async_session_factory) == {101: "pending", 102: "pending"}


async def test_the_grace_is_the_one_of_the_sweep_and_counts_from_created_at(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    await seed_asn_job(session, KEY, job_state=None, cells_written=False, reservation_age=OLD)

    await sweep_reservations(async_session_factory, grace=timedelta(hours=2))  # not old enough
    assert await reservation_states(async_session_factory) == {101: "pending", 102: "pending"}

    await sweep_reservations(async_session_factory, grace=timedelta(minutes=30))
    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}


async def test_a_pending_reservation_whose_job_still_has_a_reserved_cell_is_left_to_its_job(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """The job has a reserved cell (number 101) and one of its reservations (102) has none: the
    job decides, the sweep does not."""
    sheet = await tagged_sheet(session, KEY)
    first = await seed_asn_job(
        session, KEY, numbers=[101], sheet=sheet, job_state="queued", reservation_age=OLD
    )
    await seed_asn_job(
        session,
        KEY,
        numbers=[102],
        first_cell=2,
        sheet=sheet,
        job_state=None,
        job_id=first.job_id,
        cells_written=False,
        reservation_age=OLD,
    )

    report = await sweep_reservations(async_session_factory)

    assert report.held == 0
    assert await reservation_states(async_session_factory) == {101: "pending", 102: "pending"}


async def test_only_a_pending_reservation_changes(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    await seed_asn_job(
        session,
        KEY,
        numbers=[101, 102],
        job_state=None,
        cells_written=False,
        reservation_age=OLD,
    )
    await mark_seen(async_session_factory, 101)  # Paperless holds it now

    await sweep_reservations(async_session_factory)

    assert await reservation_states(async_session_factory) == {101: "seen", 102: "printed"}


async def test_a_decided_job_follows_the_settlement_and_not_this_step(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """A job that certainly printed nothing has a reserved cell and an extra old reservation
    without one. Pass 2 of the settlement frees both (the job's outcome decides, it can delete);
    this step looks at jobs with no reserved cell and never deletes."""
    sheet = await tagged_sheet(session, KEY)
    clean = await seed_asn_job(
        session,
        KEY,
        numbers=[101],
        sheet=sheet,
        job_state="failed",
        result={"started": False},
        error="ipp_aborted",
        reservation_age=OLD,
    )
    await seed_asn_job(
        session,
        KEY,
        numbers=[102],
        first_cell=2,
        sheet=sheet,
        job_state=None,
        job_id=clean.job_id,
        cells_written=False,
        reservation_age=OLD,
    )

    await sweep_reservations(async_session_factory)

    assert await reservation_states(async_session_factory) == {}


async def test_a_reservation_of_no_job_at_all_is_held_too(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """No job id: nothing can ever settle it, and it must not stay pending for good."""
    await seed_asn_job(
        session, KEY, numbers=[101], job_state=None, cells_written=False, reservation_age=OLD
    )
    async with async_session_factory() as other:  # the helper always names a job: take it away
        await other.execute(update(AsnReservation).values(job_id=None))
        await other.commit()
    assert [r.job_id for r in await reservation_rows(async_session_factory)] == [None]

    await sweep_reservations(async_session_factory)

    assert await reservation_states(async_session_factory) == {101: "printed"}


@pytest.mark.parametrize("sweeper", ["sweep_reservations", "sweep_orphan_reservations"])
async def test_a_sweep_that_finds_nothing_changes_nothing(
    session: AsyncSession, async_session_factory: Factory, sweeper: str
) -> None:
    await seed_asn_job(session, KEY, job_state="queued")  # a normal job in flight

    if sweeper == "sweep_reservations":
        report = await sweep_reservations(async_session_factory)
    else:
        report = await sweep_orphan_reservations(async_session_factory)

    assert report.held == 0
    assert await reservation_states(async_session_factory) == {101: "pending", 102: "pending"}
