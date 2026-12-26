# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The bounded read of the held numbers for the job's callback (1.9.0 P4, #151, Task 28; review
28a, M8 and G6).

The job's ``on_reserved`` callback runs under the global sheet write lock. Reading every held
number of a range of 100,000 numbers there would hold every other sheet write for the length of
that read, so the callback asks for two things only: which of the **previewed** numbers (at most
:data:`HELD_READ_MAX`) the hub holds now, and the highest held number of the range (``continue``
needs only that). The cost is a number of statements that depends on the numbers asked about, never
on the size of the range or of what is held.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
import pytest_asyncio
from app.asn.service import HELD_READ_MAX, HeldForJob, held_for_job
from app.models.asn import AsnReservation
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.helpers.asn import CONNECTION, seed_series

RANGE = (1, 100_000)


@pytest_asyncio.fixture
async def session(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as s:
        yield s


async def _hold(session: AsyncSession, series: Any, rows: dict[int, str]) -> None:
    now = datetime.now(UTC)
    await session.execute(
        insert(AsnReservation),
        [
            {
                "connection_id": CONNECTION,
                "number": n,
                "series_id": series,
                "state": state,
                "created_at": now,
                "state_changed_at": now,
            }
            for n, state in rows.items()
        ],
    )
    await session.commit()


def _recording(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    real = AsyncSession.execute

    async def execute(self: AsyncSession, statement: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(str(statement).lower())
        return await real(self, statement, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "execute", execute)
    return seen


async def test_it_names_the_previewed_numbers_the_hub_holds_and_the_highest_held(
    session: AsyncSession,
) -> None:
    series = await seed_series(session)
    await _hold(session, series, {5: "pending", 6: "printed", 7: "lost", 8: "seen", 90: "pending"})
    await _hold(session, series, {9: "released"})  # released is not held

    got = await held_for_job(session, CONNECTION, RANGE, [4, 5, 6, 7, 8, 9, 10])

    assert got == HeldForJob(among=frozenset({5, 6, 7, 8}), highest=90)


async def test_nothing_held_is_nothing(session: AsyncSession) -> None:
    await seed_series(session)
    assert await held_for_job(session, CONNECTION, RANGE, [1, 2, 3]) == HeldForJob(
        among=frozenset(), highest=None
    )


async def test_the_highest_is_of_this_range_and_this_connection_only(
    session: AsyncSession,
) -> None:
    series = await seed_series(session)
    other = await seed_series(session, "other")
    await _hold(session, series, {50: "printed", 500_000: "printed"})  # the second: out of range
    await session.execute(
        insert(AsnReservation),
        [
            {
                "connection_id": "other",
                "number": 70,
                "series_id": other,
                "state": "printed",
                "created_at": datetime.now(UTC),
                "state_changed_at": datetime.now(UTC),
            }
        ],
    )
    await session.commit()

    got = await held_for_job(session, CONNECTION, RANGE, [50, 70])

    assert got == HeldForJob(among=frozenset({50}), highest=50)


async def test_a_big_held_set_costs_two_statements_and_reads_only_what_was_asked(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """3,000 held numbers and a range of 100,000: the read is one ``IN`` over the three previewed
    numbers and one ``max``, not a read of the range (review 28a, M8)."""
    series = await seed_series(session)
    await _hold(session, series, dict.fromkeys(range(1000, 4000), "printed"))
    seen = _recording(monkeypatch)

    got = await held_for_job(session, CONNECTION, RANGE, [1000, 2500, 99_999])

    assert got == HeldForJob(among=frozenset({1000, 2500}), highest=3999)
    assert len(seen) == 2  # statement count: one IN-list, one max
    assert " in (" in seen[0] and "max(" in seen[1]
    assert "between" in seen[1]


async def test_the_statement_count_grows_with_the_numbers_asked_about_only(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    series = await seed_series(session)
    await _hold(session, series, dict.fromkeys(range(1, 2001), "pending"))
    seen = _recording(monkeypatch)

    got = await held_for_job(session, CONNECTION, RANGE, list(range(1, HELD_READ_MAX + 1)))

    assert len(got.among) == HELD_READ_MAX and got.highest == 2000
    assert len(seen) == HELD_READ_MAX // 500 + 1  # chunks of 500 and the max: three statements


async def test_more_numbers_than_a_page_can_hold_are_refused(session: AsyncSession) -> None:
    """A preview lists at most ``HELD_READ_MAX``: more is a caller that skipped the bound."""
    await seed_series(session)
    with pytest.raises(ValueError, match="at most"):
        await held_for_job(session, CONNECTION, RANGE, list(range(1, HELD_READ_MAX + 2)))
