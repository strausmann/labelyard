# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The four number sets and the two ways to pick from them (spec 10.2, 10.5, 10.7, 14).

The picking functions are pure and read only what their mode needs. The one asynchronous reader,
``held_numbers``, gets its rows from ``asn_reservations``; the same integer in two connections is
two rows, in one connection a second row for it is refused by the primary key.
"""

from __future__ import annotations

import inspect
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

import app.models  # noqa: F401  (registers every table)
import pytest
import pytest_asyncio
from app.asn.numbers import (
    MAX_COUNT,
    MAX_RANGE_END,
    SeriesExhaustedError,
    held_numbers,
    pick_continue,
    pick_fill_gaps,
)
from app.asn.text import MAX_NUMBER
from app.models.asn import AsnReservation, AsnSeries
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
RANGE = (1, 10_000)


def _paperless_1_to_100_except_7_and_12() -> frozenset[int]:
    return frozenset(set(range(1, 101)) - {7, 12})


def _printed_101_to_140() -> frozenset[int]:
    return frozenset(range(101, 141))


# ----------------------------------------------------------------------------- the two modes
def test_fill_gaps_prints_7_12_then_141() -> None:
    picked = pick_fill_gaps(_paperless_1_to_100_except_7_and_12(), _printed_101_to_140(), RANGE, 5)
    assert picked == [7, 12, 141, 142, 143]


def test_continue_starts_at_141() -> None:
    picked = pick_continue(100, _printed_101_to_140(), RANGE, 3)
    assert picked == [141, 142, 143]


def test_continue_uses_highest_within_range_only() -> None:
    rng = (1000, 1999)
    # a held number above and one below the range, and a Paperless highest inside it
    assert pick_continue(1500, frozenset({5, 1200, 2500}), rng, 2) == [1501, 1502]
    # nothing inside the range: the series starts at range_from, whatever lies outside it
    assert pick_continue(None, frozenset({5, 2500}), rng, 2) == [1000, 1001]
    assert pick_continue(400, frozenset(), rng, 2) == [1000, 1001]


def test_continue_takes_the_higher_of_paperless_and_held_inside_the_range() -> None:
    assert pick_continue(120, frozenset({130, 125}), RANGE, 2) == [131, 132]
    assert pick_continue(140, frozenset({130}), RANGE, 2) == [141, 142]


def test_continue_needs_only_the_highest_assigned_number() -> None:
    # The function takes one integer (or None), never the assigned set (spec 10.5, 10.2).
    params = inspect.signature(pick_continue).parameters
    assert list(params) == ["highest_assigned", "held", "rng", "count"]
    with pytest.raises(TypeError, match="highest_assigned"):
        pick_continue(frozenset(range(1, 101)), frozenset(), RANGE, 1)  # type: ignore[arg-type]


def test_free_numbers_only_inside_series_range() -> None:
    rng = (100, 110)
    assert pick_fill_gaps(frozenset({105}), frozenset(), rng, 3) == [100, 101, 102]
    # numbers below, above and non-positive are no one's business inside this range
    outside = frozenset({-5, 0, 3, 99, 111, 99_999})
    picked = pick_fill_gaps(outside, frozenset(), rng, 11)
    assert picked == list(range(100, 111))
    assert all(rng[0] <= n <= rng[1] for n in picked)


def test_free_numbers_skip_assigned_and_held_alike() -> None:
    assert pick_fill_gaps(frozenset({1, 2}), frozenset({4}), (1, 10), 4) == [3, 5, 6, 7]


def test_used_up_range_raises_series_exhausted_before_any_reserve() -> None:
    full = frozenset(range(1, 11))
    with pytest.raises(SeriesExhaustedError):
        pick_fill_gaps(full, frozenset(), (1, 10), 1)
    with pytest.raises(SeriesExhaustedError):
        pick_continue(10, frozenset(), (1, 10), 1)


def test_a_range_with_fewer_free_numbers_than_asked_gives_none_of_them() -> None:
    # all or nothing: nothing is returned, so nothing can be reserved
    with pytest.raises(SeriesExhaustedError) as fill:
        pick_fill_gaps(frozenset({1, 2, 3}), frozenset(), (1, 10), 8)
    assert (fill.value.requested, fill.value.available) == (8, 7)
    with pytest.raises(SeriesExhaustedError) as cont:
        pick_continue(8, frozenset(), (1, 10), 3)
    assert (cont.value.requested, cont.value.available) == (3, 2)
    assert str(cont.value) == "This series has no free numbers left"


def test_the_last_free_numbers_of_a_range_are_picked() -> None:
    assert pick_fill_gaps(frozenset(range(1, 8)), frozenset(), (1, 10), 3) == [8, 9, 10]
    assert pick_continue(7, frozenset(), (1, 10), 3) == [8, 9, 10]


def test_assigned_number_outside_every_series_still_blocks_its_integer() -> None:
    # 150 lies in no series of the connection (A: 1-100, B: 200-300) but is assigned in Paperless:
    # a series that does cover 150 must not hand it out.
    assigned = frozenset({150})
    assert pick_fill_gaps(assigned, frozenset(set(range(100, 150))), (100, 200), 2) == [151, 152]
    assert pick_continue(150, frozenset(), (100, 200), 2) == [151, 152]


def test_lost_number_never_free_and_counts_for_highest() -> None:
    # a lost number is in ``held``: fill-gaps skips it, continue starts above it
    lost = frozenset({50})
    assert 50 not in pick_fill_gaps(frozenset(range(1, 50)), lost, (1, 100), 3)
    assert pick_continue(10, lost, (1, 100), 2) == [51, 52]


# --------------------------------------------------------------------------- bounds and input
def test_count_zero_is_an_empty_pick_not_an_exhausted_series() -> None:
    assert pick_fill_gaps(frozenset(range(1, 11)), frozenset(), (1, 10), 0) == []
    assert pick_continue(10, frozenset(), (1, 10), 0) == []


@pytest.mark.parametrize("count", [-1, -50])
def test_a_negative_count_is_refused(count: int) -> None:
    with pytest.raises(ValueError, match="count"):
        pick_fill_gaps(frozenset(), frozenset(), RANGE, count)
    with pytest.raises(ValueError, match="count"):
        pick_continue(None, frozenset(), RANGE, count)


def test_a_count_above_the_bound_is_refused_before_anything_is_built() -> None:
    with pytest.raises(ValueError, match="count"):
        pick_fill_gaps(frozenset(), frozenset(), (1, MAX_RANGE_END), MAX_COUNT + 1)
    with pytest.raises(ValueError, match="count"):
        pick_continue(None, frozenset(), (1, MAX_RANGE_END), MAX_COUNT + 1)


@pytest.mark.parametrize("rng", [(0, 10), (-5, 10), (10, 9), (1, MAX_RANGE_END + 1)])
def test_a_range_outside_one_to_the_ceiling_or_reversed_is_refused(rng: tuple[int, int]) -> None:
    with pytest.raises(ValueError, match="range"):
        pick_fill_gaps(frozenset(), frozenset(), rng, 1)
    with pytest.raises(ValueError, match="range"):
        pick_continue(None, frozenset(), rng, 1)


def test_the_range_ceiling_is_the_paperless_maximum() -> None:
    # One number space: a range the picks accept is a range whose numbers a label can carry.
    assert MAX_RANGE_END == MAX_NUMBER == 4_294_967_295
    assert pick_continue(None, frozenset(), (MAX_NUMBER - 1, MAX_NUMBER), 2) == [
        MAX_NUMBER - 1,
        MAX_NUMBER,
    ]
    with pytest.raises(ValueError, match="range"):
        pick_fill_gaps(frozenset(), frozenset(), (1, 10**10), 1)  # the old, wrong ceiling


def test_a_huge_range_with_few_held_numbers_builds_nothing_big() -> None:
    # Four billion numbers: a full set or list would not fit in memory (the test would die).
    top = MAX_RANGE_END
    rng = (1, top)
    assigned = frozenset(range(1, 1000))
    assert pick_fill_gaps(assigned, frozenset({1000, top}), rng, 3) == [1001, 1002, 1003]
    assert pick_continue(5, frozenset({top - 3}), rng, 2) == [top - 2, top - 1]
    with pytest.raises(SeriesExhaustedError) as err:
        pick_continue(None, frozenset({top}), rng, 1)
    assert err.value.available == 0


def test_the_available_count_is_arithmetic_not_a_walk() -> None:
    with pytest.raises(SeriesExhaustedError) as err:
        pick_fill_gaps(frozenset({7, 8}), frozenset({9}), (5, 10), 4)
    assert err.value.available == 3
    big = (1, MAX_RANGE_END)
    taken = frozenset(range(1, 11))
    picked = pick_fill_gaps(taken, frozenset(), big, 2)
    assert picked == [11, 12]
    with pytest.raises(SeriesExhaustedError) as huge:
        pick_continue(MAX_RANGE_END - 1, frozenset(), big, 5)
    assert huge.value.available == 1


def test_a_highest_above_the_range_is_a_caller_bug_not_a_restart_at_the_beginning() -> None:
    # The Paperless highest is read for the series' range only (Task 22 ``within``). A value above
    # the range means the caller passed the global highest: continuing from ``range_from`` would
    # hand out numbers of an exhausted series again. Below the range it is ignored, as specified.
    with pytest.raises(ValueError, match="highest_assigned"):
        pick_continue(2000, frozenset(), (1000, 1999), 2)
    assert pick_continue(999, frozenset(), (1000, 1999), 2) == [1000, 1001]
    assert pick_continue(1999, frozenset(), (1000, 1999), 0) == []  # the top of the range itself


def test_an_exhausted_series_says_in_which_mode_it_ran_out() -> None:
    # In ``continue`` a gap below the top may still be free: the caller maps the mode (Task 27/28).
    with pytest.raises(SeriesExhaustedError) as fill:
        pick_fill_gaps(frozenset(range(1, 11)), frozenset(), (1, 10), 1)
    with pytest.raises(SeriesExhaustedError) as cont:
        pick_continue(10, frozenset(), (1, 10), 1)
    assert (fill.value.mode, cont.value.mode) == ("fill_gaps", "continue")
    # exhausted for continue, though fill gaps would still find a free number below the top
    assert pick_fill_gaps(frozenset({1, 2, 10}), frozenset(), (1, 10), 1) == [3]
    with pytest.raises(SeriesExhaustedError) as top:
        pick_continue(10, frozenset(), (1, 10), 1)
    assert top.value.mode == "continue"


def test_a_picked_list_is_ascending_and_free_of_duplicates() -> None:
    picked = pick_fill_gaps(frozenset({3, 9}), frozenset({9, 4}), (1, 20), 10)
    assert picked == sorted(set(picked)) and len(picked) == 10


# ------------------------------------------------------------------------------ held_numbers
@pytest_asyncio.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _series(
    s: AsyncSession, connection: str, lo: int = 1, hi: int = 10_000, marker: str = ""
) -> UUID:
    row = AsnSeries(
        connection_id=connection, name="s", marker=marker, range_from=lo, range_to=hi, padding=5
    )
    s.add(row)
    await s.flush()
    return row.id


def _reservation(connection: str, series: UUID, number: int, state: str) -> AsnReservation:
    return AsnReservation(
        connection_id=connection,
        number=number,
        series_id=series,
        state=state,
        created_at=NOW,
        state_changed_at=NOW,
    )


async def test_held_numbers_are_pending_printed_seen_and_lost(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as s:
        series = await _series(s, "default")
        for number, state in enumerate(
            ("pending", "printed", "seen", "lost", "released"), start=11
        ):
            s.add(_reservation("default", series, number, state))
        await s.commit()
        held = await held_numbers(s, "default", (1, 10_000))
    assert held == frozenset({11, 12, 13, 14})  # 15 is released


async def test_a_released_number_is_free_again(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as s:
        series = await _series(s, "default")
        s.add(_reservation("default", series, 3, "released"))
        s.add(_reservation("default", series, 4, "printed"))
        await s.commit()
        held = await held_numbers(s, "default", (1, 10))
    assert pick_fill_gaps(frozenset({1, 2}), held, (1, 10), 2) == [3, 5]


async def test_seen_reservation_counts_as_held(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    # The document of a ``seen`` number may be deleted in Paperless later: it is no longer in the
    # assigned set, and the number still must not be picked.
    async with factory() as s:
        series = await _series(s, "default")
        s.add(_reservation("default", series, 5, "seen"))
        await s.commit()
        held = await held_numbers(s, "default", (1, 10))
    assert 5 not in pick_fill_gaps(frozenset(), held, (1, 10), 9)


async def test_held_numbers_only_inside_the_range(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as s:
        series = await _series(s, "default")
        for number in (5, 100, 150, 200, 201, 9_999):
            s.add(_reservation("default", series, number, "printed"))
        await s.commit()
        held = await held_numbers(s, "default", (100, 200))
    assert held == frozenset({100, 150, 200})


async def test_held_numbers_of_a_huge_range_are_the_few_rows(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as s:
        series = await _series(s, "default", 1, MAX_RANGE_END)
        s.add(_reservation("default", series, 7, "printed"))
        s.add(_reservation("default", series, 4_000_000_000, "lost"))
        await s.commit()
        held = await held_numbers(s, "default", (1, MAX_RANGE_END))
    assert held == frozenset({7, 4_000_000_000})


async def test_uniqueness_is_per_connection_by_integer(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as s:
        a = await _series(s, "default")
        b = await _series(s, "archive")
        s.add(_reservation("default", a, 5, "printed"))
        s.add(_reservation("archive", b, 5, "pending"))  # the same integer, another connection
        await s.commit()
        assert await held_numbers(s, "default", (1, 10)) == frozenset({5})
        assert await held_numbers(s, "archive", (1, 10)) == frozenset({5})
        assert await held_numbers(s, "elsewhere", (1, 10)) == frozenset()

        s.add(_reservation("default", a, 5, "pending"))  # twice in one connection
        with pytest.raises(IntegrityError):
            await s.commit()
        await s.rollback()

        other = await _series(s, "default", 1, 10_000, "PRV")
        s.add(_reservation("default", other, 5, "pending"))  # ... also from another series
        with pytest.raises(IntegrityError):
            await s.commit()
        await s.rollback()


async def test_the_same_integer_in_two_series_of_one_connection_is_refused(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    # One row per (connection, number): the series is a property of the row, not part of its key.
    async with factory() as s:
        one = await _series(s, "default", 1, 100, "GEM")
        two = await _series(s, "default", 101, 200, "PRV")
        s.add(_reservation("default", one, 5, "printed"))
        s.add(_reservation("default", two, 5, "printed"))
        with pytest.raises(IntegrityError):
            await s.commit()
        await s.rollback()


async def test_prefix_and_marker_change_keep_reservations(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    # This test documents the rule, it does not guard it: ``held_numbers`` reads no series or
    # connection data, so nothing here could fail. The guards are the key tests above
    # (``test_uniqueness_is_per_connection_by_integer`` and the two-series test): the primary key
    # holds no prefix or marker, so a change of either has nothing to rewrite (spec 10.2, 10.7).
    async with factory() as s:
        series = await _series(s, "default", 1, 100, "GEM")
        s.add(_reservation("default", series, 7, "printed"))
        await s.commit()
        before = await held_numbers(s, "default", (1, 100))

        row = await s.get(AsnSeries, series)
        assert row is not None
        row.marker = "PRV"
        await s.commit()
        after = await held_numbers(s, "default", (1, 100))
    assert before == after == frozenset({7})
