# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``on_reserved``: the ASN job writes its reservations inside the transaction that reserves the
cells (1.9.0 P4, #151, Task 28a; Task 26 review B1, re-review R1, R2, R4).

``reserve`` and ``reserve_exact`` open their own write transaction and commit. A caller that wrote
the reservations before or after would have two transactions and a crash between them, so the
callback runs **inside** the transaction, after the insert of the cells and before the commit,
with the pages just reserved (each with its sheet, sheet code, job id and cells). Any exception it
raises rolls the cells, a new sheet and its counter step back. Every code, key and number is
invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.models.asn import AsnReservation, AsnSeries
from app.models.sheet import Sheet, SheetCell
from app.page_render.transform import Deviation
from app.sheets import sheet_service as ss
from app.sheets import type_service as ts
from app.sheets.geometry import Geometry
from app.sheets.planner import MarginContext
from app.sheets.reservation import (
    ItemMeta,
    NewSheetIn,
    OnReservedMisuseError,
    PlacementRequest,
    ReservedPage,
    reserve,
    reserve_exact,
)
from app.sheets.sheet_service import MarkedCell
from sqlalchemy import Insert, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

G48 = Geometry(
    page_size="A4",
    page_w=21000,
    page_h=29700,
    label_w=4570,
    label_h=2120,
    cols=4,
    rows=12,
    pitch_x=4850,
    pitch_y=2120,
    margin_top=2150,
    margin_left=840,
    corner_radius=None,
    shape="rectangle",
)
KEY = "avery-l4736rev"
MARGIN = MarginContext(
    deviation=Deviation(), scan_payload=lambda c: f"sheet:{c}", render_dpi=600, language=None
)
CONNECTION = "archive"


def _meta(n: int) -> list[ItemMeta]:
    return [ItemMeta("paperless-asn", f"ASN{i:05d}", str(i)) for i in range(1, n + 1)]


def _new_sheet() -> PlacementRequest:
    return PlacementRequest(None, NewSheetIn(type_key=KEY, version=None, id_placement="cell"))


@pytest_asyncio.fixture
async def session(async_session_factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[Any]:
    async with async_session_factory() as s:
        fields = ts.TypeFields(
            key=KEY,
            prefix="L4736",
            vendor="Avery",
            product_codes=["L4736REV-25"],
            description=None,
            allow_qr=None,
        )
        await ts.create_type(s, fields, G48, actor="tester")
        yield s


@pytest_asyncio.fixture
async def series_id(session: AsyncSession) -> UUID:
    row = AsnSeries(
        connection_id=CONNECTION, name="Private", marker="", range_from=1, range_to=999, padding=5
    )
    session.add(row)
    await session.commit()
    return row.id


async def _do_reserve(session: AsyncSession, n: int, **kw: Any) -> list[ReservedPage]:
    args: dict[str, Any] = {
        "placements": [_new_sheet()],
        "items": _meta(n),
        "expected": None,
        "hw_margins_hmm": None,
        "margin": MARGIN,
        "required_type_key": None,
        "actor": "tester",
    }
    args.update(kw)
    return await reserve(session, **args)


def _reserve_numbers(series: UUID, *, number_of: Any = None) -> Any:
    """A callback that inserts one ``pending`` reservation per ASN cell, as the job does."""

    async def callback(session: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        for page in pages:
            for a in page.assignments:
                if a.source != "paperless-asn":
                    continue  # the hub's ID cell is in the list too
                session.add(
                    AsnReservation(
                        connection_id=CONNECTION,
                        number=int(a.ref or 0) if number_of is None else number_of(a),
                        series_id=series,
                        state="pending",
                        sheet_id=page.sheet_id,
                        sheet_code=page.sheet_code,
                        cell_no=a.cell,
                        job_id=page.job_id,
                    )
                )
        await session.flush()

    return callback


async def _count(session: AsyncSession, table: Any) -> int:
    return int((await session.execute(select(func.count()).select_from(table))).scalar_one())


# ----------------------------------------------------------------------------------- reserve
async def test_on_reserved_gets_the_pages_with_sheet_code_job_and_cells(
    session: AsyncSession,
) -> None:
    seen: list[ReservedPage] = []

    async def record(_session: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        seen.extend(pages)

    (page,) = await _do_reserve(session, 3, on_reserved=record)

    (handed,) = seen
    assert handed.sheet_code == page.sheet_code == "L4736-0001"  # a new sheet: its code is known
    assert handed.job_id == page.job_id and handed.sheet_id == page.sheet_id
    assert [a.cell for a in handed.assignments] == [1, 2, 3, 4]  # the hub ID cell is first
    assert [(a.source, a.ref) for a in handed.assignments[1:]] == [
        ("paperless-asn", "1"),
        (
            "paperless-asn",
            "2",
        ),
        ("paperless-asn", "3"),
    ]
    assert handed.assignments[0].source == "hub"


async def test_on_reserved_runs_inside_the_transaction_after_the_cell_flush_and_before_the_commit(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    commits: list[str] = []
    real_commit = AsyncSession.commit

    async def counting_commit(self: AsyncSession) -> None:
        commits.append("commit")
        await real_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", counting_commit)
    inside: dict[str, Any] = {}

    async def look(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        rows = (await own.execute(select(SheetCell))).scalars().all()  # the session's own view
        inside["cells"] = sorted(c.cell_no for c in rows)
        inside["states"] = {c.state for c in rows}
        inside["commits"] = len(commits)
        inside["in_transaction"] = own.in_transaction()
        inside["pages"] = len(pages)

    await _do_reserve(session, 2, on_reserved=look)

    assert inside == {
        "cells": [1, 2, 3],  # flushed: the callback sees the cells just reserved
        "states": {"reserved"},
        "commits": 0,  # and nothing is committed yet
        "in_transaction": True,
        "pages": 1,
    }
    assert commits.count("commit") == 1  # the one commit of `reserve`, after the callback


async def test_a_failing_on_reserved_callback_leaves_neither_cell_nor_reservation(
    session: AsyncSession, series_id: UUID
) -> None:
    async def fails(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        await _reserve_numbers(series_id)(own, pages)  # the reservations are in the session
        raise RuntimeError("the check of the previewed numbers failed")

    with pytest.raises(RuntimeError, match="previewed"):
        await _do_reserve(session, 3, on_reserved=fails)

    assert await _count(session, SheetCell) == 0
    assert await _count(session, Sheet) == 0  # the new sheet went with it
    assert await _count(session, AsnReservation) == 0
    assert await ss.peek_next_code(session, KEY) == "L4736-0001"  # and its counter step


async def test_cells_and_reservations_commit_together(
    session: AsyncSession, series_id: UUID
) -> None:
    (page,) = await _do_reserve(session, 3, on_reserved=_reserve_numbers(series_id))

    rows = (
        await session.execute(select(AsnReservation).order_by(col(AsnReservation.number)))
    ).scalars()
    held = [(r.number, r.cell_no, r.sheet_code, r.job_id, r.state) for r in rows]
    assert held == [(n, n + 1, page.sheet_code, page.job_id, "pending") for n in (1, 2, 3)]
    assert await _count(session, SheetCell) == 4


async def test_without_the_callback_nothing_changes(session: AsyncSession) -> None:
    (page,) = await _do_reserve(session, 2)
    assert [a.cell for a in page.assignments] == [1, 2, 3]
    assert await _count(session, AsnReservation) == 0


def _fail_first_cell_insert(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    real = AsyncSession.execute
    inserts = [0]

    async def execute(self: AsyncSession, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(statement, Insert) and statement.table.name == SheetCell.__tablename__:
            inserts[0] += 1
            if inserts[0] == 1:
                raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed"))
        return await real(self, statement, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "execute", execute)
    return inserts


async def test_a_replan_after_a_cell_conflict_runs_the_callback_once_on_the_second_pass(
    session: AsyncSession, series_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`reserve` plans again once after a cell conflict, in a fresh transaction. The first pass
    never reaches the callback (the conflict is at the insert), so the callback runs once, with the
    pages of the pass that commits, and its reservations are written once."""
    inserts = _fail_first_cell_insert(monkeypatch)
    calls: list[list[str]] = []
    write = _reserve_numbers(series_id)

    async def callback(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        calls.append([p.sheet_code for p in pages])
        await write(own, pages)

    (page,) = await _do_reserve(session, 2, on_reserved=callback)

    assert inserts == [2]  # one refused insert, then the re-plan went through
    assert calls == [[page.sheet_code]]
    assert await _count(session, AsnReservation) == 2


async def test_an_integrity_error_of_the_callback_is_not_a_cell_conflict(
    session: AsyncSession, series_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reservation row that already exists (the key is (connection, number)) is an error of the
    callback, not of the cells: no re-plan, nothing is retried, both writes roll back, and the
    caller sees the error (an unexpected one is a 500, the callback checks the rows itself)."""
    session.add(
        AsnReservation(connection_id=CONNECTION, number=1, series_id=series_id, state="printed")
    )
    await session.commit()
    inserts = [0]
    real = AsyncSession.execute

    async def counting(self: AsyncSession, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(statement, Insert) and statement.table.name == SheetCell.__tablename__:
            inserts[0] += 1
        return await real(self, statement, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "execute", counting)

    with pytest.raises(IntegrityError):
        await _do_reserve(session, 2, on_reserved=_reserve_numbers(series_id))

    assert inserts == [1]  # not planned again
    assert await _count(session, SheetCell) == 0 and await _count(session, Sheet) == 0
    assert await _count(session, AsnReservation) == 1  # only the row that was there before


# ----------------------------------------------------------------------------- reserve_exact
async def _existing_sheet(session: AsyncSession) -> str:
    sheet = await ss.create_sheet(
        session,
        type_key=KEY,
        version=None,
        id_placement="manual",
        used_cells=[MarkedCell(1)],
        note=None,
        actor="tester",
    )
    return sheet.code


def _exact(code: str, **kw: Any) -> Any:
    args: dict[str, Any] = {
        "job_id": uuid4(),
        "sheet_code": code,
        "cells": [(n, ItemMeta("paperless-asn", f"ASN{n:05d}", str(n))) for n in (4, 6)],
        "id_cell": None,
        "hw_margins_hmm": None,
        "margin": MARGIN,
        "actor": "tester",
    }
    args.update(kw)
    return args


async def test_reserve_exact_gets_its_page_with_sheet_code_job_and_cells(
    session: AsyncSession,
) -> None:
    code = await _existing_sheet(session)
    seen: list[ReservedPage] = []

    async def record(_session: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        seen.extend(pages)

    args = _exact(code, on_reserved=record)
    page = await reserve_exact(session, **args)

    (handed,) = seen
    assert (handed.sheet_code, handed.job_id) == (code, args["job_id"])
    assert handed.sheet_id == page.sheet_id
    assert [(a.cell, a.ref) for a in handed.assignments] == [(4, "4"), (6, "6")]


async def test_reserve_exact_runs_on_reserved_inside_the_transaction_before_the_commit(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = await _existing_sheet(session)
    commits: list[str] = []
    real_commit = AsyncSession.commit

    async def counting_commit(self: AsyncSession) -> None:
        commits.append("commit")
        await real_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", counting_commit)
    inside: dict[str, Any] = {}

    async def look(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        rows = (await own.execute(select(SheetCell))).scalars().all()
        inside["reserved"] = sorted(c.cell_no for c in rows if c.state == "reserved")
        inside["commits"] = len(commits)

    await reserve_exact(session, **_exact(code, on_reserved=look))

    assert inside == {"reserved": [4, 6], "commits": 0}  # the cells are in, nothing is committed
    assert commits.count("commit") == 1


async def test_a_failing_on_reserved_callback_of_reserve_exact_leaves_neither_cell_nor_reservation(
    session: AsyncSession, series_id: UUID
) -> None:
    code = await _existing_sheet(session)

    async def fails(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        await _reserve_numbers(series_id)(own, pages)
        raise RuntimeError("a number was taken meanwhile")

    with pytest.raises(RuntimeError, match="taken"):
        await reserve_exact(session, **_exact(code, on_reserved=fails))

    reserved = (
        await session.execute(select(SheetCell).where(col(SheetCell.state) == "reserved"))
    ).all()
    assert reserved == []
    assert await _count(session, AsnReservation) == 0


async def test_reserve_exact_commits_cells_and_reservations_together(
    session: AsyncSession, series_id: UUID
) -> None:
    code = await _existing_sheet(session)

    page = await reserve_exact(session, **_exact(code, on_reserved=_reserve_numbers(series_id)))

    rows = (
        await session.execute(select(AsnReservation).order_by(col(AsnReservation.number)))
    ).scalars()
    assert [(r.number, r.cell_no, r.job_id) for r in rows] == [
        (4, 4, page.job_id),
        (6, 6, page.job_id),
    ]


async def test_an_integrity_error_of_the_callback_of_reserve_exact_rolls_both_back(
    session: AsyncSession, series_id: UUID
) -> None:
    code = await _existing_sheet(session)
    session.add(
        AsnReservation(connection_id=CONNECTION, number=4, series_id=series_id, state="printed")
    )
    await session.commit()

    with pytest.raises(IntegrityError):
        await reserve_exact(session, **_exact(code, on_reserved=_reserve_numbers(series_id)))

    reserved = (
        await session.execute(select(SheetCell).where(col(SheetCell.state) == "reserved"))
    ).all()
    assert reserved == [] and await _count(session, AsnReservation) == 1


# ------------------------------------------------------- cancel and misuse (review 28a, M1, M2)
async def test_a_cancel_inside_the_callback_rolls_cells_sheet_and_reservations_back(
    session: AsyncSession, series_id: UUID
) -> None:
    """The cancel of the request (the browser went away) arrives inside the callback, after it
    wrote its rows. It holds only because `write_transaction` rolls back on `BaseException`; this
    pins that for the callback's window (review 28a, M1)."""

    async def sleeps(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        await _reserve_numbers(series_id)(own, pages)
        await asyncio.sleep(30)

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.3):
            await _do_reserve(session, 3, on_reserved=sleeps)

    assert await _count(session, SheetCell) == 0
    assert await _count(session, Sheet) == 0
    assert await _count(session, AsnReservation) == 0
    assert await ss.peek_next_code(session, KEY) == "L4736-0001"


async def test_a_cancel_inside_the_callback_of_reserve_exact_rolls_back(
    session: AsyncSession, series_id: UUID
) -> None:
    code = await _existing_sheet(session)

    async def sleeps(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        await _reserve_numbers(series_id)(own, pages)
        await asyncio.sleep(30)

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.3):
            await reserve_exact(session, **_exact(code, on_reserved=sleeps))

    reserved = (
        await session.execute(select(SheetCell).where(col(SheetCell.state) == "reserved"))
    ).all()
    assert reserved == [] and await _count(session, AsnReservation) == 0


@pytest.mark.parametrize("verb", ["commit", "rollback", "close", "begin_nested"])
async def test_a_callback_that_ends_the_transaction_fails_loudly_and_leaves_nothing(
    session: AsyncSession, series_id: UUID, verb: str
) -> None:
    """A `commit()` in the callback would commit the cells before the checks that follow, a
    `rollback()` would drop them silently. The callback gets a session that refuses both (and the
    other ways to end or split the transaction), so the call raises and nothing is written
    (review 28a, M2)."""

    async def misuse(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        await _reserve_numbers(series_id)(own, pages)
        await getattr(own, verb)()

    with pytest.raises(OnReservedMisuseError, match=verb):
        await _do_reserve(session, 3, on_reserved=misuse)

    assert await _count(session, SheetCell) == 0
    assert await _count(session, Sheet) == 0
    assert await _count(session, AsnReservation) == 0


@pytest.mark.parametrize(
    "name",
    [
        "run_sync",  # hands the sync session to a function: `sync.commit()`
        "get_transaction",  # `.commit()` on the transaction object
        "get_nested_transaction",
        "aclose",  # closes the session: rolls everything back without a word
        "_session",  # the wrapper's own slot held the real session (a private name, review 28a, M1)
        "sync_session",
        "begin",
    ],
)
async def test_the_guarded_session_is_an_allowlist_not_a_list_of_known_bad_names(
    session: AsyncSession, series_id: UUID, name: str
) -> None:
    """Review 28a re-review M1: the first guard named nine ways to end the transaction and let
    everything else through; ``run_sync``, ``get_transaction``, ``aclose`` and the private slot
    all ended it without a word. Now only the calls a check-and-insert needs pass; anything else,
    named or not, raises before it does anything and the cells are rolled back with the rest."""

    async def misuse(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        await _reserve_numbers(series_id)(own, pages)
        getattr(own, name)

    with pytest.raises(OnReservedMisuseError, match=name):
        await _do_reserve(session, 3, on_reserved=misuse)

    assert await _count(session, SheetCell) == 0
    assert await _count(session, Sheet) == 0
    assert await _count(session, AsnReservation) == 0


@pytest.mark.parametrize(
    "name",
    sorted(
        [
            "add",
            "add_all",
            "delete",
            "execute",
            "expire",
            "expire_all",
            "expunge",
            "flush",
            "get",
            "get_bind",
            "in_transaction",
            "info",
            "merge",
            "refresh",
            "scalar",
            "scalars",
            "stream",
            "stream_scalars",
        ]
    ),
)
async def test_the_guarded_session_passes_what_a_check_and_insert_needs(
    session: AsyncSession, name: str
) -> None:
    """The allowlist is the set the job's callback uses, nothing else."""
    seen: list[Any] = []

    async def probe(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        seen.append(getattr(own, name))

    await _do_reserve(session, 1, on_reserved=probe)

    assert (seen and callable(seen[0])) or name == "info"


async def test_a_raw_commit_statement_cannot_be_refused_and_the_text_says_so(
    session: AsyncSession,
) -> None:
    """The limit of the guard, documented (review 28a re-review M1): a ``COMMIT`` sent as text
    ends the transaction at the database and the wrapper cannot see it. The callbacks of this
    code base never do that; this test pins that the guard does not pretend to catch it, and the
    docstring of the guarded session says so."""
    from app.sheets import reservation
    from sqlalchemy import text

    async def raw(own: AsyncSession, _pages: Sequence[ReservedPage]) -> None:
        await own.execute(text("COMMIT"))

    await _do_reserve(session, 1, on_reserved=raw)  # no OnReservedMisuseError

    assert "COMMIT" in (reservation._CallbackSession.__doc__ or "")


async def test_a_callback_that_commits_in_reserve_exact_fails_loudly_and_leaves_nothing(
    session: AsyncSession, series_id: UUID
) -> None:
    code = await _existing_sheet(session)

    async def misuse(own: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        await _reserve_numbers(series_id)(own, pages)
        await own.commit()

    with pytest.raises(OnReservedMisuseError, match="commit"):
        await reserve_exact(session, **_exact(code, on_reserved=misuse))

    reserved = (
        await session.execute(select(SheetCell).where(col(SheetCell.state) == "reserved"))
    ).all()
    assert reserved == [] and await _count(session, AsnReservation) == 0


async def test_the_callback_gets_the_pages_as_a_tuple_it_cannot_change(
    session: AsyncSession,
) -> None:
    """The list that `reserve` returns is not the one the callback sees (review 28a, N-a)."""
    seen: list[Any] = []

    async def record(_session: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        seen.append(pages)

    returned = await _do_reserve(session, 1, on_reserved=record)

    assert isinstance(seen[0], tuple) and seen[0] == tuple(returned)
    assert id(seen[0]) != id(returned)
