# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The stop and the sheet of an ASN job (1.9.0 P4, #151; review of the join, I-2).

A job refused by the stop asks the queue before it works (before a request to Paperless, a plan or
a sheet), once more after the reads of Paperless, at the sheet print, and right before the
reservation. A refusal that comes later (the signal lands between the commit of the reservation
and the hand-off) is undone: cells and numbers are freed and a sheet the job made itself, with
nothing ever on it, is deleted again. A sheet a person made is never touched.

The order is made with a counter on ``PrintQueue.require_accepting`` that refuses from the nth
ask on, and with events; there is no sleep.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
import respx
from app.models.sheet import SheetCell
from app.services.errors import HubStoppingError
from app.services.print_queue import PrintQueue
from sqlalchemy import select

from tests.helpers.asn import cell_states
from tests.integration.api.asn_job_support import code_of, job_rig
from tests.integration.api.asn_support import seed_reservation, states_of
from tests.integration.api.test_asn_job import _sheet_id
from tests.integration.api.test_asn_job_stopping import _code, _jobs, _sheets, _signal
from tests.integration.api.test_asn_sheets import _asn_sheet
from tests.integration.api.test_sheet_types_api import _factory

pytestmark = pytest.mark.asyncio


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


@pytest.fixture
def patches() -> Iterator[pytest.MonkeyPatch]:
    """The test's own patches (``undo()`` must not end those of the autouse engine swap)."""
    own = pytest.MonkeyPatch()
    yield own
    own.undo()


def _refuse_from_the_nth_ask(patches: pytest.MonkeyPatch, n: int) -> list[int]:
    """``PrintQueue.require_accepting`` refuses from its nth call on (the signal lands there)."""
    asked: list[int] = []

    def _gate(_self: PrintQueue) -> None:
        asked.append(len(asked) + 1)
        if len(asked) >= n:
            raise HubStoppingError

    patches.setattr(PrintQueue, "require_accepting", _gate)
    return asked


async def _nothing_is_left() -> None:
    assert await states_of("archive") == {}, "no number may be held"
    assert await cell_states(_factory()) == {}, "no cell may be reserved"
    assert await _sheets() == [], "no sheet may be left"
    assert await _jobs() == {}, "no job row may be left"


@pytest.mark.parametrize(
    "n",
    [1, 2, 3, 4],
    ids=["top_of_the_job", "after_the_reads", "top_of_the_sheet_print", "before_the_reservation"],
)
async def test_a_stop_at_any_of_the_asks_leaves_nothing_behind(
    router: Any, patches: pytest.MonkeyPatch, n: int
) -> None:
    """The job asks four times (see the module text of ``app.asn.job``). The signal lands right
    before the nth ask: 503 ``hub_stopping`` in the ASN envelope, and neither a cell, a number, a
    sheet nor a job row remains. Counter-test: take any one ask out and the fourth case answers
    202 (there are three asks left, so none refuses)."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        asked = _refuse_from_the_nth_ask(patches, n)
        paperless_before = len(env.archive.requests)

        response = await env.job(previewed)

        assert response.status_code == 503, response.text
        assert _code(response) == "hub_stopping"
        assert response.headers["Retry-After"].isdigit()
        assert len(asked) == n, f"asked {len(asked)} times, the stop was set for the {n}th"
        await _nothing_is_left()
        if n == 1:
            assert len(env.archive.requests) == paperless_before, "Paperless was asked first"


async def test_a_use_up_job_after_the_signal_leaves_the_started_sheet_as_it_was(
    router: Any,
) -> None:
    """The sheet is not the job's: it was made before, and nothing the refusal does touches it."""
    async with job_rig(router, range_to=29999) as env:
        code = await _asn_sheet(used=8)  # an ASN sheet with 40 free cells
        sheet = await _sheet_id(code)
        previewed = await env.preview_numbers(mode="use_up", sheet_id=sheet, count=None)
        await _signal(env)

        response = await env.job(previewed, mode="use_up", sheet_id=sheet, count=None)

        assert response.status_code == 503, response.text
        assert [s.code for s in await _sheets()] == [code]
        assert await states_of("archive") == {}
        listed = await env.client.get(
            "/api/v1/asn/sheets", params={"type": "acme-t1"}, headers=env.rig.key
        )
        assert [(row["code"], row["free_cells"]) for row in listed.json()] == [(code, 40)]


async def test_a_refusal_at_the_hand_off_deletes_the_sheet_the_job_made_and_burns_its_code(
    router: Any, patches: pytest.MonkeyPatch
) -> None:
    """The signal lands between the commit of the reservation and the hand-off to the queue:
    the sheet exists, its cells and numbers are reserved. The undo frees them and takes the sheet
    away; the running number is not given back (the next sheet of the type is ``AT1-0002``)."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        real = PrintQueue.submit_page_job

        async def _stopping(self: PrintQueue, *a: Any, **k: Any) -> UUID:
            raise HubStoppingError

        patches.setattr(PrintQueue, "submit_page_job", _stopping)
        refused = await env.job(previewed)
        assert refused.status_code == 503, refused.text
        assert code_of(refused) == "hub_stopping"
        await _nothing_is_left()
        patches.setattr(PrintQueue, "submit_page_job", real)

        accepted = await env.job(previewed)

        assert accepted.status_code == 202, accepted.text
        (page,) = accepted.json()["pages"]
        assert page["sheet_code"] == "AT1-0002", "the running number of the deleted sheet is burned"


async def test_a_sheet_that_carries_a_held_number_is_not_deleted_by_the_undo(
    router: Any, patches: pytest.MonkeyPatch
) -> None:
    """The undo checks what is on the sheet at that moment: a number that is held for the sheet
    (here a ``printed`` reservation that points at it, put there while the job is between the
    commit and the hand-off) keeps it, whatever the job's own bookkeeping says."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)

        async def _stopping(self: PrintQueue, *a: Any, **k: Any) -> UUID:
            (sheet,) = await _sheets()
            await seed_reservation(
                "archive", env.series_id, 20100, "printed", sheet_id=sheet.id, sheet_code=sheet.code
            )
            raise HubStoppingError

        patches.setattr(PrintQueue, "submit_page_job", _stopping)

        refused = await env.job(previewed)

        assert refused.status_code == 503, refused.text
        assert len(await _sheets()) == 1, "a sheet with a held number on it must stay"


async def test_a_sheet_that_another_request_reserved_a_cell_on_is_not_deleted_by_the_undo(
    router: Any, patches: pytest.MonkeyPatch
) -> None:
    """Another request reserves a cell on the sheet between the commit of the job and its undo
    (a reserved cell sets neither ``last_used_at`` nor a job row yet): the undo frees the job's
    own cells, finds the foreign one and keeps the sheet and that cell. Counter-test: the cell
    count out of ``sheet_is_unused`` and the sheet is deleted with the other request's cell."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)

        async def _stopping(self: PrintQueue, *a: Any, **k: Any) -> UUID:
            (sheet,) = await _sheets()
            async with _factory()() as s:
                s.add(
                    SheetCell(
                        sheet_id=sheet.id,
                        cell_no=40,
                        state="reserved",
                        job_id=uuid4(),
                        source="api",
                    )
                )
                await s.commit()
            raise HubStoppingError

        patches.setattr(PrintQueue, "submit_page_job", _stopping)

        refused = await env.job(previewed)

        assert refused.status_code == 503, refused.text
        assert len(await _sheets()) == 1, "a sheet with a cell of another request must stay"
        async with _factory()() as s:
            left = [(c.cell_no, c.state) for c in (await s.execute(select(SheetCell))).scalars()]
        assert left == [(40, "reserved")], "only the other request's cell is left, still reserved"
