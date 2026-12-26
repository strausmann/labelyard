# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The settlement of ASN reservations as a function (1.9.0 P4, #151, spec 10.2, Task 26).

``settle_asn_reservations`` is given the cells a caller settled and the cause. These tests give
it cells directly, so the table of the module docstring is read off the function, not off a path:
every combination of reservation state, cell outcome and cause. The paths that call it are in
``tests/unit/sheets/test_asn_outcome.py``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from itertools import product
from typing import Any, get_args
from uuid import uuid4

import pytest
import pytest_asyncio
from app.asn.settle import (
    Action,
    CellOutcome,
    SettleCause,
    SettledCell,
    action_for,
    settle_asn_reservations,
)
from app.models.asn import ASN_RESERVATION_STATES
from app.sheets import type_service as ts
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.helpers.asn import reservation_states, seed_asn_job
from tests.unit.sheets.test_reservation import G48, KEY, _fields

Factory = async_sessionmaker[AsyncSession]

CAUSES: tuple[SettleCause, ...] = get_args(SettleCause)
OUTCOMES: tuple[CellOutcome, ...] = get_args(CellOutcome)


@pytest_asyncio.fixture
async def session(async_session_factory: Factory) -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as s:
        await ts.create_type(s, _fields(), G48, actor="tester")
        yield s


# ---------------------------------------------------------------------------- the table


@pytest.mark.parametrize(("outcome", "cause"), list(product(OUTCOMES, CAUSES)))
def test_only_a_pending_reservation_ever_changes(outcome: CellOutcome, cause: SettleCause) -> None:
    for state in ASN_RESERVATION_STATES:
        if state != "pending":
            assert action_for(state, outcome, cause) == "keep", (state, outcome, cause)


@pytest.mark.parametrize("cause", CAUSES)
@pytest.mark.parametrize("outcome", ["used", "unconfirmed"])
def test_a_cell_that_may_carry_a_label_makes_its_pending_number_printed(
    outcome: CellOutcome, cause: SettleCause
) -> None:
    assert action_for("pending", outcome, cause) == "printed"


@pytest.mark.parametrize(
    ("cause", "expected"),
    [
        ("job_outcome", "delete"),  # the job certainly printed nothing
        ("queue_rejected", "delete"),  # the queue never got the job
        ("hand_resolve", "printed"),  # a person's word is not a proof
        ("sheet_discarded", "printed"),
    ],
)
def test_a_freed_cell_frees_its_number_only_when_nothing_was_printed(
    cause: SettleCause, expected: Action
) -> None:
    assert action_for("pending", "free", cause) == expected


# ---------------------------------------------------------------------------- the function


async def _cell(job: Any, cell_no: int, outcome: CellOutcome) -> SettledCell:
    return SettledCell(job.sheet_id, cell_no, job.job_id, outcome)


async def test_settle_cause_distinguishes_hand_resolve_from_never_started_job(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """The same cell outcome ``free``, two causes, opposite results."""
    never_started = await seed_asn_job(session, KEY, numbers=[11])
    resolved = await seed_asn_job(session, KEY, numbers=[12])

    await settle_asn_reservations(session, [await _cell(never_started, 1, "free")], "job_outcome")
    await settle_asn_reservations(session, [await _cell(resolved, 1, "free")], "hand_resolve")
    await session.commit()

    assert await reservation_states(async_session_factory) == {12: "printed"}


async def test_the_same_call_twice_changes_nothing(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await seed_asn_job(session, KEY, numbers=[21, 22])
    changes = [await _cell(job, 1, "used"), await _cell(job, 2, "unconfirmed")]

    await settle_asn_reservations(session, changes, "job_outcome")
    await settle_asn_reservations(session, changes, "job_outcome")
    await session.commit()

    assert await reservation_states(async_session_factory) == {21: "printed", 22: "printed"}


async def test_a_second_free_settlement_finds_nothing_and_changes_nothing(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await seed_asn_job(session, KEY, numbers=[31])
    other = await seed_asn_job(session, KEY, numbers=[32])
    freed = [await _cell(job, 1, "free")]

    await settle_asn_reservations(session, freed, "queue_rejected")
    await settle_asn_reservations(session, freed, "queue_rejected")
    await session.commit()

    assert await reservation_states(async_session_factory) == {32: "pending"}
    assert other.numbers == [32]


@pytest.mark.parametrize("state", ["printed", "seen", "lost", "released"])
@pytest.mark.parametrize("cause", CAUSES)
@pytest.mark.parametrize("outcome", OUTCOMES)
async def test_a_reservation_that_is_not_pending_is_left_as_it_is(
    session: AsyncSession,
    async_session_factory: Factory,
    state: str,
    cause: SettleCause,
    outcome: CellOutcome,
) -> None:
    from app.models.asn import AsnReservation

    job = await seed_asn_job(session, KEY, numbers=[41])
    row = await session.get(AsnReservation, ("default", 41))
    assert row is not None
    row.state = state
    await session.commit()

    await settle_asn_reservations(session, [await _cell(job, 1, outcome)], cause)
    await session.commit()

    assert await reservation_states(async_session_factory) == {41: state}


async def test_an_empty_settlement_issues_no_query(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    from sqlalchemy import event

    statements: list[str] = []
    engine = async_session_factory.kw["bind"].sync_engine

    def record(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        await settle_asn_reservations(session, [], "job_outcome")
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert statements == []


async def test_a_mixed_outcome_of_one_job_reads_an_orphan_as_may_have_printed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """A reservation of the job whose cell is not among the changes follows the job; when the
    job's cells disagree, it is read as "may have printed", never freed."""
    job = await seed_asn_job(session, KEY, numbers=[51, 52, 53])
    changes = [await _cell(job, 1, "used"), await _cell(job, 2, "free")]  # cell 3 has no change

    await settle_asn_reservations(session, changes, "job_outcome")
    await session.commit()

    assert await reservation_states(async_session_factory) == {51: "printed", 53: "printed"}


async def test_a_job_without_a_matching_reservation_is_no_error(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    stranger = SettledCell(uuid4(), 9, uuid4(), "used")

    await settle_asn_reservations(session, [stranger], "job_outcome")

    assert await reservation_states(async_session_factory) == {}


async def test_a_cell_without_a_job_never_settles_a_pending_row_of_a_job(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """A missing job id is not a wildcard for a ``pending`` row: that row belongs to a job whose
    own outcome settles it (the unsafe direction: a number a label may sit on is never decided by
    a cell that names no job)."""
    job = await seed_asn_job(session, KEY, numbers=[61])
    jobless = SettledCell(job.sheet_id, 1, None, "free")

    await settle_asn_reservations(session, [jobless], "job_outcome")
    await session.commit()

    assert await reservation_states(async_session_factory) == {61: "pending"}


async def test_the_rows_are_paired_with_the_cells_by_address_not_by_scanning_every_row(
    session: AsyncSession, async_session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pairing runs under the sheet write lock: cells times rows comparisons would take tens
    of seconds after a long outage (50 sheets of 188 ASN cells)."""
    import app.asn.settle as settle_module

    cells = 40
    job = await seed_asn_job(session, KEY, numbers=list(range(1001, 1001 + cells)))
    changes = [await _cell(job, n, "used") for n in range(1, cells + 1)]
    comparisons = 0
    real = settle_module._belongs_to

    def counting(row: Any, cell: Any) -> bool:
        nonlocal comparisons
        comparisons += 1
        return real(row, cell)

    monkeypatch.setattr(settle_module, "_belongs_to", counting)

    await settle_asn_reservations(session, changes, "job_outcome")
    await session.commit()

    assert comparisons <= 2 * cells, comparisons  # a scan of every row would be cells * cells
    assert set((await reservation_states(async_session_factory)).values()) == {"printed"}
