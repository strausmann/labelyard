# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""From the moment of SIGTERM no new print starts, on any path (1.9.0 P4, #151).

``PrintQueue.begin_drain`` is the gate: every way into the queue refuses with ``HubStoppingError``
(HTTP 503 ``hub_stopping``), and a worker takes nothing more from its queue. What waits stays
``queued`` in the store and prints after the restart: it is neither lost nor recorded as
"may have printed". A job cut off in the middle of its send is "unknown"; one that surely never
reached the printer ends ``failed`` / ``not_started``.

Orders are made with events and barriers; there is no sleep.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from app.models.job import Job as DbJob
from app.services.errors import HubStoppingError
from app.services.job_lifecycle import JobState
from app.services.job_store import MemoryJobStore
from app.services.page_job_runner import PageJobRunner
from app.services.page_jobs import IppPagePrinter, PageJob
from app.services.print_queue import PrintQueue
from PIL import Image

from tests.helpers.page_jobs import payload

PRINTER_ID = UUID("dddddddd-0000-0000-0000-000000000001")
BOUND_S = 10.0


def _image() -> Image.Image:
    return Image.new("1", (300, 76))


def _store() -> AsyncMock:
    store = AsyncMock(spec=MemoryJobStore)
    store.mark_interrupted.return_value = 0
    store.list_pending.return_value = []
    store.mark_printing.return_value = True
    return store


def _printer() -> MagicMock:
    printer = MagicMock()
    printer.id = PRINTER_ID
    printer.print_image = AsyncMock(return_value=None)
    return printer


# ----------------------------------------------------------------------------- the gate


def _tape_entries(queue: PrintQueue) -> dict[str, Callable[[], Awaitable[object]]]:
    return {
        "submit": lambda: queue.submit(PRINTER_ID, _image(), tape_mm=12),
        "submit_with_id": lambda: queue.submit_with_id(uuid4(), PRINTER_ID, _image(), tape_mm=12),
        "enqueue_batch": lambda: queue.enqueue_batch(
            printer_id=PRINTER_ID, images=[_image()], job_ids=[uuid4()], tape_mm=12, options={}
        ),
        "enqueue_persisted": lambda: queue.enqueue_persisted(
            DbJob(id=uuid4(), printer_id=PRINTER_ID, template_key=None, payload={})
        ),
        "confirm_run": lambda: queue.confirm_run(uuid4()),
        "reprint_from": lambda: queue.reprint_from(uuid4(), 1),
        "submit_page_job": lambda: queue.submit_page_job(
            PRINTER_ID, payload(), api_key_id=None, source_ip=None
        ),
        "submit_stored_page_job": lambda: queue.submit_stored_page_job(
            PRINTER_ID, payload(), api_key_id=None, job_id=uuid4()
        ),
    }


@pytest.mark.parametrize(
    "entry",
    [
        "submit",
        "submit_with_id",
        "enqueue_batch",
        "enqueue_persisted",
        "confirm_run",
        "reprint_from",
        "submit_page_job",
        "submit_stored_page_job",
    ],
)
async def test_every_way_into_the_queue_refuses_once_the_drain_began(entry: str) -> None:
    queue = PrintQueue([_printer()], store=_store())
    await queue.start()
    try:
        queue.begin_drain()

        with pytest.raises(HubStoppingError):
            await _tape_entries(queue)[entry]()

        assert not queue._jobs, "a refused submit left a job behind"
        assert queue._queues[PRINTER_ID].qsize() == 0
    finally:
        await queue.stop(timeout_s=1.0)


def test_the_entries_of_the_queue_that_print_are_all_covered_by_the_gate_test() -> None:
    """GUARD: a source scan, so it sees text, not behaviour. A new public ``submit*`` / ``enqueue*``
    method of the queue must be added to ``_tape_entries`` above (and gated), or this fails. Why
    no behavioural test: the entries have different arguments and no common entry point to call."""
    import inspect

    names = {
        name
        for name, member in inspect.getmembers(PrintQueue, inspect.iscoroutinefunction)
        if not name.startswith("_") and name.startswith(("submit", "enqueue", "confirm", "reprint"))
    }

    covered = set(_tape_entries(PrintQueue([], store=_store())))

    assert names == covered, f"public queue entries without a gate test: {sorted(names ^ covered)}"


async def test_begin_drain_is_idempotent_and_reported() -> None:
    queue = PrintQueue([_printer()], store=_store())
    assert queue.draining is False

    queue.begin_drain()
    queue.begin_drain()

    assert queue.draining is True


async def test_a_refusal_is_the_registered_stop_error_with_a_fixed_text() -> None:
    queue = PrintQueue([_printer()], store=_store())
    queue.begin_drain()

    with pytest.raises(HubStoppingError) as caught:
        await queue.submit(PRINTER_ID, _image(), tape_mm=12)

    assert "stopping" in str(caught.value).lower()


# ----------------------------------------------------------------------------- the workers


async def test_a_queued_tape_job_is_not_started_after_the_drain_began() -> None:
    """Job 1 is printing, job 2 waits: SIGTERM, job 1 finishes, job 2 is not taken. It stays
    ``queued`` (in memory and in the store) and prints after the restart."""
    store = _store()
    printer = _printer()
    started = asyncio.Event()
    release = asyncio.Event()
    prints: list[int] = []

    async def _print(_image: Image.Image, *, tape_mm: int, **_kw: object) -> None:
        prints.append(tape_mm)
        started.set()
        await release.wait()

    printer.print_image = _print
    queue = PrintQueue([printer], store=store)
    await queue.start()
    first = await queue.submit(PRINTER_ID, _image(), tape_mm=12)
    second = await queue.submit(PRINTER_ID, _image(), tape_mm=12)
    await asyncio.wait_for(started.wait(), BOUND_S)

    queue.begin_drain()
    release.set()
    await asyncio.wait_for(queue.wait_for_job(first, timeout_s=BOUND_S), BOUND_S)
    await queue.stop(timeout_s=BOUND_S)

    assert len(prints) == 1, "the second job was started after the drain began"
    assert (await queue.get(second)).state == JobState.QUEUED
    store.mark_printing.assert_awaited_once_with(UUID(first))
    store.mark_failed.assert_not_awaited()
    store.mark_failed_restart.assert_not_awaited()


async def test_a_queued_tape_batch_is_not_started_after_the_drain_began() -> None:
    store = _store()
    printer = _printer()
    started = asyncio.Event()
    release = asyncio.Event()

    async def _print(_image: Image.Image, *, tape_mm: int, **_kw: object) -> None:
        started.set()
        await release.wait()

    printer.print_image = _print
    printer.print_images = AsyncMock(return_value=None)
    queue = PrintQueue([printer], store=store)
    await queue.start()
    first = await queue.submit(PRINTER_ID, _image(), tape_mm=12)
    await queue.enqueue_batch(
        printer_id=PRINTER_ID, images=[_image(), _image()], job_ids=[uuid4(), uuid4()],
        tape_mm=12, options={},
    )  # fmt: skip
    await asyncio.wait_for(started.wait(), BOUND_S)

    queue.begin_drain()
    release.set()
    await asyncio.wait_for(queue.wait_for_job(first, timeout_s=BOUND_S), BOUND_S)
    await queue.stop(timeout_s=BOUND_S)

    printer.print_images.assert_not_awaited()
    store.mark_failed.assert_not_awaited()
    store.mark_failed_restart.assert_not_awaited()


async def test_a_page_job_taken_after_the_drain_began_is_left_queued() -> None:
    """The page worker takes the item and leaves it: the runner is never asked to send it."""
    store = MemoryJobStore()
    page = MagicMock(spec=IppPagePrinter)
    page.id = uuid4()
    runner = MagicMock(spec=PageJobRunner)
    runner.run = AsyncMock()
    queue = PrintQueue([], store=store, page_printers=[page], page_runner=runner)
    await queue.start()
    queue.begin_drain()
    job_id = uuid4()
    page_payload = payload()
    await store.save_queued(
        DbJob(
            id=job_id,
            printer_id=page.id,
            template_key=None,
            payload=page_payload.model_dump(mode="json"),
        )
    )
    job = queue._new_page_job(job_id, page.id, page_payload)
    items = queue._queues[page.id]
    items.put_nowait(PageJob(job=job, payload=page_payload))
    while not items.empty():  # the worker takes it: a yield, not a wait
        await asyncio.sleep(0)

    await queue.stop(timeout_s=BOUND_S)

    runner.run.assert_not_awaited()
    assert job.state == JobState.QUEUED
    row = await store.get(job_id)
    assert row is not None and row.state == "queued"


# ----------------------------------------------------------------------------- what was cut off


class _Gate:
    """A store write that waits for the test, so the stop can land inside it."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def mark_printing(self, *_a: object, **_k: object) -> bool:
        self.entered.set()
        await self.release.wait()
        return True


async def test_a_job_cut_off_before_it_reached_the_printer_is_not_started_not_unknown() -> None:
    """The in-memory job turns PRINTING before ``mark_printing`` and the image open. A stop that
    lands there cut off nothing the printer saw: ``failed`` / ``not_started``, never the "may have
    printed" of ``failed_restart`` (the job page would tell the operator to look at the printer)."""
    store = _store()
    gate = _Gate()
    store.mark_printing.side_effect = gate.mark_printing
    printer = _printer()
    queue = PrintQueue([printer], store=store)
    await queue.start()
    job_id = await queue.submit(PRINTER_ID, _image(), tape_mm=12)
    await asyncio.wait_for(gate.entered.wait(), BOUND_S)

    await queue.stop(timeout_s=0.05)

    printer.print_image.assert_not_awaited()
    job = await queue.get(job_id)
    assert job.state == JobState.FAILED
    assert job.error_code == "not_started"
    store.mark_failed.assert_awaited_once_with(UUID(job_id), "not_started: shutdown")
    store.mark_failed_restart.assert_not_awaited()


async def test_a_job_cut_off_inside_the_send_is_unknown_and_says_so_everywhere() -> None:
    """Entered ``print_image`` and no way to tell: the row says ``outcome_unknown`` and so does the
    in-memory job and its event (not the old "stopped before the job was printed")."""
    store = _store()
    printer = _printer()
    entered = asyncio.Event()

    async def _print(_image: Image.Image, *, tape_mm: int, **_kw: object) -> None:
        entered.set()
        await asyncio.Event().wait()

    printer.print_image = _print
    queue = PrintQueue([printer], store=store)
    await queue.start()
    job_id = await queue.submit(PRINTER_ID, _image(), tape_mm=12)
    await asyncio.wait_for(entered.wait(), BOUND_S)

    await queue.stop(timeout_s=0.05)

    job = await queue.get(job_id)
    assert job.state == JobState.FAILED
    assert job.error_code == "outcome_unknown"
    store.mark_failed_restart.assert_awaited_once_with(UUID(job_id), "outcome_unknown: shutdown")


class _Backend:
    """A printer that reports whether its send began (what ``TapeSendState`` knows)."""

    def __init__(self, begun: bool) -> None:
        self.id = PRINTER_ID
        self._begun = begun
        self.entered = asyncio.Event()

    def send_began(self) -> bool:
        return self._begun

    async def print_image(self, image: Image.Image, *, tape_mm: int, **kw: object) -> None:
        self.entered.set()
        await asyncio.Event().wait()

    async def print_images(self, images: list[Image.Image], *, tape_mm: int, **kw: object) -> None:
        await asyncio.Event().wait()


@pytest.mark.parametrize(
    ("begun", "code", "restart_writes"),
    [(False, "not_started", 0), (True, "outcome_unknown", 1)],
    ids=["preflight-not-finished", "send-begun"],
)
async def test_a_backend_that_knows_decides_whether_the_cut_job_may_have_printed(
    begun: bool, code: str, restart_writes: int
) -> None:
    """Inside ``print_image`` the SNMP preflight comes before the send: a stop that lands in it
    cut off nothing. The backend says so (``send_began``); a printer that cannot say counts as
    "may have printed" (when in doubt: unknown)."""
    store = _store()
    backend = _Backend(begun)
    queue = PrintQueue([backend], store=store)
    await queue.start()
    job_id = await queue.submit(PRINTER_ID, _image(), tape_mm=12)
    await asyncio.wait_for(backend.entered.wait(), BOUND_S)

    await queue.stop(timeout_s=0.05)

    assert (await queue.get(job_id)).error_code == code
    assert store.mark_failed_restart.await_count == restart_writes


# ----------------------------------------------------------------------------- N-6: a worker's end


async def test_a_worker_that_died_of_its_own_error_is_logged_at_stop(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """``stop()`` reads a finished worker's exception only to silence the warning; the error must
    still reach the log (it is the only trace of a worker that crashed)."""
    store = _store()
    store.mark_failed.side_effect = RuntimeError("the store failed")
    printer = _printer()
    printer.print_image = AsyncMock(side_effect=RuntimeError("the printer failed"))
    queue = PrintQueue([printer], store=store)
    await queue.start()
    await queue.submit(PRINTER_ID, _image(), tape_mm=12)
    worker = queue._workers[PRINTER_ID]
    await asyncio.wait({worker}, timeout=BOUND_S)
    assert worker.done() and not worker.cancelled(), "the premise: the worker crashed"

    with caplog.at_level(logging.WARNING, logger="app.services.print_queue"):
        await queue.stop(timeout_s=1.0)

    messages = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert any("worker" in m and "RuntimeError" in m for m in messages), messages
