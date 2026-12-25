# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN job and the stop of the hub (1.9.0 P4, #151): what neither line of work tested alone.

The shutdown work (drain gate, one deadline, ``not_started`` against ``outcome_unknown``) and the
ASN job (reserved cells, ``pending`` numbers) were built apart. These tests join them on the real
app: the real lifespan, queue, outcome handler and database, a fake IPP page printer and a fake
Paperless. Every host, token and number is invented.

* ``POST /api/v1/asn/jobs`` after the stop signal answers 503 ``hub_stopping`` with ``Retry-After``
  and leaves nothing behind: no cell, no number, no sheet, no job, no Paperless request.
* The stop signal at five moments of one job: between the reservation's commit and the hand-off to
  the queue, after the hand-off while the worker has not taken the job, while the page is drawn,
  between ``mark_printing`` and the first phase write, and while it is sent. The next start of the
  application on the same database shows what became of the job, the cells and the numbers: a
  number that may be on paper stays held, one that surely is not becomes free.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import httpx
import pytest
import respx
from app.models.job import Job as DbJob
from app.models.sheet import Sheet
from app.services.page_job_runner import PageJobRunner
from app.services.print_queue import PrintQueue
from sqlalchemy import select

from tests.helpers.asn import cell_states
from tests.helpers.fake_ipp_printer import FakeIppPrinter
from tests.integration.api.asn_job_support import JobRig, job_rig
from tests.integration.api.asn_support import states_of
from tests.integration.api.test_sheet_print_api import TIMEOUT_S
from tests.integration.api.test_sheet_types_api import _factory

pytestmark = pytest.mark.asyncio

BOUND_S = 30.0


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


@pytest.fixture
def patches() -> Iterator[pytest.MonkeyPatch]:
    """The test's own patches. ``undo()`` ends only these: the autouse engine swap of the
    integration tests lives in another ``monkeypatch`` and must stay for the next start."""
    own = pytest.MonkeyPatch()
    yield own
    own.undo()


# ------------------------------------------------------------------------------ what is stored


async def _sheets() -> list[Sheet]:
    async with _factory()() as s:
        return list((await s.execute(select(Sheet))).scalars())


async def _jobs() -> dict[UUID, DbJob]:
    async with _factory()() as s:
        return {j.id: j for j in (await s.execute(select(DbJob))).scalars()}


async def _until(predicate: Callable[[], Any]) -> None:
    async with asyncio.timeout(TIMEOUT_S):
        while not await predicate():
            await asyncio.sleep(0.02)


def _code(response: httpx.Response) -> str:
    """The error code of either shape: the sheet and ASN envelope, or an RFC 7807 problem."""
    body = response.json()
    if "detail" in body:
        return str(body["detail"]["error_code"])
    return str(body["type"]).replace("-", "_")


async def _signal(env: JobRig) -> None:
    """What SIGTERM does inside the hub: the watch is triggered, the loop runs its callbacks (the
    drain gate first, then the streams end)."""
    watch = env.rig.app.state.shutdown_watch
    watch.trigger()
    await asyncio.wait_for(watch.wait(), BOUND_S)
    assert env.rig.app.state.print_queue.draining


# ------------------------------------------------------------------------------ a) after the signal


async def test_a_job_after_the_signal_is_503_with_retry_after_and_leaves_nothing(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        await _signal(env)

        response = await env.job(previewed)

        assert response.status_code == 503, response.text
        assert response.headers.get("Retry-After", "").isdigit(), response.headers
        assert _code(response) == "hub_stopping", response.text
        assert await states_of("archive") == {}, "no number may be held"
        assert await cell_states(_factory()) == {}, "no cell may be reserved"
        assert await _sheets() == [], "no sheet may be created"
        assert await _jobs() == {}, "no job row may be left"
        # All numbers are free again: the same preview names the same numbers.
        assert await env.preview_numbers(count=3) == previewed


async def test_the_503_of_the_job_has_the_error_envelope_of_the_asn_routes(router: Any) -> None:
    """Every other refusal of ``/api/v1/asn/*`` is ``{"detail": {error_code, error_message,
    error_detail}}`` (the frontend's sheet table reads ``error_code``); the stop answers a bare
    RFC 7807 problem (``type: hub-stopping``) from the global net."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        await _signal(env)

        response = await env.job(previewed)

        assert response.status_code == 503, response.text
        assert set(response.json()) == {"detail"}, f"not the ASN envelope: {response.text}"
        assert set(response.json()["detail"]) == {"error_code", "error_message", "error_detail"}


async def test_a_refused_job_does_not_leave_an_empty_sheet_the_picker_offers(router: Any) -> None:
    """The job for a new sheet creates the sheet before the queue is asked; the refusal frees the
    cells but not the sheet. The picker of "use a started sheet up" lists it."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        await _signal(env)
        assert (await env.job(previewed)).status_code == 503

        listed = await env.client.get(
            "/api/v1/asn/sheets", params={"type": "acme-t1"}, headers=env.rig.key
        )

        assert listed.status_code == 200, listed.text
        assert listed.json() == [], listed.text


async def test_a_job_after_the_signal_does_not_ask_paperless(router: Any) -> None:
    """A stopping hub should not spend up to 20 s per read on a job it is going to refuse."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        before = len(env.archive.requests)
        await _signal(env)

        response = await env.job(previewed)

        assert response.status_code == 503, response.text
        assert len(env.archive.requests) == before, "the refused job still read Paperless"


# ------------------------------------------------------------------------------ b) the moments


class _Hold:
    """A call the test holds at a named place."""

    def __init__(self) -> None:
        self.reached = asyncio.Event()
        self.release = asyncio.Event()

    async def wait(self) -> None:
        self.reached.set()
        await self.release.wait()


@asynccontextmanager
async def _next_start() -> AsyncIterator[Any]:
    """The application started again on the same database, after the first one ended."""
    from app.main import create_app
    from httpx import ASGITransport

    fake = FakeIppPrinter(job_script=[3, 5, 9])
    app = create_app()._app
    app.state.ipp_transport_factory = lambda _uri: ASGITransport(app=fake)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client,
    ):
        app.state.fake_printer = fake
        app.state.client = client
        yield app


async def _preview_at_next_start(env: JobRig, app: Any, count: int) -> list[int]:
    response = await app.state.client.post(
        "/api/v1/asn/preview", json=env.body(count=count), headers=env.rig.key
    )
    assert response.status_code == 200, response.text
    return list(response.json()["numbers"])


async def _all_jobs_are(state: str) -> bool:
    jobs = await _jobs()
    return bool(jobs) and {j.state for j in jobs.values()} == {state}


def _prints(app: Any) -> list[Any]:
    return [r for r in app.state.fake_printer.received if r.operation == "Print-Job"]


async def test_signal_between_the_commit_of_the_reservation_and_the_hand_off_frees_everything(
    router: Any, patches: pytest.MonkeyPatch
) -> None:
    holder: dict[str, Any] = {}
    real = PrintQueue.submit_page_job

    async def _signal_then_submit(self: PrintQueue, *a: Any, **k: Any) -> UUID:
        await _signal(holder["env"])  # the stop arrives with the cells committed, no job row yet
        return await real(self, *a, **k)

    patches.setattr(PrintQueue, "submit_page_job", _signal_then_submit)
    async with job_rig(router) as env:
        holder["env"] = env
        previewed = await env.preview_numbers(count=3)

        response = await env.job(previewed)

        assert response.status_code == 503, response.text
        assert _code(response) == "hub_stopping"
        assert await states_of("archive") == {}
        assert await cell_states(_factory()) == {}
        assert await _jobs() == {}
        assert await _sheets() == [], "the sheet the job made is taken away again"
    patches.undo()
    async with _next_start():
        assert await states_of("archive") == {}
        assert await cell_states(_factory()) == {}
        assert await _jobs() == {}


async def test_cancel_of_the_request_between_the_commit_and_the_hand_off_frees_everything(
    router: Any, patches: pytest.MonkeyPatch
) -> None:
    """Uvicorn cuts a request that is still open one second after the signal: the handler task is
    cancelled at whatever await it is in. Here: the hand-off to the queue."""
    hold = _Hold()

    async def _stuck(self: PrintQueue, *a: Any, **k: Any) -> UUID:
        await hold.wait()
        raise AssertionError("not reached")

    patches.setattr(PrintQueue, "submit_page_job", _stuck)
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        call = asyncio.create_task(env.job(previewed))
        await asyncio.wait_for(hold.reached.wait(), BOUND_S)
        assert set((await cell_states(_factory())).values()) == {"reserved"}

        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call

        async def freed() -> bool:
            return (
                await cell_states(_factory()) == {}
                and await states_of("archive") == {}
                and await _sheets() == []  # the new sheet goes last
            )

        await _until(freed)
        assert await _jobs() == {}


async def test_signal_after_the_hand_off_before_the_worker_took_the_job_prints_after_the_restart(
    router: Any, patches: pytest.MonkeyPatch
) -> None:
    """Two jobs for the one page printer: the first holds the worker (taken, not started), the
    second waits in the queue. The signal ends the worker; neither was sent. Their rows are
    ``queued`` with their cells ``reserved`` and their numbers ``pending``: the next start prints
    both onto their own cells."""
    hold = _Hold()

    async def _stuck(self: PageJobRunner, *a: Any, **k: Any) -> None:
        await hold.wait()

    patches.setattr(PageJobRunner, "run", _stuck)
    async with job_rig(router) as env:
        first = await env.preview_numbers(count=2)
        r1 = await env.job(first, count=2)
        assert r1.status_code == 202, r1.text
        await asyncio.wait_for(hold.reached.wait(), BOUND_S)  # the worker has taken job one
        second = [20010, 20011]
        r2 = await env.job(second, count=2)
        assert r2.status_code == 202, r2.text
        assert set(first).isdisjoint(second)

        await _signal(env)

        assert {j.state for j in (await _jobs()).values()} == {"queued"}
        assert set((await states_of("archive")).values()) == {"pending"}
    # The stop ended the first lifespan; nothing was sent, the rows wait.
    patches.undo()
    async with _next_start() as app:
        await _until(lambda: _all_jobs_are("done"))
        await _until(lambda: _all_numbers_are("printed"))
        assert set((await cell_states(_factory())).values()) == {"used"}
        assert len(_prints(app)) == 2


async def _all_numbers_are(state: str) -> bool:
    states = await states_of("archive")
    return bool(states) and set(states.values()) == {state}


async def test_signal_while_the_page_is_drawn_frees_the_cells_and_the_numbers_at_the_next_start(
    router: Any, patches: pytest.MonkeyPatch
) -> None:
    drawing, release = threading.Event(), threading.Event()

    def _draw(_payload: object) -> bytes:
        drawing.set()
        release.wait(BOUND_S)  # a thread cannot be cancelled: it is let go at the end
        return b"%PDF-1.4\n"

    patches.setattr("app.services.page_job_runner.render_page", _draw)
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        try:
            response = await env.job(previewed)
            assert response.status_code == 202, response.text
            assert await asyncio.to_thread(drawing.wait, BOUND_S), "the page was never drawn"
            (row,) = (await _jobs()).values()
            assert (row.state, (row.result or {}).get("phase")) == ("printing", "rendering")

            await _signal(env)
        finally:
            release.set()
    patches.undo()
    async with _next_start() as app:
        await _until(lambda: _all_jobs_are("failed"))
        (row,) = (await _jobs()).values()
        assert (row.error or "").startswith("not_started"), row.error
        assert await cell_states(_factory()) == {}, "the page never left: its cells are free"
        assert await states_of("archive") == {}, "the page never left: its numbers are free"
        assert not _prints(app)
        assert await _preview_at_next_start(env, app, 3) == previewed  # offered again


async def test_signal_while_the_page_is_sent_holds_the_cells_and_the_numbers_as_unknown(
    router: Any, patches: pytest.MonkeyPatch
) -> None:
    from app.printer_backends.ipp.client import IppClient

    hold = _Hold()

    async def _sending(self: IppClient, *_a: Any, **_k: Any) -> Any:
        await hold.wait()
        raise AssertionError("not reached")

    patches.setattr(IppClient, "print_job", _sending)
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        response = await env.job(previewed)
        assert response.status_code == 202, response.text
        await asyncio.wait_for(hold.reached.wait(), BOUND_S)
        (row,) = (await _jobs()).values()
        assert (row.state, (row.result or {}).get("phase")) == ("printing", "uploading")

        await _signal(env)
    patches.undo()
    async with _next_start() as app:
        await _until(lambda: _all_jobs_are("failed_restart"))
        assert set((await cell_states(_factory())).values()) == {"unconfirmed"}
        assert await states_of("archive") == dict.fromkeys(previewed, "printed")
        assert not _prints(app), "the next start must not send the page a second time"
        assert set(await _preview_at_next_start(env, app, 3)).isdisjoint(previewed)  # held


async def test_signal_between_mark_printing_and_the_phase_write_holds_numbers_that_never_left(
    router: Any, patches: pytest.MonkeyPatch
) -> None:
    """The row says ``printing`` and has no phase yet: nothing was drawn, nothing was sent. The
    next start cannot tell it from a page that may have printed and holds the numbers. That is the
    safe side, and a window of one write; the test pins what happens today."""
    from app.services.job_store_sqlite import SQLiteJobStore

    hold = _Hold()
    real = SQLiteJobStore.set_result

    async def _late(self: SQLiteJobStore, job_id: UUID, result: Any) -> Any:
        if not hold.reached.is_set():
            await hold.wait()
        return await real(self, job_id, result)

    patches.setattr(SQLiteJobStore, "set_result", _late)
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        assert (await env.job(previewed)).status_code == 202
        await asyncio.wait_for(hold.reached.wait(), BOUND_S)
        (row,) = (await _jobs()).values()
        assert row.state == "printing" and not (row.result or {}).get("phase")

        await _signal(env)
    patches.undo()
    async with _next_start():
        await _until(lambda: _all_jobs_are("failed_restart"))
        assert await states_of("archive") == dict.fromkeys(previewed, "printed")
