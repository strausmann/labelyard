# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The stale list shows a hand-resolved number at once, with a typed reason (Task 28a, R5).

A person who resolves the cells of a page as "not printed" frees the cells and, by design, never
the numbers (their word is no proof). Without a way on, the number would wait ``stale_days`` in the
stale list. The list therefore also shows, at once, a ``printed`` number whose cell is no longer
held by the job that printed it, with ``reason: reported_not_printed``; the others are
``not_scanned``. Derived from the cell rows: no stored field.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from app.asn.service import stale_numbers
from app.models.asn import AsnReservation
from app.models.sheet import Sheet, SheetCell
from app.sheets import type_service as ts
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

from tests.helpers.asn import CONNECTION, RANGE, SeededAsnJob, seed_asn_job, tagged_sheet
from tests.unit.sheets.test_reservation import G48, KEY, _fields

Factory = async_sessionmaker[AsyncSession]
DAYS = 30


@pytest_asyncio.fixture
async def session(async_session_factory: Factory) -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as s:
        await ts.create_type(s, _fields(), G48, actor="tester")
        yield s


async def _printed(session: AsyncSession, **kw: object) -> SeededAsnJob:
    """One printed number (101) of a finished job, recorded now unless ``age`` says otherwise."""
    job = await seed_asn_job(session, KEY, numbers=[101], job_state="done", **kw)  # type: ignore[arg-type]
    await session.execute(update(AsnReservation).values(state="printed"))
    await session.commit()
    return job


async def _recorded(session: AsyncSession, days_ago: int) -> None:
    """The number was recorded as printed ``days_ago`` days ago."""
    await session.execute(
        update(AsnReservation).values(state_changed_at=datetime.now(UTC) - timedelta(days=days_ago))
    )
    await session.commit()


async def _list(session: AsyncSession) -> list[tuple[int, str, int]]:
    rows, total = await stale_numbers(session, CONNECTION, RANGE, DAYS)
    assert total == len(rows)
    return [(r.number, r.reason, r.days) for r in rows]


async def _free_the_cell(session: AsyncSession) -> None:
    """What a hand resolve as "not printed" does to the cell: it is deleted (free)."""
    await session.execute(delete(SheetCell))
    await session.commit()


async def test_a_young_number_whose_cell_is_still_its_jobs_is_not_listed(
    session: AsyncSession,
) -> None:
    await _printed(session)
    assert await _list(session) == []


async def test_a_young_number_whose_cell_was_freed_by_hand_is_listed_at_once(
    session: AsyncSession,
) -> None:
    await _printed(session)
    await _free_the_cell(session)

    assert await _list(session) == [(101, "reported_not_printed", 0)]


async def test_an_old_number_with_its_cell_is_not_scanned(session: AsyncSession) -> None:
    await _printed(session)
    await _recorded(session, 45)

    assert await _list(session) == [(101, "not_scanned", 45)]


async def test_a_cell_that_another_job_took_since_is_not_the_numbers_cell(
    session: AsyncSession,
) -> None:
    """The cell was freed and used again for another number: it is not the first job's cell."""
    first = await _printed(session)
    await _free_the_cell(session)
    sheet = (first.sheet_id, first.sheet_code)
    await seed_asn_job(session, KEY, numbers=[777], sheet=sheet, job_state="queued")  # cell 1 again

    assert (101, "reported_not_printed", 0) in await _list(session)


async def test_a_purged_sheet_is_not_scanned_and_waits_for_its_days(
    session: AsyncSession,
) -> None:
    """A purged sheet takes its cells with it, which says nothing about the labels."""
    first = await _printed(session)
    await session.execute(delete(SheetCell))
    await session.execute(delete(Sheet).where(col(Sheet.id) == first.sheet_id))
    await session.commit()
    assert await _list(session) == []  # young: not listed, whatever the cells say

    await _recorded(session, 40)
    assert await _list(session) == [(101, "not_scanned", 40)]


async def test_a_discarded_sheet_follows_its_cells(session: AsyncSession) -> None:
    """Discarding keeps the cells (the numbers stay held), so a young number stays unlisted; a cell
    that was freed by hand before the discard is still reported."""
    kept = await _printed(session)
    await session.execute(
        update(Sheet).where(col(Sheet.id) == kept.sheet_id).values(state="discarded")
    )
    await session.commit()
    assert await _list(session) == []

    await _free_the_cell(session)
    assert await _list(session) == [(101, "reported_not_printed", 0)]


async def test_a_number_without_a_sheet_or_a_job_is_never_reported(session: AsyncSession) -> None:
    await _printed(session)
    await session.execute(update(AsnReservation).values(sheet_id=None))
    await session.commit()
    assert await _list(session) == []  # no sheet: nothing to tell from the cells
    await session.execute(update(AsnReservation).values(sheet_id=uuid4(), job_id=None))
    await session.commit()
    assert await _list(session) == []


async def test_the_total_counts_the_reported_numbers_too(session: AsyncSession) -> None:
    sheet = await tagged_sheet(session, KEY)
    await seed_asn_job(session, KEY, numbers=[101, 102, 103], sheet=sheet, job_state="done")
    await session.execute(update(AsnReservation).values(state="printed"))
    await session.execute(delete(SheetCell).where(col(SheetCell.cell_no).in_([1, 3])))
    await session.commit()

    rows, total = await stale_numbers(session, CONNECTION, RANGE, DAYS)

    assert total == 2 and [r.number for r in rows] == [101, 103]
    assert {r.reason for r in rows} == {"reported_not_printed"}


async def test_a_reported_number_is_not_cut_off_by_the_cap_of_older_rows(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The list is capped and ordered oldest first; a reported number is recent by construction,
    so on an archive full of old unscanned rows it would be the one cut off, which is the case the
    typed reason exists for (review 28a, M5). Reported rows come first, then the oldest."""
    monkeypatch.setattr("app.asn.service.STALE_LIST_MAX", 2)
    sheet = await tagged_sheet(session, KEY)
    await seed_asn_job(session, KEY, numbers=[101, 102, 103, 104], sheet=sheet, job_state="done")
    await session.execute(update(AsnReservation).values(state="printed"))
    for number, days in ((101, 90), (102, 80), (103, 70)):  # old, cell still the job's
        await session.execute(
            update(AsnReservation)
            .where(col(AsnReservation.number) == number)
            .values(state_changed_at=datetime.now(UTC) - timedelta(days=days))
        )
    await session.execute(delete(SheetCell).where(col(SheetCell.cell_no) == 4))  # 104: reported
    await session.commit()

    rows, total = await stale_numbers(session, CONNECTION, RANGE, DAYS)

    assert total == 4
    assert [(r.number, r.reason) for r in rows] == [
        (104, "reported_not_printed"),  # the cap kept it, ahead of the older rows
        (101, "not_scanned"),
    ]


@pytest.mark.parametrize("state", ["pending", "seen", "lost", "released"])
async def test_only_a_printed_number_is_listed(session: AsyncSession, state: str) -> None:
    await _printed(session)
    await _free_the_cell(session)
    await session.execute(update(AsnReservation).values(state=state))
    await session.commit()
    assert await _list(session) == []
