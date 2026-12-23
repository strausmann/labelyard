# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The hub learns that it is told to stop, so open event streams can end themselves (#151).

Uvicorn waits for every open connection before it starts the lifespan shutdown, and an event
stream is open until it idles out (300 s). The hub chains onto uvicorn's own SIGTERM/SIGINT
handler: the signal sets a flag the streams wait on, and still reaches uvicorn untouched.
"""

from __future__ import annotations

import asyncio
import signal
import threading
from collections.abc import Iterator

import pytest
import uvicorn
from app.shutdown import ShutdownWatch

BOUND_S = 10.0


@pytest.fixture(autouse=True)
def _keep_signal_handlers() -> Iterator[None]:
    saved = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    yield
    for sig, handler in saved.items():
        signal.signal(sig, handler)


def _server() -> uvicorn.Server:
    return uvicorn.Server(uvicorn.Config(app="app.main:app"))


async def test_trigger_wakes_a_waiter_and_sets_the_flag() -> None:
    watch = ShutdownWatch()
    waiter = asyncio.create_task(watch.wait())
    await asyncio.sleep(0)
    assert not watch.is_set and not waiter.done()

    watch.trigger()

    await asyncio.wait_for(waiter, BOUND_S)
    assert watch.is_set


async def test_trigger_from_another_thread_wakes_a_waiter() -> None:
    watch = ShutdownWatch()
    waiter = asyncio.create_task(watch.wait())

    await asyncio.to_thread(watch.trigger)

    await asyncio.wait_for(waiter, BOUND_S)


def test_a_trigger_after_the_loop_is_gone_does_not_raise() -> None:
    loop = asyncio.new_event_loop()

    async def make() -> ShutdownWatch:
        return ShutdownWatch()

    watch = loop.run_until_complete(make())
    loop.close()

    watch.trigger()  # a late signal must not turn a clean stop into a traceback


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
async def test_a_signal_sets_the_watch_and_still_reaches_uvicorn(sig: signal.Signals) -> None:
    server = _server()
    signal.signal(sig, server.handle_exit)
    watch = ShutdownWatch()
    restore = watch.follow_uvicorn_signals()
    try:
        signal.raise_signal(sig)
        await asyncio.wait_for(watch.wait(), BOUND_S)
        assert server.should_exit, "uvicorn did not get the signal"
    finally:
        restore()
    assert signal.getsignal(sig) == server.handle_exit  # uvicorn's own handler is back


async def test_a_handler_that_is_not_uvicorns_is_left_alone() -> None:
    """Only under uvicorn: a test run, a worker of another server, a plain script keep theirs."""

    def other(_sig: int, _frame: object) -> None: ...

    signal.signal(signal.SIGTERM, other)
    watch = ShutdownWatch()

    restore = watch.follow_uvicorn_signals()
    restore()

    assert signal.getsignal(signal.SIGTERM) is other
    assert not watch.is_set


async def test_restore_leaves_a_handler_somebody_else_installed_after_us() -> None:
    server = _server()
    signal.signal(signal.SIGTERM, server.handle_exit)
    watch = ShutdownWatch()
    restore = watch.follow_uvicorn_signals()

    def later(_sig: int, _frame: object) -> None: ...

    signal.signal(signal.SIGTERM, later)
    restore()

    assert signal.getsignal(signal.SIGTERM) is later


async def test_following_from_a_worker_thread_changes_nothing_and_does_not_raise() -> None:
    server = _server()
    signal.signal(signal.SIGTERM, server.handle_exit)
    watch = ShutdownWatch()
    outcome: list[object] = []

    def follow() -> None:
        restore = watch.follow_uvicorn_signals()  # signal.signal would raise off the main thread
        restore()
        outcome.append(signal.getsignal(signal.SIGTERM))

    thread = threading.Thread(target=follow)
    thread.start()
    await asyncio.to_thread(thread.join, BOUND_S)

    assert outcome == [server.handle_exit]
