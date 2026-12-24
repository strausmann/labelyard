# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the stop does to a page job, by the phase it is in (1.9.0 P4, #151).

``PrintQueue.stop`` cuts a page worker at once, except while its document is being **uploaded**:
a cut there is the one that costs something (the printer drops an upload cut in the middle, but a
cut after the last byte is printed, and the hub cannot tell, so the cells are ``unconfirmed`` and
the numbers held). So a job in ``uploading`` is given the wait the tape jobs get (the existing
deadline, no time added), and is cut when the document is out. ``rendering`` (nothing reached the
printer) and ``tracking`` (the printer holds the job; the next start resumes it) are cut at once.

Every test holds one operation shut and proves the order: what the row says after the stop. No
duration is asserted; a hang ends in the bound of ``tests/helpers/bounds.py``.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from app.models.job import JobState as DbJobState
from app.printer_backends.ipp.client import IppClient
from app.printer_backends.ipp.codec import decode
from app.services.job_store import MemoryJobStore
from app.services.page_job_runner import PageJobRunner
from app.services.page_jobs import IppPagePrinter
from app.services.print_queue import PrintQueue
from app.services.producers.ipp_status_producer import IppPrinterState

from tests.helpers.bounds import HANG_BOUND_S
from tests.helpers.fake_ipp_printer import _OPERATION_NAMES, FAKE_URI, FakeIppPrinter
from tests.helpers.page_jobs import RecordingHandler, payload, registered

pytestmark = pytest.mark.asyncio


class _Held(httpx.AsyncBaseTransport):
    """The named operation reaches the printer and its answer waits for the test."""

    def __init__(self, inner: httpx.AsyncBaseTransport, hold: str) -> None:
        self.inner = inner
        self.hold = hold
        self.reached = asyncio.Event()
        self.release = asyncio.Event()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = await request.aread()
        message, _document = decode(body)
        if _OPERATION_NAMES.get(message.code) == self.hold:
            self.reached.set()
            await self.release.wait()
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self.inner.aclose()


@dataclass
class _Env:
    queue: PrintQueue
    store: MemoryJobStore
    page: IppPagePrinter
    fake: FakeIppPrinter
    runner: PageJobRunner

    async def row(self, job_id: UUID) -> Any:
        row = await self.store.get(job_id)
        assert row is not None
        return row

    async def submit(self) -> UUID:
        return await self.queue.submit_page_job(
            self.page.id, payload(), api_key_id=None, source_ip=None
        )

    async def until(self, predicate: Callable[[], Any]) -> None:
        async with asyncio.timeout(HANG_BOUND_S):
            while True:
                value = predicate()
                if asyncio.iscoroutine(value):
                    value = await value
                if value:
                    return
                await asyncio.sleep(0.005)


@asynccontextmanager
async def _env(
    hold: str | None = None,
    *,
    job_script: list[int] | None = None,
) -> AsyncIterator[tuple[_Env, _Held | None]]:
    fake = FakeIppPrinter(job_script=job_script or [3, 3, 3, 3, 9])
    inner = httpx.ASGITransport(app=fake)
    held = _Held(inner, hold) if hold is not None else None
    client = IppClient(FAKE_URI, transport=held or inner)
    page = IppPagePrinter(id=uuid4(), client=client, state=IppPrinterState())
    store = MemoryJobStore()
    runner = PageJobRunner(
        store=store,
        notify=lambda *a: queue._notify_page_change(*a),
        poll_interval_s=0.005,
        max_backoff_s=0,
    )
    queue = PrintQueue([], store=store, page_printers=[page], page_runner=runner)
    await queue.start()
    try:
        yield _Env(queue, store, page, fake, runner), held
    finally:
        await queue.stop(timeout_s=1.0)


@pytest.fixture
def handler() -> Any:
    with registered(RecordingHandler()) as h:
        yield h


# ----------------------------------------------------------------------------- uploading


async def test_a_page_job_being_uploaded_is_waited_for_and_cut_when_the_document_is_out(
    handler: RecordingHandler,
) -> None:
    """The printer answers the upload only when the test lets it. The stop is called before: it
    does not cut the worker at once (the job row would still say ``uploading`` with no printer
    job id), it waits, the answer comes, the printer's job id is stored, and only then is the
    worker cut (tracking resumes at the next start by that id)."""
    async with _env("Print-Job") as (env, held):
        assert held is not None
        job_id = await env.submit()
        async with asyncio.timeout(HANG_BOUND_S):
            await held.reached.wait()
        assert (await env.row(job_id)).result["phase"] == "uploading"

        stopping = asyncio.create_task(env.queue.stop(timeout_s=HANG_BOUND_S))
        await asyncio.sleep(0)  # the stop runs up to its first wait: the decision is made
        held.release.set()
        async with asyncio.timeout(HANG_BOUND_S):
            await stopping

        row = await env.row(job_id)
        assert row.state == DbJobState.PRINTING.value  # the printer holds it: tracking resumes
        assert row.result["phase"] == "tracking"
        assert isinstance(row.result["ipp_job_id"], int)


async def test_an_upload_that_outlives_the_wait_is_cut_at_the_deadline_and_stays_unknown(
    handler: RecordingHandler,
) -> None:
    """The deadline is the same one the tape jobs get (``timeout_s``): the answer never comes, the
    stop ends at it, and the row keeps ``phase: uploading``, which the next start settles as
    unknown (``PrintQueue._recover_in_flight_page_jobs``)."""
    async with _env("Print-Job") as (env, held):
        assert held is not None
        job_id = await env.submit()
        async with asyncio.timeout(HANG_BOUND_S):
            await held.reached.wait()

        async with asyncio.timeout(HANG_BOUND_S):
            await env.queue.stop(timeout_s=0.05)

        row = await env.row(job_id)
        assert row.state == DbJobState.PRINTING.value
        assert row.result["phase"] == "uploading"
        assert "ipp_job_id" not in row.result
        held.release.set()  # let the cancelled call end


async def test_an_upload_that_the_printer_refuses_ends_the_job_and_the_stop_with_it(
    handler: RecordingHandler,
) -> None:
    """The wait is for the upload, not for the deadline: a refused document ends the job
    (``failed``, never started) and the stop does not wait any longer for it."""
    async with _env("Print-Job") as (env, held):
        assert held is not None
        env.fake.print_status = 0x0400  # client-error-bad-request: a refusal before any byte
        job_id = await env.submit()
        async with asyncio.timeout(HANG_BOUND_S):
            await held.reached.wait()
        stopping = asyncio.create_task(env.queue.stop(timeout_s=HANG_BOUND_S))
        await asyncio.sleep(0)
        held.release.set()
        async with asyncio.timeout(HANG_BOUND_S):
            await stopping

        row = await env.row(job_id)
        assert row.state == DbJobState.FAILED.value


# ----------------------------------------------------------------------------- the other phases


async def test_a_page_job_being_drawn_is_cut_at_once() -> None:
    """Nothing reached the printer: waiting gains nothing. The page is drawn in a thread that
    does not end until the test lets it; the stop (with a bound far above any honest run) returns
    while it still draws, and the row says ``rendering``."""
    drawing, release = threading.Event(), threading.Event()

    def _draw(_payload: object) -> bytes:
        drawing.set()
        release.wait(HANG_BOUND_S)
        return b"%PDF-1.4\n"

    with registered(RecordingHandler(), render=_draw):
        async with _env() as (env, _held):
            job_id = await env.submit()
            try:
                assert await asyncio.to_thread(drawing.wait, HANG_BOUND_S)
                async with asyncio.timeout(HANG_BOUND_S / 6):
                    await env.queue.stop(timeout_s=HANG_BOUND_S)
                row = await env.row(job_id)
                assert row.state == DbJobState.PRINTING.value
                assert row.result["phase"] == "rendering"
            finally:
                release.set()


async def test_a_page_job_being_tracked_is_cut_at_once(handler: RecordingHandler) -> None:
    """The printer holds the job for minutes; the next start resumes the tracking by its id. The
    stop returns while the printer still has the job."""
    async with _env(job_script=[3]) as (env, _held):  # the job stays pending for ever
        job_id = await env.submit()
        await env.until(lambda: _is_tracking(env, job_id))

        async with asyncio.timeout(HANG_BOUND_S / 6):
            await env.queue.stop(timeout_s=HANG_BOUND_S)

        row = await env.row(job_id)
        assert row.state == DbJobState.PRINTING.value
        assert row.result["phase"] == "tracking"


async def _is_tracking(env: _Env, job_id: UUID) -> bool:
    row = await env.store.get(job_id)
    return row is not None and (row.result or {}).get("phase") == "tracking"


# ----------------------------------------------------------------------------- M-1: no signal


async def test_stop_closes_the_gate_itself_when_no_signal_wrapper_is_installed() -> None:
    """The drain gate is set by the stop signal. A stop that did not come from SIGTERM (another
    launcher, a test, a second lifespan) must refuse new prints from the start of ``stop`` all
    the same; the gate stays closed after it."""
    async with _env() as (env, _held):
        assert env.queue.draining is False

        await env.queue.stop(timeout_s=1.0)

        assert env.queue.draining is True


# ----------------------------------------------------------------------------- M-2: taken before


async def test_a_page_job_taken_before_the_signal_does_not_start_after_it(
    handler: RecordingHandler,
) -> None:
    """The worker took the job and asked the printer for its status (the pre-flight, an IPP
    request); the signal came while the printer was answering. The page must not be drawn and
    sent: the job stays ``queued`` and prints after the restart."""
    async with _env("Get-Printer-Attributes") as (env, held):
        assert held is not None
        returned = asyncio.Event()
        run = env.runner.run

        async def watched(*args: Any, **kwargs: Any) -> None:
            try:
                await run(*args, **kwargs)
            finally:
                returned.set()

        env.runner.run = watched  # type: ignore[method-assign]
        job_id = await env.submit()
        async with asyncio.timeout(HANG_BOUND_S):
            await held.reached.wait()  # the pre-flight is under way

        env.queue.begin_drain()
        held.release.set()
        async with asyncio.timeout(HANG_BOUND_S):
            await returned.wait()  # the runner is done with the job, one way or the other
        await env.queue.stop(timeout_s=1.0)

        row = await env.row(job_id)
        assert row.state == DbJobState.QUEUED.value
        assert "Print-Job" not in [r.operation for r in env.fake.received]
