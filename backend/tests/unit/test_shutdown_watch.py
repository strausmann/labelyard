# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The hub learns that it is told to stop, so open event streams can end themselves (#151).

Uvicorn waits for every open connection before it starts the lifespan shutdown, and an event
stream is open until it idles out (300 s). The hub chains onto uvicorn's own SIGTERM/SIGINT
handler: the signal sets a flag the streams wait on, and still reaches uvicorn untouched.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import threading
from collections.abc import Iterator

import pytest
import uvicorn
from app import shutdown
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


# ----------------------------------------------------------------------------- the deadline anchor


async def test_the_moment_of_the_signal_is_kept_and_not_moved_by_a_second_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [100.0]
    monkeypatch.setattr(shutdown, "monotonic", lambda: clock[0])
    watch = ShutdownWatch()
    assert watch.signalled_at is None

    watch.trigger()
    clock[0] = 103.5
    watch.trigger()  # a second SIGTERM or an impatient SIGINT

    assert watch.signalled_at == 100.0


async def test_the_moment_is_known_before_the_loop_runs_the_callbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``trigger`` may run in a signal handler: the time is taken there, not when the loop gets
    around to the callbacks, or a busy loop would give the print more time than it is allowed."""
    monkeypatch.setattr(shutdown, "monotonic", lambda: 7.0)
    watch = ShutdownWatch()

    watch.trigger()

    assert watch.signalled_at == 7.0
    assert not watch.is_set  # the event is set by the loop, one step later


async def test_a_callback_runs_on_the_loop_when_the_signal_arrives() -> None:
    watch = ShutdownWatch()
    fired = asyncio.Event()
    watch.on_signal(fired.set)
    assert not fired.is_set()

    watch.trigger()

    await asyncio.wait_for(fired.wait(), BOUND_S)
    assert watch.is_set


async def test_a_callback_registered_after_the_signal_runs_at_once() -> None:
    watch = ShutdownWatch()
    watch.trigger()
    await asyncio.wait_for(watch.wait(), BOUND_S)
    calls: list[str] = []

    watch.on_signal(lambda: calls.append("late"))

    assert calls == ["late"]


async def test_a_failing_callback_is_logged_and_the_others_still_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    watch = ShutdownWatch()
    calls: list[str] = []

    def boom() -> None:
        raise RuntimeError("the callback failed")

    watch.on_signal(boom)
    watch.on_signal(lambda: calls.append("second"))

    with caplog.at_level(logging.ERROR, logger="app.shutdown"):
        watch.trigger()
        await asyncio.wait_for(watch.wait(), BOUND_S)

    assert calls == ["second"]
    assert any("boom" in r.getMessage() or "callback" in r.getMessage() for r in caplog.records)
    assert watch.is_set, "the flag the streams wait on is set even when a callback fails"


async def test_a_failing_gate_says_what_it_means_at_error_level(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Review of the join, N-2: a drain gate that raised leaves the gate open and the streams are
    closed all the same; the line that is left must say that, not only that a callback failed."""
    watch = ShutdownWatch()

    def begin_drain() -> None:
        raise RuntimeError("the gate failed")

    watch.on_signal(begin_drain, if_it_fails="no print is refused from now on")

    with caplog.at_level(logging.ERROR, logger="app.shutdown"):
        watch.trigger()
        await asyncio.wait_for(watch.wait(), BOUND_S)

    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert any("no print is refused from now on" in r.getMessage() for r in errors), caplog.text
    assert any("begin_drain" in r.getMessage() for r in errors)


# ----------------------------------------------------------------------------- M-4: it must say


async def test_no_uvicorn_handler_is_one_clear_log_line_and_changes_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def other(_sig: int, _frame: object) -> None: ...

    signal.signal(signal.SIGTERM, other)
    signal.signal(signal.SIGINT, other)
    watch = ShutdownWatch()

    with caplog.at_level(logging.INFO, logger="app.shutdown"):
        restore = watch.follow_uvicorn_signals()
        restore()

    lines = [r for r in caplog.records if r.name == "app.shutdown"]
    assert len(lines) == 1, [r.getMessage() for r in lines]
    assert lines[0].levelno == logging.WARNING
    assert "uvicorn" in lines[0].getMessage()
    assert "timeout-graceful-shutdown" in lines[0].getMessage()
    assert signal.getsignal(signal.SIGTERM) is other


async def test_a_failure_to_install_never_stops_the_start_and_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    server = _server()
    signal.signal(signal.SIGTERM, server.handle_exit)
    signal.signal(signal.SIGINT, server.handle_exit)
    real = signal.signal

    def flaky(sig: int, handler: object) -> object:
        if sig == signal.SIGINT and handler != server.handle_exit:
            raise OSError("cannot install")
        return real(sig, handler)  # type: ignore[arg-type]

    watch = ShutdownWatch()

    # A context of its own: the module-wide fixture puts the handlers back with ``signal.signal``
    # at its teardown, which must be the real one.
    with monkeypatch.context() as patched, caplog.at_level(logging.WARNING, logger="app.shutdown"):
        patched.setattr(signal, "signal", flaky)
        restore = watch.follow_uvicorn_signals()  # must not raise
        wrapped = signal.getsignal(signal.SIGTERM)
        restore()

    assert any("SIGINT" in r.getMessage() for r in caplog.records), [
        r.getMessage() for r in caplog.records
    ]
    assert wrapped != server.handle_exit  # the one that worked was wrapped
    assert signal.getsignal(signal.SIGTERM) == server.handle_exit  # and put back
