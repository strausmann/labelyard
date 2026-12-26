# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The number service: free lists, the four counts, the stale list and ``reconcile_seen``.

``compute_numbers`` is the one place that picks numbers and writes their runs: the numbers route
and Task 28's preview both call it, so allocation and the typed list exist once. The database
functions are given a session; every number, code and name is invented (1.9.0 P4, #151, Task 27).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.asn.numbers import SeriesExhaustedError
from app.asn.service import (
    STALE_LIST_MAX,
    compute_numbers,
    count_sets,
    held_by_state,
    highest_taken,
    reconcile_seen,
    stale_numbers,
)
from app.models.asn import AsnReservation, AsnSeries
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.helpers.asn import seed_series

Factory = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def _series(low: int = 1, high: int = 1000, *, marker: str = "", padding: int = 5) -> AsnSeries:
    return AsnSeries(
        connection_id="default",
        name="Test",
        marker=marker,
        range_from=low,
        range_to=high,
        padding=padding,
    )


# ----------------------------------------------------------------------- compute_numbers
def test_fill_gaps_lists_the_gaps_as_runs_and_then_an_open_tail() -> None:
    assigned = frozenset(set(range(1, 101)) - {7, 12, 18, 19, 20, 21})
    got = compute_numbers(
        mode="fill_gaps",
        series=_series(),
        prefix="ASN",
        count=9,
        held=frozenset(range(101, 111)),
        assigned=assigned,
    )
    assert got.numbers == [7, 12, 18, 19, 20, 21, 111, 112, 113]
    assert [(r.first, r.last) for r in got.runs.runs] == [(7, 7), (12, 12), (18, 21)]
    assert got.runs.open_from == 111  # everything from here on: the part above the highest
    assert (got.head, got.padding, got.ends_at) == ("ASN", 5, 113)


def test_a_fill_gaps_list_that_stays_inside_the_gaps_has_no_open_tail() -> None:
    got = compute_numbers(
        mode="fill_gaps",
        series=_series(),
        prefix="ASN",
        count=2,
        held=frozenset(),
        assigned=frozenset(set(range(1, 101)) - {7, 12, 18}),
    )
    assert got.numbers == [7, 12]
    assert got.runs.open_from is None  # the list never reached the tail
    assert got.ends_at == 12


def test_continue_is_all_tail_and_starts_above_the_highest_of_both_sources() -> None:
    got = compute_numbers(
        mode="continue",
        series=_series(marker="GEM", padding=6),
        prefix="ASN",
        count=3,
        held=frozenset({130}),
        highest_assigned=120,
    )
    assert got.numbers == [131, 132, 133]
    assert got.runs.runs == ()
    assert got.runs.open_from == 131
    assert (got.head, got.padding) == ("ASN-GEM-", 6)


def test_an_empty_range_starts_at_its_first_number_in_both_modes() -> None:
    fill = compute_numbers(
        mode="fill_gaps",
        series=_series(500, 900),
        prefix="ASN",
        count=2,
        held=frozenset(),
        assigned=frozenset({3, 7000}),  # outside the range: no one's business
    )
    cont = compute_numbers(
        mode="continue",
        series=_series(500, 900),
        prefix="ASN",
        count=2,
        held=frozenset(),
        highest_assigned=None,
    )
    assert fill.numbers == cont.numbers == [500, 501]
    assert fill.runs.open_from == cont.runs.open_from == 500


def test_a_count_of_zero_lists_nothing_and_has_no_end() -> None:
    got = compute_numbers(
        mode="continue", series=_series(), prefix="ASN", count=0, held=frozenset()
    )
    assert (got.numbers, got.runs.runs, got.runs.open_from, got.ends_at) == ([], (), None, None)


def test_a_used_up_range_raises_with_the_mode_of_the_call() -> None:
    with pytest.raises(SeriesExhaustedError) as fill:
        compute_numbers(
            mode="fill_gaps",
            series=_series(1, 10),
            prefix="ASN",
            count=1,
            held=frozenset(range(1, 11)),
            assigned=frozenset(),
        )
    assert fill.value.mode == "fill_gaps"
    with pytest.raises(SeriesExhaustedError) as cont:
        compute_numbers(
            mode="continue",
            series=_series(1, 10),
            prefix="ASN",
            count=1,
            held=frozenset(),
            highest_assigned=10,
        )
    assert cont.value.mode == "continue"


def test_each_mode_takes_only_what_it_reads() -> None:
    with pytest.raises(TypeError, match="assigned"):  # fill gaps needs the set
        compute_numbers(mode="fill_gaps", series=_series(), prefix="ASN", count=1, held=frozenset())
    with pytest.raises(TypeError, match="highest"):  # continue never gets the set
        compute_numbers(
            mode="continue",
            series=_series(),
            prefix="ASN",
            count=1,
            held=frozenset(),
            assigned=frozenset({1}),
        )


# ---------------------------------------------------------------------------- count_sets
def test_the_four_counts_are_disjoint_and_add_up_to_the_range() -> None:
    by_state = {
        "pending": frozenset({14}),
        "printed": frozenset({11, 12, 13}),
        "seen": frozenset({17}),  # its document is gone from Paperless: still assigned
        "lost": frozenset({15, 16}),
    }
    counts = count_sets((1, 100), frozenset(range(1, 11)) - {5}, by_state)
    assert counts.assigned == 9 + 1  # the Paperless set and the seen number
    assert counts.printed == 4  # pending counts as printed: held, never free
    assert counts.lost == 2
    assert counts.free == 100 - 10 - 4 - 2
    assert counts.assigned + counts.printed + counts.lost + counts.free == 100


def test_a_number_that_paperless_has_is_counted_once_as_assigned() -> None:
    by_state = {
        "pending": frozenset(),
        "printed": frozenset({5}),
        "seen": frozenset(),
        "lost": frozenset({6}),
    }
    counts = count_sets((1, 10), frozenset({5, 6}), by_state)
    assert (counts.assigned, counts.printed, counts.lost, counts.free) == (2, 0, 0, 8)


def test_gaps_are_the_free_numbers_below_the_highest_taken_number() -> None:
    by_state = {
        "pending": frozenset(),
        "printed": frozenset({8}),
        "seen": frozenset(),
        "lost": frozenset({9}),
    }
    counts = count_sets((1, 20), frozenset({1, 2, 5}), by_state)
    assert counts.free == 20 - 3 - 1 - 1  # 1, 2, 5 assigned, 8 printed, 9 lost
    assert counts.gaps == 4  # 3, 4, 6, 7: everything above 9 is the open tail
    assert count_sets((1, 20), frozenset(), {"lost": frozenset()}).gaps == 0
    assert count_sets((1, 20), None, by_state).gaps is None  # not read, not known


def test_highest_taken_ignores_numbers_outside_the_range() -> None:
    assert highest_taken((10, 20), {5, 12, 15, 99}) == 15
    assert highest_taken((10, 20), {5, 99}) is None


def test_without_the_assigned_set_the_counts_that_need_it_are_unknown() -> None:
    by_state = {
        "pending": frozenset(),
        "printed": frozenset({5}),
        "seen": frozenset(),
        "lost": frozenset({6, 7}),
    }
    counts = count_sets((1, 10), None, by_state)
    assert (counts.assigned, counts.free) == (None, None)
    assert (counts.printed, counts.lost) == (1, 2)


# ------------------------------------------------------------------- the database functions
@pytest_asyncio.fixture
async def session(async_session_factory: Factory) -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as s:
        yield s


async def _put(
    session: AsyncSession,
    series_id: UUID,
    number: int,
    state: str,
    *,
    connection: str = "default",
    age: timedelta = timedelta(0),
    sheet_code: str | None = None,
    cell_no: int | None = None,
    sheet_id: UUID | None = None,
) -> None:
    session.add(
        AsnReservation(
            connection_id=connection,
            number=number,
            series_id=series_id,
            state=state,
            sheet_id=sheet_id,
            sheet_code=sheet_code,
            cell_no=cell_no,
            state_changed_at=NOW - age,
        )
    )
    await session.commit()


async def _states(session: AsyncSession) -> dict[tuple[str, int], str]:
    rows = (await session.execute(select(AsnReservation))).scalars().all()
    return {(r.connection_id, r.number): r.state for r in rows}


async def test_reconcile_seen_closes_a_printed_number_that_paperless_has(
    session: AsyncSession,
) -> None:
    series_id = await seed_series(session)
    await _put(session, series_id, 10, "printed")
    await _put(session, series_id, 11, "printed")
    assert await reconcile_seen(session, "default", frozenset({10, 99})) == 1
    assert (await _states(session))[("default", 10)] == "seen"
    assert (await _states(session))[("default", 11)] == "printed"


async def test_reconcile_seen_is_idempotent(session: AsyncSession) -> None:
    series_id = await seed_series(session)
    await _put(session, series_id, 10, "printed")
    assert await reconcile_seen(session, "default", frozenset({10})) == 1
    row = (await session.execute(select(AsnReservation))).scalars().one()
    changed = row.state_changed_at
    assert await reconcile_seen(session, "default", frozenset({10})) == 0
    await session.refresh(row)
    assert (row.state, row.state_changed_at) == ("seen", changed)  # nothing was written again


async def test_reconcile_seen_changes_nothing_but_a_printed_row(session: AsyncSession) -> None:
    series_id = await seed_series(session)
    for number, state in enumerate(("pending", "lost", "released", "seen"), start=20):
        await _put(session, series_id, number, state)
    everything = frozenset(range(20, 24))
    assert await reconcile_seen(session, "default", everything) == 0
    assert set((await _states(session)).values()) == {"pending", "lost", "released", "seen"}


async def test_reconcile_seen_stays_inside_its_connection(session: AsyncSession) -> None:
    mine = await seed_series(session, "default")
    other = await seed_series(session, "archive")
    await _put(session, mine, 10, "printed")
    await _put(session, other, 10, "printed", connection="archive")
    assert await reconcile_seen(session, "default", frozenset({10})) == 1
    assert await _states(session) == {("default", 10): "seen", ("archive", 10): "printed"}


async def test_reconcile_seen_with_nothing_to_close_takes_no_write_lock(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    series_id = await seed_series(session)
    await _put(session, series_id, 10, "printed")
    import app.asn.service as module

    def boom(_session: AsyncSession) -> None:
        raise AssertionError("the write lock was taken for nothing")

    monkeypatch.setattr(module, "write_transaction", boom)
    assert await reconcile_seen(session, "default", frozenset({77})) == 0
    assert await reconcile_seen(session, "default", frozenset()) == 0


async def test_held_by_state_groups_the_rows_of_one_connection_inside_the_range(
    session: AsyncSession,
) -> None:
    series_id = await seed_series(session)
    for number, state in (
        (5, "pending"),
        (6, "printed"),
        (7, "seen"),
        (8, "lost"),
        (9, "released"),
    ):
        await _put(session, series_id, number, state)
    await _put(session, series_id, 500_000, "printed")  # outside the range asked for
    got = await held_by_state(session, "default", (1, 100))
    assert got == {
        "pending": frozenset({5}),
        "printed": frozenset({6}),
        "seen": frozenset({7}),
        "lost": frozenset({8}),
    }  # a released row is free again and is not held


# ------------------------------------------------------------------------- the stale list
async def test_stale_list_shows_sheet_and_cell_once_the_days_have_passed(
    session: AsyncSession,
) -> None:
    series_id = await seed_series(session)
    sheet_id = uuid4()
    await _put(
        session,
        series_id,
        31,
        "printed",
        age=timedelta(days=40, hours=3),
        sheet_code="L4731REV-0007",
        cell_no=12,
        sheet_id=sheet_id,
    )
    await _put(
        session, series_id, 32, "printed", age=timedelta(days=30), sheet_code="X-1", cell_no=2
    )
    await _put(
        session, series_id, 33, "printed", age=timedelta(days=29, hours=23)
    )  # one hour short
    rows, total = await stale_numbers(session, "default", (1, 1000), 30, now=NOW)
    assert total == 2
    assert [(r.number, r.sheet_code, r.cell, r.days) for r in rows] == [
        (31, "L4731REV-0007", 12, 40),
        (32, "X-1", 2, 30),
    ]  # oldest first


async def test_stale_list_names_a_purged_sheet_from_the_row(session: AsyncSession) -> None:
    series_id = await seed_series(session)
    await _put(
        session,
        series_id,
        31,
        "printed",
        age=timedelta(days=45),
        sheet_code="L4731REV-0009",
        cell_no=5,
        sheet_id=None,
    )
    rows, _total = await stale_numbers(session, "default", (1, 1000), 30, now=NOW)
    assert (rows[0].sheet_code, rows[0].cell) == ("L4731REV-0009", 5)  # the sheet row is gone


async def test_stale_list_holds_printed_numbers_only(session: AsyncSession) -> None:
    series_id = await seed_series(session)
    for number, state in enumerate(("pending", "seen", "lost", "released"), start=40):
        await _put(session, series_id, number, state, age=timedelta(days=90))
    assert await stale_numbers(session, "default", (1, 1000), 30, now=NOW) == ([], 0)


async def test_stale_list_is_bounded_and_says_how_many_there_are(session: AsyncSession) -> None:
    series_id = await seed_series(session)
    for number in range(1, STALE_LIST_MAX + 6):
        session.add(
            AsnReservation(
                connection_id="default",
                number=number,
                series_id=series_id,
                state="printed",
                state_changed_at=NOW - timedelta(days=60),
            )
        )
    await session.commit()
    rows, total = await stale_numbers(session, "default", (1, 100_000), 30, now=NOW)
    assert (len(rows), total) == (STALE_LIST_MAX, STALE_LIST_MAX + 5)


async def test_stale_list_is_per_connection_and_per_range(session: AsyncSession) -> None:
    mine = await seed_series(session, "default")
    other = await seed_series(session, "archive")
    await _put(session, mine, 10, "printed", age=timedelta(days=60))
    await _put(session, mine, 5000, "printed", age=timedelta(days=60))  # outside the range
    await _put(session, other, 11, "printed", connection="archive", age=timedelta(days=60))
    rows, total = await stale_numbers(session, "default", (1, 100), 30, now=NOW)
    assert ([r.number for r in rows], total) == ([10], 1)
