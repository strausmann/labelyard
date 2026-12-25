# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A sheet a failed print made, with nothing ever on it, is taken away again (1.9.0 P4, #151).

``delete_unused_sheet`` is what the undo of a refused or failed ASN job calls for the sheet the
job itself created (``ReservedPage.new_sheet``). It deletes only a sheet on which nothing ever
was: no cell of any state, no ASN reservation, no job that names it, never printed, not discarded.
Anything else it leaves alone, and says no. The prefix counter is not given back (like the purge
of a discarded sheet): the code is burned, the next sheet gets the next number.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from app.models.job import Job
from app.models.sheet import Sheet, SheetCell
from app.sheets import sheet_service as ss
from app.sheets import type_service as ts
from app.sheets.reservation import PlacementRequest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

from tests.unit.sheets.test_reservation import (
    G48,
    FakeBus,
    _fields,
    do_reserve,
    make_sheet,
    new,
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def session(async_session_factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[Any]:
    async with async_session_factory() as s:
        await ts.create_type(s, _fields(), G48, actor="tester")
        yield s


async def _sheet(session: AsyncSession, code: str) -> Sheet:
    return (await session.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()


async def _exists(session: AsyncSession, code: str) -> bool:
    session.expire_all()
    found = (
        await session.execute(select(Sheet).where(col(Sheet.code) == code))
    ).scalar_one_or_none()
    return found is not None


async def test_an_empty_sheet_is_deleted_and_its_code_is_not_given_back(
    session: AsyncSession,
) -> None:
    code = await make_sheet(session)
    sheet = await _sheet(session, code)

    deleted = await ss.delete_unused_sheet(session, sheet.id)

    assert deleted is True
    assert not await _exists(session, code)
    assert await make_sheet(session) != code, "the running number is burned, as after a purge"


async def test_the_deletion_tells_an_open_sheet_list_and_a_refusal_tells_nothing(
    session: AsyncSession,
) -> None:
    """A list that shows the sheet is told once (``sheet.updated`` for its code) so it reads again
    and the ghost is gone; a sheet that stays is not announced. Counter-test: no publish in
    ``delete_unused_sheet`` and the first half goes red."""
    code = await make_sheet(session)
    sheet = await _sheet(session, code)
    kept_code = await make_sheet(session, used=1)
    kept = await _sheet(session, kept_code)
    bus = FakeBus()

    assert await ss.delete_unused_sheet(session, sheet.id, bus=bus) is True
    assert [(e.event_type, e.data["code"]) for e in bus.events] == [("sheet.updated", code)]
    bus.events.clear()
    assert await ss.delete_unused_sheet(session, kept.id, bus=bus) is False
    assert bus.events == []


async def test_a_sheet_with_a_cell_of_any_state_stays(session: AsyncSession) -> None:
    code = await make_sheet(session, used=1)  # a cell marked by hand
    sheet = await _sheet(session, code)

    assert await ss.delete_unused_sheet(session, sheet.id) is False

    assert await _exists(session, code)
    cells = (await session.execute(select(SheetCell))).scalars().all()
    assert len(cells) == 1


@pytest.mark.parametrize("state", ["reserved", "used", "unconfirmed"])
async def test_a_sheet_with_a_cell_of_another_job_stays(session: AsyncSession, state: str) -> None:
    """The cell guard on its own: another request reserved a cell on the sheet and no hand mark
    set ``last_used_at`` (a cell reserved by a job sets neither it nor a job row yet). Only the
    cell count keeps the sheet; the hand-mark test above is held by the ``last_used_at`` guard.
    Counter-test: take the cell count out of ``sheet_is_unused`` and all three go red."""
    code = await make_sheet(session)
    sheet = await _sheet(session, code)
    assert sheet.last_used_at is None
    session.add(SheetCell(sheet_id=sheet.id, cell_no=1, state=state, job_id=uuid4(), source="api"))
    await session.commit()

    assert await ss.delete_unused_sheet(session, sheet.id) is False

    assert await _exists(session, code)
    assert len((await session.execute(select(SheetCell))).scalars().all()) == 1


async def test_a_sheet_a_job_names_stays(session: AsyncSession) -> None:
    code = await make_sheet(session)
    sheet = await _sheet(session, code)
    session.add(
        Job(
            id=uuid4(),
            printer_id=uuid4(),
            template_key=None,
            payload={"kind": "sheet_page", "detail": {"sheet_id": str(sheet.id)}},
            state="failed",
        )
    )
    await session.commit()

    assert await ss.delete_unused_sheet(session, sheet.id) is False

    assert await _exists(session, code)


async def test_a_printed_or_discarded_sheet_stays(session: AsyncSession) -> None:
    printed = await make_sheet(session)
    discarded = await make_sheet(session)
    row = await _sheet(session, printed)
    other = await _sheet(session, discarded)
    row_id, other_id = row.id, other.id
    row.id_printed = True
    other.state = "discarded"
    await session.commit()

    assert await ss.delete_unused_sheet(session, row_id) is False
    assert await ss.delete_unused_sheet(session, other_id) is False

    assert await _exists(session, printed) and await _exists(session, discarded)


async def test_an_unknown_sheet_is_not_an_error(session: AsyncSession) -> None:
    assert await ss.delete_unused_sheet(session, uuid4()) is False


async def test_a_reserved_page_says_whether_its_sheet_is_new(session: AsyncSession) -> None:
    """The undo deletes only a sheet the failed call made: the page says so."""
    code = await make_sheet(session)
    placements: list[PlacementRequest] = [
        PlacementRequest(sheet_code=code, new_sheet=None, count=1),
        new("cell"),
    ]

    pages = await do_reserve(session, placements, 3)

    assert [(p.sheet_code == code, p.new_sheet) for p in pages] == [(True, False), (False, True)]
