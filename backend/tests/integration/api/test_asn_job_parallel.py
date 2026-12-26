# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one property of the ASN job under real parallel requests (1.9.0 P4, #151, Task 28b1,
review of 28b1, section 3): two labels never carry one number, and a label never carries a number
the hub does not hold.

Real HTTP requests through the app. A barrier in the answer of the fake Paperless lets every
request of a round ask first and then meet at the write lock, so the race is the same on every
run (no sleep decides it). Rounds: (a) six identical requests, (b) five overlapping lists, (c) five
requests for three released numbers, (d) four identical ``use_up`` requests on one started sheet.
After each round the cells and the reservations must agree: every ASN cell has a reservation at
its own (sheet, cell, job), every held number has its cell, and no number sits on two cells. Every
answer is a 202 or a refusal that leads forward (``asn_preview_stale`` with a fresh list,
``asn_sheet_full``), never a 500. Run time: about 15 seconds. Every number is invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import respx
from app.models.asn import AsnReservation
from app.models.sheet import Sheet, SheetCell
from sqlalchemy import select
from sqlmodel import col

from tests.helpers.bounds import HANG_BOUND_S
from tests.integration.api.asn_job_support import code_of, job_rig
from tests.integration.api.asn_support import seed_reservation
from tests.integration.api.test_asn_sheets import _asn_sheet
from tests.integration.api.test_sheet_types_api import _factory

pytestmark = pytest.mark.asyncio

#: The answers of a request that lost the race. Anything else is a defect.
LOSERS = {"asn_preview_stale", "asn_sheet_full"}
ROUNDS = 2


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


class Meet:
    """Hold every Paperless list answer until ``parties`` requests have arrived (once per round)."""

    def __init__(self) -> None:
        self.parties = 0
        self.arrived = 0
        self.event = asyncio.Event()

    def reset(self, parties: int) -> None:
        self.parties, self.arrived = parties, 0
        self.event = asyncio.Event()

    async def __call__(self, _request: httpx.Request) -> None:
        self.arrived += 1
        if self.arrived >= self.parties:
            self.event.set()
        await asyncio.wait_for(self.event.wait(), HANG_BOUND_S)


async def _asn_cells() -> list[SheetCell]:
    async with _factory()() as s:
        rows = await s.execute(select(SheetCell).where(col(SheetCell.source) == "paperless-asn"))
        return list(rows.scalars())


async def _reservations() -> list[AsnReservation]:
    async with _factory()() as s:
        return list((await s.execute(select(AsnReservation))).scalars())


async def _sheet_id(code: str) -> str:
    async with _factory()() as s:
        row = (await s.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()
        return str(row.id)


async def _check(winners: list[dict[str, Any]]) -> None:
    cells = await _asn_cells()
    rows = {r.number: r for r in await _reservations() if r.state != "released"}
    for c in cells:  # every printed cell has its reservation, at its own address, of its own job
        row = rows.get(int(c.ref or "0"))
        assert row is not None, f"cell {c.sheet_id}/{c.cell_no} ref {c.ref} has no reservation"
        assert (row.sheet_id, row.cell_no, row.job_id) == (c.sheet_id, c.cell_no, c.job_id)
    # and every reservation has its cell: nothing is held without a label
    assert len(rows) == len(cells), (len(rows), len(cells))
    assert len({c.ref for c in cells}) == len(cells), "two cells carry one number"
    answered: list[int] = [n for w in winners for n in w["numbers"]]
    assert len(answered) == len(set(answered)), "a number was answered twice"
    assert set(answered) == {int(c.ref or "0") for c in cells}


async def test_parallel_identical_overlapping_released_and_use_up_requests(router: Any) -> None:
    meet = Meet()
    async with job_rig(router, range_to=29999) as env:
        env.archive.on_list = meet
        winners: list[dict[str, Any]] = []
        refused: list[str] = []

        def tally(responses: list[httpx.Response], *, one_winner: bool) -> None:
            won = [r for r in responses if r.status_code == 202]
            for r in responses:
                assert r.status_code in (202, 409), (r.status_code, r.text)
                if r.status_code == 409:
                    refused.append(code_of(r))
            assert not one_winner or len(won) == 1, [r.text for r in responses]
            winners.extend(r.json() for r in won)

        for _ in range(ROUNDS):
            meet.reset(1)
            p = await env.preview_numbers(count=6)  # fresh numbers each round
            meet.reset(6)  # (a) six identical requests
            tally(list(await asyncio.gather(*(env.job(p[:3]) for _ in range(6)))), one_winner=True)

            meet.reset(1)
            q = await env.preview_numbers(count=6)
            lists = [q[0:3], q[2:5], [*q[4:6], q[0]], q[1:4], q[3:6]]  # (b) overlapping lists
            meet.reset(len(lists))
            tally(
                list(await asyncio.gather(*(env.job(x, count=3) for x in lists))),
                one_winner=False,
            )

            meet.reset(1)
            released = await env.preview_numbers(count=3)
            for n in released:
                await seed_reservation("archive", env.series_id, n, "released")
            meet.reset(5)  # (c) released rows taken by several jobs
            tally(
                list(await asyncio.gather(*(env.job(released) for _ in range(5)))),
                one_winner=True,
            )

        for _ in range(ROUNDS):  # (d) one started sheet used up by several identical requests
            sheet = await _sheet_id(await _asn_sheet(used=8))
            meet.reset(1)
            use_up = await env.preview_numbers(mode="use_up", sheet_id=sheet, count=None)
            meet.reset(4)
            tally(
                list(
                    await asyncio.gather(
                        *(
                            env.job(use_up, mode="use_up", sheet_id=sheet, count=None)
                            for _ in range(4)
                        )
                    )
                ),
                one_winner=True,
            )

        assert set(refused) <= LOSERS, set(refused)
        assert "asn_sheet_full" in refused  # the second of identical use_up requests
        await _check(winners)
