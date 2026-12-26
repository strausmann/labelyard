# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``aiosqlite.Connection.stop()`` is idempotent on every pooled connection (1.9.0 P4, #151).

The bug is omnilib/aiosqlite#403 (see ``app.compat.aiosqlite_stop_once``); these tests force the
state that hung a CI run (a pytest teardown that waited 300 s) without any timing: a task that
terminates a connection is cancelled before the shielded graceful close has taken its first step,
so the force close queues one stop and the graceful close queues a second one that no worker
thread is left to answer.

Two guards decide the life of the workaround:

* ``test_the_workaround_takes_effect`` fails when it no longer does (a library renamed something);
* ``test_the_library_still_needs_the_workaround`` fails when the installed aiosqlite no longer has
  the defect: then the workaround and these tests are deleted.

Every wait is bounded by ``BOUND_S``: the defect fails these tests, it does not hang them.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import aiosqlite
import pytest
import pytest_asyncio
from app.compat import aiosqlite_stop_once
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import Pool
from sqlalchemy.util import greenlet_spawn

BOUND_S = 5.0


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    """An engine built the plain way: no helper of the app, as most tests build theirs."""
    eng = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'stop_once.db'}",
        connect_args={"check_same_thread": False},
    )
    yield eng
    await eng.dispose()


def _others() -> set[asyncio.Task[object]]:
    return {t for t in asyncio.all_tasks() if t is not asyncio.current_task()}


async def _forced_terminate(
    engine: AsyncEngine, *, restore_library_stop: bool
) -> tuple[list[asyncio.Task[object]], threading.Thread]:
    """Terminate a pooled connection with a cancel before the graceful close takes a step.

    Returns the tasks that are left and the connection's worker thread (already joined).
    ``restore_library_stop`` removes the workaround from this one connection: the pristine
    behaviour of the installed libraries.
    """
    conn = await engine.connect()
    raw = await conn.get_raw_connection()
    adapted = raw.dbapi_connection
    driver: aiosqlite.Connection = raw.driver_connection  # type: ignore[assignment]
    thread = driver._thread
    if restore_library_stop:
        driver.__dict__.pop("stop", None)
    terminate = asyncio.create_task(greenlet_spawn(adapted.terminate))  # type: ignore[union-attr]
    await asyncio.sleep(0)  # terminate() is awaiting the shielded graceful close
    terminate.cancel()  # the force close is queued before the graceful close takes a step
    with contextlib.suppress(asyncio.CancelledError):
        await terminate
    await asyncio.to_thread(thread.join, BOUND_S)
    await asyncio.sleep(0.05)  # the callbacks the thread scheduled before it ended have run
    left = [t for t in _others() if not t.done()]
    with contextlib.suppress(Exception):
        await conn.invalidate()  # the pool forgets the connection we ended behind its back
        await conn.close()
    return left, thread


async def _cleanup(tasks: list[asyncio.Task[object]]) -> None:
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def test_every_engine_gets_the_idempotent_stop(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        raw = await conn.get_raw_connection()
        driver = raw.driver_connection
        assert getattr(driver.stop, aiosqlite_stop_once.MARKER, False), "stop() is the library's"  # type: ignore[union-attr]


async def test_a_second_stop_queues_nothing_and_returns_the_first_future(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as conn:
        driver: Any = (await conn.get_raw_connection()).driver_connection
        thread = driver._thread

        first = driver.stop()
        second = driver.stop()

        assert second is first
        await asyncio.to_thread(thread.join, BOUND_S)
        assert not thread.is_alive()
        assert driver._tx.qsize() == 0  # nobody left a request that no thread will answer


async def test_the_workaround_takes_effect(engine: AsyncEngine) -> None:
    """The forced state of the CI hang: no task is left waiting for a gone thread."""
    left, thread = await _forced_terminate(engine, restore_library_stop=False)
    try:
        assert not left, f"a task still waits for the closed connection: {left}"
        assert not thread.is_alive()
    finally:
        await _cleanup(left)


async def test_the_library_still_needs_the_workaround(engine: AsyncEngine) -> None:
    """GUARD. Without the workaround the forced state leaves a task that waits for ever.

    When this test FAILS, the installed aiosqlite (or SQLAlchemy) no longer has the defect of
    https://github.com/omnilib/aiosqlite/issues/403: delete the module
    ``app/compat/aiosqlite_stop_once.py``, its ``install()`` calls (``app/db/engine.py``,
    ``alembic/env.py``, ``tests/conftest.py``) and this file's other tests that name it.
    """
    left, _thread = await _forced_terminate(engine, restore_library_stop=True)
    try:
        assert left, (
            "the forced state no longer leaves a task waiting for a gone thread. Either the "
            "installed aiosqlite no longer hangs on a second stop() (issue 403 is fixed for this "
            "version: remove the workaround app/compat/aiosqlite_stop_once.py), or SQLAlchemy "
            "changed terminate() so that the forced state is not reachable any more: check "
            "_forced_terminate in this file first, before you remove anything"
        )
    finally:
        await _cleanup(left)


def test_install_is_idempotent() -> None:
    assert aiosqlite_stop_once.install() is True
    assert aiosqlite_stop_once.install() is True
    assert event.contains(Pool, "connect", aiosqlite_stop_once._stop_once)


async def test_a_connection_is_wrapped_once(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        driver: Any = (await conn.get_raw_connection()).driver_connection
        wrapped = driver.stop
        aiosqlite_stop_once._stop_once(await conn.get_raw_connection(), None)  # a second event
        assert driver.stop is wrapped


class _NoStopDriver:
    """What a future aiosqlite could look like: a connection without ``stop``."""

    __module__ = "aiosqlite.core"


class _Adapted:
    def __init__(self, driver: object) -> None:
        self.driver_connection = driver


def test_a_driver_without_stop_degrades_to_the_unpatched_behaviour_with_one_log_line(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(aiosqlite_stop_once, "_degraded_logged", False)
    driver = _NoStopDriver()
    with caplog.at_level(logging.INFO, logger=aiosqlite_stop_once.__name__):
        for _ in range(3):  # three connections: still one line
            aiosqlite_stop_once._stop_once(_Adapted(driver), None)

    assert not hasattr(driver, "stop")
    lines = [r for r in caplog.records if r.name == aiosqlite_stop_once.__name__]
    assert len(lines) == 1
    assert lines[0].levelno == logging.WARNING
    assert "stop" in lines[0].getMessage()


@pytest.mark.parametrize("adapted", [object(), _Adapted(None), _Adapted(object())])
def test_a_connection_that_is_not_aiosqlite_is_left_alone_silently(
    adapted: object, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The listener sits on every pool of the process (other drivers, a sync sqlite engine)."""
    monkeypatch.setattr(aiosqlite_stop_once, "_degraded_logged", False)
    with caplog.at_level(logging.DEBUG, logger=aiosqlite_stop_once.__name__):
        aiosqlite_stop_once._stop_once(adapted, None)
    assert not [r for r in caplog.records if r.name == aiosqlite_stop_once.__name__]


def test_install_failing_in_sqlalchemy_does_not_crash_the_start(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise AttributeError("a renamed event API")

    monkeypatch.setattr(event, "contains", lambda *_a, **_k: False)
    monkeypatch.setattr(event, "listen", boom)
    with caplog.at_level(logging.WARNING, logger=aiosqlite_stop_once.__name__):
        assert aiosqlite_stop_once.install() is False
    assert any("not installed" in r.getMessage() for r in caplog.records)


def test_install_logs_the_version_it_works_around(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=aiosqlite_stop_once.__name__):
        aiosqlite_stop_once._announce()
    message = " ".join(r.getMessage() for r in caplog.records)
    assert aiosqlite.__version__ in message
    assert "issues/403" in message
