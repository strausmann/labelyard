# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""ASN reservations follow every settlement of the cells (1.9.0 P4, #151, spec 10.2, Task 26).

One test per path that settles a cell: the outcome handler, both sweeps, the admin's release, the
release after a failed queue submission, a person resolving cells, discarding and purging a sheet.
Each seeds an ASN page job (``tests/helpers/asn.py``), runs the real code and reads both tables
back. The rule under test: a number that may have been printed is never freed by a settlement, a
number that certainly was not printed does not stay blocked.
"""

from __future__ import annotations

import inspect
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import app.asn.settle as settle_module
import pytest
import pytest_asyncio
from app.asn.numbers import held_numbers
from app.models.asn import AsnReservation
from app.models.sheet import Sheet, SheetCell
from app.sheets import outcome as outcome_module
from app.sheets import reservation
from app.sheets import sheet_service as ss
from app.sheets import type_service as ts
from app.sheets.outcome import (
    SheetCellsOutcome,
    release_job_cells,
    sweep_orphan_reservations,
    sweep_reservations,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

from tests.helpers.asn import (
    CONNECTION,
    RANGE,
    SeededAsnJob,
    cell_states,
    mark_seen,
    reservation_rows,
    reservation_states,
    seed_asn_job,
    tagged_sheet,
)
from tests.unit.sheets.test_release_cells import FakeQueue
from tests.unit.sheets.test_reservation import G48, KEY, _fields

Factory = async_sessionmaker[AsyncSession]


@pytest_asyncio.fixture
async def session(async_session_factory: Factory) -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as s:
        await ts.create_type(s, _fields(), G48, actor="tester")
        yield s


def _handler(factory: Factory) -> SheetCellsOutcome:
    return SheetCellsOutcome(factory, None)


# ---------------------------------------------------------------------------- the job ends


async def test_outcome_apply_completed_sets_printed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await seed_asn_job(session, KEY)

    await _handler(async_session_factory).on_completed(job.job_id)

    assert await cell_states(async_session_factory, job.sheet_id) == {1: "used", 2: "used"}
    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}


async def test_outcome_apply_unconfirmed_keeps_printed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await seed_asn_job(session, KEY)

    await _handler(async_session_factory).on_unknown(job.job_id)

    assert await cell_states(async_session_factory, job.sheet_id) == {
        1: "unconfirmed",
        2: "unconfirmed",
    }
    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}


async def test_outcome_apply_failed_before_start_deletes_pending(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await seed_asn_job(session, KEY)

    await _handler(async_session_factory).on_ended(
        job.job_id, state="failed", started=False, error_code="ipp_aborted"
    )

    assert await cell_states(async_session_factory) == {}
    assert await reservation_states(async_session_factory) == {}
    assert await held_numbers(session, CONNECTION, RANGE) == frozenset()  # the numbers are free


@pytest.mark.parametrize(
    ("state", "started", "code", "kept"),
    [
        ("cancelled", False, "cancelled", False),  # cancelled before the printer got it
        ("cancelled", True, "cancelled", True),  # cancelled after it started at the printer
        ("failed", True, "ipp_aborted", True),  # started, then the printer refused
        ("failed", False, "interrupted", True),  # the backstop: it may have printed (C4)
    ],
)
async def test_an_ended_job_keeps_its_numbers_only_when_it_may_have_printed(
    session: AsyncSession,
    async_session_factory: Factory,
    state: Any,
    started: bool,
    code: str,
    kept: bool,
) -> None:
    job = await seed_asn_job(session, KEY)

    await _handler(async_session_factory).on_ended(
        job.job_id, state=state, started=started, error_code=code
    )

    expected = {101: "printed", 102: "printed"} if kept else {}
    assert await reservation_states(async_session_factory) == expected
    assert set((await cell_states(async_session_factory)).values()) == (
        {"unconfirmed"} if kept else set()
    )


async def test_the_handler_called_twice_changes_nothing(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await seed_asn_job(session, KEY)
    handler = _handler(async_session_factory)

    await handler.on_completed(job.job_id)
    await mark_seen(async_session_factory, 101)  # Paperless has shown the first number meanwhile
    await handler.on_completed(job.job_id)
    await handler.on_ended(job.job_id, state="failed", started=False, error_code="late")

    assert await reservation_states(async_session_factory) == {101: "seen", 102: "printed"}
    assert await cell_states(async_session_factory) == {1: "used", 2: "used"}


async def test_a_seen_reservation_is_not_set_back_to_printed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """The numbers read of Task 27 closes a printed number as ``seen`` while the cell is still
    ``reserved`` (the read can come before the job ends): the settlement keeps ``seen``."""
    job = await seed_asn_job(session, KEY)
    await mark_seen(async_session_factory, 101)

    await _handler(async_session_factory).on_completed(job.job_id)

    assert await reservation_states(async_session_factory) == {101: "seen", 102: "printed"}


# ---------------------------------------------------------------------------- the sweeps


async def _sweep_world(session: AsyncSession) -> dict[str, SeededAsnJob]:
    """One page job per situation on one tagged sheet, one number each."""
    sheet = await tagged_sheet(session, KEY)
    worlds: dict[str, dict[str, Any]] = {
        "done": {"job_state": "done"},
        "failed_clean": {
            "job_state": "failed",
            "result": {"started": False},
            "error": "ipp_aborted",
        },
        "failed_restart": {"job_state": "failed_restart"},
        "cancelled_started": {"job_state": "cancelled", "result": {"started": True}},
        "cancelled_clean": {"job_state": "cancelled", "result": {"started": False}},
        "no_row": {"job_state": None},
        "queued": {"job_state": "queued"},
    }
    seeded: dict[str, SeededAsnJob] = {}
    for cell, (name, extra) in enumerate(worlds.items(), start=1):
        seeded[name] = await seed_asn_job(
            session, KEY, numbers=[200 + cell], first_cell=cell, sheet=sheet, **extra
        )
    return seeded


_SWEEP_EXPECTED = {
    "done": "printed",
    "failed_clean": None,  # certainly not printed: the number is free
    "failed_restart": "printed",
    "cancelled_started": "printed",
    "cancelled_clean": None,
    "no_row": "printed",  # no row: retention may have purged it after it printed (T5-1)
    "queued": "pending",  # the job still decides
}


async def test_sweep_orphan_reservations_follows_the_same_mapping(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    seeded = await _sweep_world(session)

    await sweep_orphan_reservations(async_session_factory, grace=timedelta(seconds=30))

    got = await reservation_states(async_session_factory)
    assert got == {
        seeded[name].numbers[0]: state for name, state in _SWEEP_EXPECTED.items() if state
    }


async def test_sweep_reservations_unconfirmed_job_keeps_the_number(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await seed_asn_job(session, KEY, job_state="failed_restart")

    report = await sweep_reservations(async_session_factory)

    assert report.unconfirmed == 2
    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}
    assert await held_numbers(session, CONNECTION, RANGE) == frozenset({101, 102})
    assert set((await cell_states(async_session_factory, job.sheet_id)).values()) == {"unconfirmed"}


async def test_a_sweep_that_leaves_a_job_to_itself_leaves_its_reservations_pending(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    await seed_asn_job(session, KEY, job_state="done")

    await sweep_reservations(async_session_factory, keep=lambda _job: True)

    assert await reservation_states(async_session_factory) == {101: "pending", 102: "pending"}
    assert set((await cell_states(async_session_factory)).values()) == {"reserved"}


async def test_a_sweep_that_spares_jobless_cells_leaves_their_reservations_pending(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    await seed_asn_job(session, KEY, job_state=None)

    await sweep_reservations(async_session_factory, settle_jobless=False)

    assert await reservation_states(async_session_factory) == {101: "pending", 102: "pending"}


async def test_a_sweep_settles_the_reservation_of_a_cell_it_decided_and_not_of_one_it_spared(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """One job with no ``jobs`` row whose cells have different ages: the old cell is settled, the
    young one is spared (it may belong to a print in flight), and so is its reservation."""
    sheet = await tagged_sheet(session, KEY)
    old = await seed_asn_job(
        session, KEY, numbers=[601], sheet=sheet, job_state=None, age=timedelta(hours=1)
    )
    await seed_asn_job(
        session,
        KEY,
        numbers=[602],
        first_cell=2,
        sheet=sheet,
        job_state=None,
        job_id=old.job_id,
        age=timedelta(0),
    )

    await sweep_reservations(async_session_factory)

    assert await cell_states(async_session_factory) == {1: "unconfirmed", 2: "reserved"}
    assert await reservation_states(async_session_factory) == {601: "printed", 602: "pending"}


# ---------------------------------------------------------------------------- the admin's release


async def test_release_job_cells_before_start_deletes_pending(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await seed_asn_job(session, KEY, job_state="queued")

    report = await release_job_cells(
        async_session_factory, FakeQueue(), None, job.job_id, actor="admin"
    )

    assert report.freed == [1, 2]
    assert await cell_states(async_session_factory) == {}
    assert await reservation_states(async_session_factory) == {}


@pytest.mark.parametrize(
    "world",
    [
        {"job_state": "printing"},  # the queue lost it at the printer: the outcome is unknown
        {"job_state": "queued", "result": {"started": True}},  # it started before it was stored
        {"job_state": "queued", "error": "interrupted: the hub stopped"},
        {"job_state": None},  # no row: retention may have purged it after it printed
        {"job_state": "failed", "result": {"started": True}},
    ],
)
async def test_release_job_cells_after_possible_print_keeps_printed(
    session: AsyncSession, async_session_factory: Factory, world: dict[str, Any]
) -> None:
    job = await seed_asn_job(session, KEY, **world)

    report = await release_job_cells(
        async_session_factory, FakeQueue(), None, job.job_id, actor="admin"
    )

    assert report.freed == []
    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}
    assert set((await cell_states(async_session_factory)).values()) == {"unconfirmed"}


# ---------------------------------------------------------------------------- failed submission


async def test_reservation_release_after_failed_queue_submission_deletes_pending_reservations(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await seed_asn_job(session, KEY, job_state=None)

    freed = await reservation.release(session, job.job_id)

    assert freed == [1, 2]
    assert await cell_states(async_session_factory) == {}
    assert await reservation_states(async_session_factory) == {}


async def test_a_release_leaves_the_numbers_of_pages_that_were_sent(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """Pages are independent page jobs: the page that was sent follows its own outcome, the page
    that never reached the queue frees its numbers (it certainly printed nothing)."""
    sheet = await tagged_sheet(session, KEY)
    sent = await seed_asn_job(session, KEY, numbers=[301, 302], sheet=sheet, job_state="printing")
    unsent = await seed_asn_job(
        session, KEY, numbers=[303, 304], first_cell=3, sheet=sheet, job_state=None
    )
    await _handler(async_session_factory).on_completed(sent.job_id)

    await reservation.release(session, unsent.job_id)

    assert await reservation_states(async_session_factory) == {301: "printed", 302: "printed"}
    assert await cell_states(async_session_factory) == {1: "used", 2: "used"}


# ---------------------------------------------------------------------------- a person decides


async def _unconfirmed(session: AsyncSession, factory: Factory) -> SeededAsnJob:
    job = await seed_asn_job(session, KEY)
    await _handler(factory).on_unknown(job.job_id)
    return job


async def test_hand_resolve_to_free_keeps_the_number_printed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await _unconfirmed(session, async_session_factory)

    await ss.resolve_cells(session, job.sheet_code, [1, 2], "not_printed", actor="tester")

    assert await cell_states(async_session_factory) == {}  # the cells are free again
    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}
    assert await held_numbers(session, CONNECTION, RANGE) == frozenset({101, 102})


async def test_hand_resolve_to_printed_keeps_the_number_printed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await _unconfirmed(session, async_session_factory)

    await ss.resolve_cells(session, job.sheet_code, [1], "printed", actor="tester")

    assert await cell_states(async_session_factory) == {1: "used", 2: "unconfirmed"}
    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}


@pytest.mark.parametrize("outcome", ["printed", "not_printed"])
async def test_resolve_all_cells_keeps_numbers_printed(
    session: AsyncSession, async_session_factory: Factory, outcome: Any
) -> None:
    job = await _unconfirmed(session, async_session_factory)

    await ss.resolve_all_cells(session, job.sheet_code, outcome, expected_count=2, actor="tester")

    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}


async def _stray_pending(factory: Factory, number: int = 101) -> None:
    """A reservation still ``pending`` beside a settled cell: what an older version left behind.
    Only the hook of the hand resolve can turn it into ``printed``: after ``on_unknown`` the
    reservations are ``printed`` already, so a correct hook changes nothing else."""
    async with factory() as s:
        row = await s.get(AsnReservation, (CONNECTION, number))
        assert row is not None
        row.state = "pending"
        await s.commit()


@pytest.mark.parametrize("outcome", ["printed", "not_printed"])
async def test_a_hand_resolve_settles_a_stray_pending_reservation(
    session: AsyncSession, async_session_factory: Factory, outcome: Any
) -> None:
    """Removing the hook from ``_settle_unconfirmed`` leaves the stray row ``pending``."""
    job = await _unconfirmed(session, async_session_factory)
    await _stray_pending(async_session_factory)

    await ss.resolve_cells(session, job.sheet_code, [1, 2], outcome, actor="tester")

    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}


@pytest.mark.parametrize("outcome", ["printed", "not_printed"])
async def test_resolve_all_cells_settles_a_stray_pending_reservation(
    session: AsyncSession, async_session_factory: Factory, outcome: Any
) -> None:
    job = await _unconfirmed(session, async_session_factory)
    await _stray_pending(async_session_factory)

    await ss.resolve_all_cells(session, job.sheet_code, outcome, expected_count=2, actor="tester")

    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}


async def test_discard_sheet_keeps_all_its_numbers_printed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await _unconfirmed(session, async_session_factory)

    await ss.discard_sheet(session, job.sheet_code, actor="tester")

    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}
    (row,) = [r for r in await reservation_rows(async_session_factory) if r.number == 101]
    assert (row.sheet_id, row.sheet_code, row.cell_no) == (job.sheet_id, job.sheet_code, 1)


async def test_a_stray_pending_reservation_becomes_printed_when_its_sheet_is_discarded(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """A reservation still ``pending`` beside a settled cell is a disagreement left by an older
    version: the discard reads it as "may have printed", never as free."""
    job = await _unconfirmed(session, async_session_factory)
    async with async_session_factory() as s:
        row = await s.get(AsnReservation, (CONNECTION, 101))
        assert row is not None
        row.state = "pending"
        await s.commit()

    await ss.discard_sheet(session, job.sheet_code, actor="tester")

    assert (await reservation_states(async_session_factory))[101] == "printed"


async def _discarded_and_old(session: AsyncSession, factory: Factory) -> SeededAsnJob:
    job = await _unconfirmed(session, factory)
    await ss.discard_sheet(session, job.sheet_code, actor="tester")
    async with factory() as s:
        sheet = (await s.execute(select(Sheet).where(col(Sheet.id) == job.sheet_id))).scalar_one()
        sheet.discarded_at = datetime.now(UTC) - timedelta(days=400)
        await s.commit()
    return job


async def test_purge_of_a_discarded_sheet_keeps_reservations_and_the_stale_list_shows_the_code(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await _discarded_and_old(session, async_session_factory)

    outcome = await ss.purge_discarded(session, older_than_days=30, limit=10, dry_run=False)

    assert outcome.codes == [job.sheet_code]
    async with async_session_factory() as s:
        assert await s.get(Sheet, job.sheet_id) is None
        assert (await s.execute(select(SheetCell))).scalars().all() == []
    rows = {r.number: r for r in await reservation_rows(async_session_factory)}
    assert set(rows) == {101, 102}  # never deleted by a purge
    for number, cell in ((101, 1), (102, 2)):
        row = rows[number]
        assert (row.state, row.sheet_id) == ("printed", None)
        assert (row.sheet_code, row.cell_no) == (job.sheet_code, cell)  # what the stale list names
    assert await held_numbers(session, CONNECTION, RANGE) == frozenset({101, 102})


async def test_a_purge_fills_a_missing_sheet_code_before_the_sheet_is_gone(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await _discarded_and_old(session, async_session_factory)
    async with async_session_factory() as s:
        row = await s.get(AsnReservation, (CONNECTION, 101))
        assert row is not None
        row.sheet_code = None
        await s.commit()

    await ss.purge_discarded(session, older_than_days=30, limit=10, dry_run=False)

    rows = {r.number: r for r in await reservation_rows(async_session_factory)}
    assert rows[101].sheet_code == job.sheet_code


async def test_a_purge_reads_a_leftover_pending_number_as_printed_never_as_free(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await _discarded_and_old(session, async_session_factory)
    async with async_session_factory() as s:
        row = await s.get(AsnReservation, (CONNECTION, 101))
        assert row is not None
        row.state = "pending"
        await s.commit()

    await ss.purge_discarded(session, older_than_days=30, limit=10, dry_run=False)

    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}
    assert job.numbers == [101, 102]


async def test_a_dry_run_purge_changes_no_reservation(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await _discarded_and_old(session, async_session_factory)

    await ss.purge_discarded(session, older_than_days=30, limit=10, dry_run=True)

    rows = {r.number: r for r in await reservation_rows(async_session_factory)}
    assert rows[101].sheet_id == job.sheet_id


# ---------------------------------------------------------------------------- one transaction


async def test_an_error_after_the_reservations_rolls_the_cells_back_too(
    session: AsyncSession, async_session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reservation settlement ran, then the cell side fails before the commit: nothing of
    either table is kept."""
    job = await seed_asn_job(session, KEY)

    async def boom(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("the summary failed")

    monkeypatch.setattr(outcome_module, "_summary", boom)
    with pytest.raises(RuntimeError):
        await _handler(async_session_factory).on_completed(job.job_id)

    assert set((await cell_states(async_session_factory)).values()) == {"reserved"}
    assert await reservation_states(async_session_factory) == {101: "pending", 102: "pending"}


async def test_an_error_inside_the_reservation_settlement_rolls_the_cells_back_too(
    session: AsyncSession, async_session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = await seed_asn_job(session, KEY)
    real = settle_module.settle_asn_reservations

    async def settles_then_fails(*args: Any, **kwargs: Any) -> None:
        await real(*args, **kwargs)
        raise RuntimeError("the settlement failed halfway")

    monkeypatch.setattr(outcome_module, "settle_asn_reservations", settles_then_fails)
    with pytest.raises(RuntimeError):
        await _handler(async_session_factory).on_completed(job.job_id)

    assert set((await cell_states(async_session_factory)).values()) == {"reserved"}
    assert await reservation_states(async_session_factory) == {101: "pending", 102: "pending"}


async def test_an_error_after_the_cell_change_of_a_hand_resolve_rolls_the_reservations_back(
    session: AsyncSession, async_session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = await _unconfirmed(session, async_session_factory)
    await _stray_pending(async_session_factory)  # the settlement would change it

    real_settle = settle_module.settle_asn_reservations
    state_in_transaction: list[str] = []

    async def settles_and_looks(sess: AsyncSession, changes: Any, cause: Any) -> None:
        """What the hook did inside the transaction: it ran, and the row was ``printed`` there."""
        await real_settle(sess, changes, cause)
        row = await sess.get(AsnReservation, (CONNECTION, 101))
        assert row is not None
        state_in_transaction.append(row.state)

    monkeypatch.setattr(ss, "settle_asn_reservations", settles_and_looks)
    real_detail = ss._detail
    calls = 0

    async def fails_after_the_cells_changed(*args: Any, **kwargs: Any) -> Any:
        """The first call is the read of the sheet before the change, the second the read after."""
        nonlocal calls
        calls += 1
        if calls >= 2:
            raise RuntimeError("the detail failed")
        return await real_detail(*args, **kwargs)

    monkeypatch.setattr(ss, "_detail", fails_after_the_cells_changed)
    with pytest.raises(RuntimeError):
        await ss.resolve_cells(session, job.sheet_code, [1, 2], "not_printed", actor="tester")
    assert calls == 2  # it failed where it was meant to: after the reservations were settled
    # "ran and was rolled back", not "never ran": inside the transaction the row was printed
    assert state_in_transaction == ["printed"]

    assert await cell_states(async_session_factory) == {1: "unconfirmed", 2: "unconfirmed"}
    assert (await reservation_states(async_session_factory))[101] == "pending"


def test_a_run_prints_one_sheet_while_asn_reservations_settle_per_page_job() -> None:
    """ADR 0082 item 5: the numbers of an ASN job follow the outcome of their own page job. With
    one page per run that is the same as "partly printed keeps all its numbers" (spec 10.2). A
    run of several pages would free the numbers of a page that was never sent while the pages that
    were sent keep theirs, which reads the second sentence of 10.2 differently. Raising the
    constant forces that decision (a new ADR) before it ships."""
    from app.sheets.print_service import MAX_SHEETS_PER_RUN

    assert MAX_SHEETS_PER_RUN <= 1, (
        "MAX_SHEETS_PER_RUN is above 1 while ASN reservations settle per page job: decide it "
        "first in a new ADR that supersedes ADR 0082 item 5 (docs/decisions/"
        "0082-asn-numbers-come-from-four-sets.md), then change this test"
    )


async def test_a_settlement_must_say_why_it_settles(session: AsyncSession) -> None:
    """``job_outcome`` plus ``free`` deletes the number, so a caller that forgets the cause must
    fail, not silently get the one cause that frees."""
    parameter = inspect.signature(outcome_module._settle_locked).parameters["cause"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty
    with pytest.raises(TypeError, match="cause"):
        await outcome_module._settle_locked(session, [], {})  # type: ignore[call-arg]


# ---------------------------------------------------------------------------- allowed pairs

PathRunner = Callable[[AsyncSession, Factory, SeededAsnJob], Awaitable[None]]


async def _p_completed(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await _handler(f).on_completed(j.job_id)


async def _p_unknown(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await _handler(f).on_unknown(j.job_id)


async def _p_failed_clean(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await _handler(f).on_ended(j.job_id, state="failed", started=False, error_code="x")


async def _p_failed_started(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await _handler(f).on_ended(j.job_id, state="failed", started=True, error_code="x")


async def _p_release_cells(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await release_job_cells(f, FakeQueue(), None, j.job_id, actor="admin")


async def _p_queue_rejected(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await reservation.release(s, j.job_id)


async def _p_sweep(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await sweep_orphan_reservations(f, grace=timedelta(seconds=1))


async def _p_hand_not_printed(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await _handler(f).on_unknown(j.job_id)
    await ss.resolve_cells(s, j.sheet_code, [1, 2], "not_printed", actor="t")


async def _p_hand_printed_all(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await _handler(f).on_unknown(j.job_id)
    await ss.resolve_all_cells(s, j.sheet_code, "printed", expected_count=2, actor="t")


async def _p_discard(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await _handler(f).on_unknown(j.job_id)
    await ss.discard_sheet(s, j.sheet_code, actor="t")


async def _p_purge(s: AsyncSession, f: Factory, j: SeededAsnJob) -> None:
    await _handler(f).on_unknown(j.job_id)
    await ss.discard_sheet(s, j.sheet_code, actor="t")
    async with f() as other:
        sheet = await other.get(Sheet, j.sheet_id)
        assert sheet is not None
        sheet.discarded_at = datetime.now(UTC) - timedelta(days=400)
        await other.commit()
    await ss.purge_discarded(s, older_than_days=30, limit=10, dry_run=False)


PATHS: dict[str, PathRunner] = {
    "completed": _p_completed,
    "unknown": _p_unknown,
    "failed_clean": _p_failed_clean,
    "failed_started": _p_failed_started,
    "release_cells": _p_release_cells,
    "queue_rejected": _p_queue_rejected,
    "sweep": _p_sweep,
    "hand_not_printed": _p_hand_not_printed,
    "hand_printed_all": _p_hand_printed_all,
    "discard": _p_discard,
    "purge": _p_purge,
}

#: (cell state or None, reservation state or None): every pair a settlement may leave behind.
ALLOWED_PAIRS = {
    ("reserved", "pending"),
    ("used", "printed"),
    ("used", "seen"),
    ("unconfirmed", "printed"),
    ("unconfirmed", "seen"),
    (None, None),  # nothing was printed: the cell is free, the number is free
    (None, "printed"),  # a person freed the cell: the number stays held until a confirmed release
    (None, "seen"),
    (None, "lost"),
}


#: The paths after which a label may exist (or a person said so): the number must still be held,
#: whatever happened to the cell. ``(None, None)`` is allowed only for the paths that certainly
#: printed nothing (``failed_clean``, ``release_cells`` of a queued row, ``queue_rejected``).
LABEL_MAY_EXIST = {
    "completed",
    "unknown",
    "failed_started",
    "hand_not_printed",
    "hand_printed_all",
    "discard",
    "purge",
}


@pytest.mark.parametrize("path", sorted(PATHS))
async def test_cell_and_reservation_never_disagree_after_any_path(
    session: AsyncSession, async_session_factory: Factory, path: str
) -> None:
    job = await seed_asn_job(
        session, KEY, job_state="printing" if path != "release_cells" else "queued"
    )

    await PATHS[path](session, async_session_factory, job)

    cells = await cell_states(async_session_factory)
    held = await reservation_states(async_session_factory)
    for cell_no, number in job.cells.items():
        pair = (cells.get(cell_no), held.get(number))
        assert pair in ALLOWED_PAIRS, f"{path}: cell {cell_no} / number {number} ended as {pair}"
        if path in LABEL_MAY_EXIST:
            assert held.get(number) is not None, f"{path}: number {number} was freed"


# ---------------------------------------------------------------------------- cost, odd rows


async def test_non_asn_cells_are_untouched_and_cost_no_reservation_query(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    from sqlalchemy import event

    from tests.unit.sheets.test_reservation import do_reserve, existing, make_sheet

    asn = await seed_asn_job(session, KEY)
    code = await make_sheet(session, used=0)
    (page,) = await do_reserve(session, [existing(code)], 3)
    statements: list[str] = []
    engine = async_session_factory.kw["bind"].sync_engine

    def record(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        await _handler(async_session_factory).on_completed(page.job_id)
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert not [s for s in statements if "asn_reservations" in s]
    assert await reservation_states(async_session_factory) == {101: "pending", 102: "pending"}
    assert set((await cell_states(async_session_factory, asn.sheet_id)).values()) == {"reserved"}


async def test_a_cell_without_a_reservation_is_settled_and_logged_once(
    session: AsyncSession, async_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    job = await seed_asn_job(session, KEY, numbers=[101, 102, 103], reservations=False)

    with caplog.at_level("WARNING", logger="app.asn.settle"):
        await _handler(async_session_factory).on_completed(job.job_id)

    assert set((await cell_states(async_session_factory)).values()) == {"used"}
    warnings = [r for r in caplog.records if r.name == "app.asn.settle"]
    assert len(warnings) == 1
    assert "3 cell(s) without a reservation" in warnings[0].getMessage()


async def test_a_reservation_without_a_cell_is_settled_with_its_job_and_logged_once(
    session: AsyncSession, async_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    job = await seed_asn_job(session, KEY, numbers=[101, 102])
    async with async_session_factory() as s:  # one cell is gone: only its reservation is left
        cell = (await s.execute(select(SheetCell).where(col(SheetCell.cell_no) == 2))).scalar_one()
        await s.delete(cell)
        await s.commit()

    with caplog.at_level("WARNING", logger="app.asn.settle"):
        await _handler(async_session_factory).on_completed(job.job_id)

    assert await reservation_states(async_session_factory) == {101: "printed", 102: "printed"}
    warnings = [r for r in caplog.records if r.name == "app.asn.settle"]
    assert len(warnings) == 1
    assert "1 reservation(s) of the job without a cell" in warnings[0].getMessage()


async def test_the_lookup_is_by_sheet_and_cell_so_the_same_integer_in_two_connections_is_apart(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    a = await seed_asn_job(session, KEY, numbers=[7], connection_id="paperless-a")
    b = await seed_asn_job(session, KEY, numbers=[7], connection_id="paperless-b")

    await _handler(async_session_factory).on_completed(a.job_id)
    await _handler(async_session_factory).on_ended(
        b.job_id, state="failed", started=False, error_code="x"
    )

    assert await reservation_states(async_session_factory, "paperless-a") == {7: "printed"}
    assert await reservation_states(async_session_factory, "paperless-b") == {}


async def test_an_old_printed_number_at_the_same_address_is_not_the_cells_reservation(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """A person freed a cell (its number stays printed with that address), the cell was used again
    by a new job: the new job's end settles the new number only."""
    sheet = await tagged_sheet(session, KEY)
    old = await seed_asn_job(session, KEY, numbers=[401], sheet=sheet)
    await _handler(async_session_factory).on_unknown(old.job_id)
    await ss.resolve_cells(session, old.sheet_code, [1], "not_printed", actor="t")
    new = await seed_asn_job(session, KEY, numbers=[402], sheet=sheet)

    await _handler(async_session_factory).on_ended(
        new.job_id, state="failed", started=False, error_code="x"
    )

    assert await reservation_states(async_session_factory) == {401: "printed"}


async def test_a_cell_without_a_reservation_is_not_taken_for_the_older_number_at_its_address(
    session: AsyncSession, async_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    """The older number at the address belongs to another job: the new cell has no reservation,
    which is said once, and the older number is left as it was."""
    sheet = await tagged_sheet(session, KEY)
    old = await seed_asn_job(session, KEY, numbers=[401], sheet=sheet)
    await _handler(async_session_factory).on_unknown(old.job_id)
    await ss.resolve_cells(session, old.sheet_code, [1], "not_printed", actor="t")
    new = await seed_asn_job(session, KEY, numbers=[402], sheet=sheet, reservations=False)

    with caplog.at_level("WARNING", logger="app.asn.settle"):
        await _handler(async_session_factory).on_completed(new.job_id)

    assert await reservation_states(async_session_factory) == {401: "printed"}
    (warning,) = [r for r in caplog.records if r.name == "app.asn.settle"]
    assert "1 cell(s) without a reservation" in warning.getMessage()


async def test_a_released_number_whose_row_is_reused_is_not_touched_by_an_old_cell(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job = await seed_asn_job(session, KEY, numbers=[501])
    async with async_session_factory() as s:
        row = await s.get(AsnReservation, (CONNECTION, 501))
        assert row is not None
        row.state = "released"
        await s.commit()

    await _handler(async_session_factory).on_completed(job.job_id)

    assert await reservation_states(async_session_factory) == {501: "released"}
