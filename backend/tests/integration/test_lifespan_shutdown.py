# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The real lifespan shutdown: bounded steps, and what a print cut off by it becomes (#151).

The real queue, runtime, outcome handler and SQLite; the printer is a fake that gets the upload
and never answers. Two things are shown:

* a step of the shutdown that fails, or does not end, is logged by name and cut; the later steps
  (``engine.dispose()`` first of them) still run, and the lifespan ends;
* a page job that the shutdown cut off while it was being sent is ``printing`` in the database
  after it. The next start settles it as outcome unknown: ``failed_restart``, its sheet cells
  ``unconfirmed``, its ASN numbers still held, and the printer is not sent the job a second time.

Every wait is bounded; the caps of the steps are made small where a step is made to hang.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from app import shutdown
from app.asn.numbers import held_numbers
from app.services import page_jobs
from app.services.printer_runtime import PrinterRuntime
from app.sheets import type_service as ts
from httpx import ASGITransport

from tests.helpers.asn import CONNECTION, RANGE, cell_states, reservation_states, seed_asn_job
from tests.helpers.fake_ipp_printer import FakeIppPrinter, HangingTransport
from tests.helpers.page_jobs import PDF, payload
from tests.integration.test_sheet_job_lifecycle import _app, _printer, _row, _until
from tests.unit.sheets.test_reservation import G48, KEY, _fields

BOUND_S = 30.0


@pytest.fixture(autouse=True)
def _stub_renderer(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A stub renderer; the handler registry is restored (the lifespan registers its own)."""
    monkeypatch.setitem(page_jobs._RENDERERS, "sheet_page", lambda _p: PDF)
    monkeypatch.setitem(page_jobs._HANDLERS, "sheet_page", page_jobs._NOOP)
    yield


def _factory() -> Any:
    import app.db.engine as eng

    return eng.async_session


async def _seed(pid: UUID) -> tuple[UUID, str, list[int]]:
    """A sheet page job's reserved ASN cells and their pending reservations; no job row yet."""
    async with _factory()() as s:
        await ts.create_type(s, _fields(), G48, actor="tester")
        # Fresh (not backdated): the orphan sweep of the first start leaves cells of the grace
        # period alone, as it does for the cells of a job that is about to be submitted.
        seeded = await seed_asn_job(
            s, KEY, job_id=uuid4(), job_state=None, age=timedelta(0), reservation_age=timedelta(0)
        )
    return seeded.job_id, seeded.sheet_code, seeded.numbers


# ----------------------------------------------------------------------------- bounded steps


@pytest.fixture
def dispose_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    from sqlalchemy.ext.asyncio import AsyncEngine

    calls: list[int] = []
    real = AsyncEngine.dispose

    async def _dispose(self: AsyncEngine, *args: Any, **kwargs: Any) -> None:
        calls.append(1)
        await real(self, *args, **kwargs)

    monkeypatch.setattr(AsyncEngine, "dispose", _dispose)
    return calls


async def test_a_failing_step_is_logged_by_name_and_the_later_steps_still_run(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, dispose_calls: list[int]
) -> None:
    from app.asn.connections import PaperlessConnections
    from app.services.cleanup_task import CleanupTask
    from app.sheets.grocy_sheet import GrocySheetLabels

    async def _boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("the step failed")

    monkeypatch.setattr(GrocySheetLabels, "cancel_pending", _boom)
    monkeypatch.setattr(CleanupTask, "stop", _boom)
    monkeypatch.setattr(PaperlessConnections, "aclose", _boom)
    app = _app(FakeIppPrinter())

    with caplog.at_level(logging.ERROR, logger=shutdown.__name__):
        async with asyncio.timeout(BOUND_S):
            async with app.router.lifespan_context(app):
                pass

    failed = [r.getMessage() for r in caplog.records if "failed" in r.getMessage()]
    for name in ("pending Grocy sheet labels", "cleanup task", "Paperless connections"):
        assert any(name in message for message in failed), (name, failed)
    assert dispose_calls == [1], "engine.dispose() did not run after the failed steps"


@pytest.mark.parametrize("hanging", ["printer runtime", "pending Grocy sheet labels"])
async def test_a_step_that_does_not_end_is_cut_and_the_hub_still_ends(
    hanging: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    dispose_calls: list[int],
) -> None:
    from app.sheets.grocy_sheet import GrocySheetLabels

    async def _hang(*_a: Any, **_k: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setitem(shutdown.STEP_CAPS_S, hanging, 0.3)
    target = PrinterRuntime if hanging == "printer runtime" else GrocySheetLabels
    method = "stop" if hanging == "printer runtime" else "cancel_pending"
    monkeypatch.setattr(target, method, _hang)
    app = _app(FakeIppPrinter())

    with caplog.at_level(logging.ERROR, logger=shutdown.__name__):
        async with asyncio.timeout(BOUND_S):  # a step without a cap hangs here
            async with app.router.lifespan_context(app):
                pass

    assert any(
        hanging in r.getMessage() and "ran out of time" in r.getMessage() for r in caplog.records
    )
    assert dispose_calls == [1]


async def test_the_shutdown_ends_the_picture_decode_thread() -> None:
    app = _app(FakeIppPrinter())

    async with asyncio.timeout(BOUND_S):
        async with app.router.lifespan_context(app):
            executor = app.state.image_service.decoder._executor

    with pytest.raises(RuntimeError):
        executor.submit(int)


# ------------------------------------------------------------ a print cut off by the shutdown


@pytest.mark.parametrize("step_is_cut", [False, True], ids=["orderly stop", "runtime step cut"])
async def test_a_page_job_cut_off_by_the_shutdown_is_recovered_as_unknown_and_keeps_its_numbers(
    step_is_cut: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = await _printer()
    jid, code, numbers = await _seed(pid)
    fake = FakeIppPrinter(job_script=[9])
    first = _app(fake)
    hanging = HangingTransport(ASGITransport(app=fake), hang_on="Print-Job")
    first.state.ipp_transport_factory = lambda _uri: hanging
    real_stop = PrinterRuntime.stop

    async def _hang(self: PrinterRuntime) -> None:
        await asyncio.Event().wait()

    with monkeypatch.context() as cut:
        if step_is_cut:  # the runtime's own stop never ends: only the cap of the step cuts it
            cut.setitem(shutdown.STEP_CAPS_S, "printer runtime", 0.3)
            cut.setattr(PrinterRuntime, "stop", _hang)
        cm = first.router.lifespan_context(first)
        await cm.__aenter__()
        try:
            await first.state.print_queue.submit_page_job(
                pid,
                payload("sheet_page", sheet_code=code),
                api_key_id=None,
                source_ip=None,
                job_id=jid,
            )
            async with asyncio.timeout(BOUND_S):
                await hanging.reached.wait()  # the document is at the printer, no answer comes
        finally:
            async with asyncio.timeout(BOUND_S):  # the shutdown ends although the upload does not
                await cm.__aexit__(None, None, None)
    try:
        # What the shutdown left: the job is with the printer, nothing is settled (the cells are
        # reserved, the numbers pending): the hub did not claim "printed" or "never printed".
        assert (await _row(jid)).state == "printing"
        assert set((await cell_states(_factory())).values()) == {"reserved"}
        assert set((await reservation_states(_factory())).values()) == {"pending"}

        # The next start: outcome unknown, the numbers stay held, nothing is sent a second time.
        restarted = FakeIppPrinter(job_script=[9])
        second = _app(restarted)
        async with second.router.lifespan_context(second):
            await _until(_is_failed_restart(jid))
            await _until(_all_cells("unconfirmed"))

        assert (await _row(jid)).state == "failed_restart"
        assert set((await reservation_states(_factory())).values()) == {"printed"}
        async with _factory()() as s:
            assert set(numbers) <= await held_numbers(s, CONNECTION, RANGE)
        assert "Print-Job" not in [r.operation for r in restarted.received]
    finally:
        if step_is_cut:  # the cut step left its workers running: end them for real
            await real_stop(first.state.printer_runtime)


async def test_the_stop_signal_closes_the_queue_to_new_prints() -> None:
    """The lifespan wires the watch to the queue: the signal is what begins the drain."""
    app = _app(FakeIppPrinter())
    async with app.router.lifespan_context(app):
        queue, watch = app.state.print_queue, app.state.shutdown_watch
        assert not queue.draining

        watch.trigger()
        await asyncio.wait_for(watch.wait(), BOUND_S)

        assert queue.draining
        assert watch.signalled_at is not None


async def test_a_failed_startup_puts_the_signal_handlers_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The wrapper is installed before the startup work: a startup that fails must not leave it."""
    import signal

    import app.main as main
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app="app.main:app"))
    saved = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    for sig in saved:
        signal.signal(sig, server.handle_exit)

    async def _fail() -> None:
        raise RuntimeError("the migration failed")

    monkeypatch.setattr(main, "run_migrations", _fail)
    app = _app(FakeIppPrinter())
    try:
        with pytest.raises(RuntimeError, match="migration failed"):
            async with app.router.lifespan_context(app):
                pass
        assert signal.getsignal(signal.SIGTERM) == server.handle_exit
        assert signal.getsignal(signal.SIGINT) == server.handle_exit
    finally:
        for sig, handler in saved.items():
            signal.signal(sig, handler)


async def test_a_page_job_cut_off_while_it_is_drawn_never_reached_the_printer_and_frees_its_cells(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The page is drawn before it is uploaded. A stop that lands while it is drawn cut off nothing
    the printer saw: the row says so (``phase: rendering``), and the next start ends the job as
    "not started": the cells are free and the numbers go back to the series, not "unconfirmed"
    and "held" as for a page that may have printed (1.9.0 P4, #151)."""
    pid = await _printer()
    jid, code, numbers = await _seed(pid)
    drawing, release = threading.Event(), threading.Event()

    def _draw(_payload: object) -> bytes:
        drawing.set()
        release.wait(BOUND_S)  # a thread cannot be cancelled: it is let go at the end
        return PDF

    monkeypatch.setitem(page_jobs._RENDERERS, "sheet_page", _draw)
    fake = FakeIppPrinter(job_script=[9])
    first = _app(fake)
    cm = first.router.lifespan_context(first)
    await cm.__aenter__()
    try:
        await first.state.print_queue.submit_page_job(
            pid, payload("sheet_page", sheet_code=code), api_key_id=None, source_ip=None, job_id=jid
        )
        assert await asyncio.to_thread(drawing.wait, BOUND_S), "the page was never drawn"
    finally:
        async with asyncio.timeout(BOUND_S):
            await cm.__aexit__(None, None, None)
        release.set()

    row = await _row(jid)
    assert (row.state, (row.result or {}).get("phase")) == ("printing", "rendering")
    assert "Print-Job" not in [r.operation for r in fake.received]

    restarted = FakeIppPrinter(job_script=[9])
    second = _app(restarted)
    async with second.router.lifespan_context(second):
        await _until(_is_state(jid, "failed"))

    row = await _row(jid)
    assert (row.error or "").startswith("not_started"), row.error
    assert await cell_states(_factory()) == {}, "the cells of a page that never left are free"
    assert await reservation_states(_factory()) == {}
    async with _factory()() as s:
        assert not set(numbers) & await held_numbers(s, CONNECTION, RANGE)
    assert "Print-Job" not in [r.operation for r in restarted.received]


def _is_state(jid: UUID, state: str) -> Any:
    async def _check() -> bool:
        return (await _row(jid)).state == state

    return _check


def _is_failed_restart(jid: UUID) -> Any:
    async def _check() -> bool:
        return (await _row(jid)).state == "failed_restart"

    return _check


def _all_cells(state: str) -> Any:
    async def _check() -> bool:
        states = set((await cell_states(_factory())).values())
        return states == {state}

    return _check
