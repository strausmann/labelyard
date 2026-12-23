# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A terminated aiosqlite connection is never waited for (1.9.0 P4, #151).

The bug lives in the pair SQLAlchemy 2.1 + aiosqlite 0.22 (see ``app.db.aiosqlite_terminate``);
these tests force the state that hung a CI run (a pytest teardown that waited 300 s) without any
timing: a task that terminates a connection is cancelled before the shielded graceful close has
taken its first step, so the force close is queued first and the graceful close queues a second
stop that no worker thread is left to answer. Every wait is bounded by ``BOUND_S``: the defect
fails these tests, it does not hang them.
"""

from __future__ import annotations

import asyncio
import contextlib

import app.db.engine  # noqa: F401 - importing the engine module installs the replacement
import pytest
from app.db import aiosqlite_terminate
from sqlalchemy.dialects.sqlite.aiosqlite import (
    AsyncAdapt_aiosqlite_connection,
    SQLiteDialect_aiosqlite,
)
from sqlalchemy.util import greenlet_spawn

BOUND_S = 5.0


async def _raw_connection() -> AsyncAdapt_aiosqlite_connection:
    dbapi = SQLiteDialect_aiosqlite.import_dbapi()
    return await greenlet_spawn(dbapi.connect, ":memory:")


def _others() -> set[asyncio.Task[object]]:
    return {t for t in asyncio.all_tasks() if t is not asyncio.current_task()}


def test_the_engine_module_installs_the_replacement() -> None:
    graceful = AsyncAdapt_aiosqlite_connection._terminate_graceful_close
    assert graceful is aiosqlite_terminate.terminate_without_waiting
    assert aiosqlite_terminate.install() is True  # a second call changes nothing
    assert graceful is AsyncAdapt_aiosqlite_connection._terminate_graceful_close


@pytest.mark.asyncio
async def test_a_cancelled_terminate_leaves_no_task_waiting_for_a_gone_thread() -> None:
    """The real path: ``terminate()`` waits on the shielded close and is cancelled meanwhile."""
    raw = await _raw_connection()
    thread = raw._connection._thread
    terminate = asyncio.create_task(greenlet_spawn(raw.terminate))
    await asyncio.sleep(0)  # terminate() is awaiting the shielded graceful close
    terminate.cancel()  # the force close is queued before the graceful close takes a step
    with contextlib.suppress(asyncio.CancelledError):
        await terminate
    others = _others()
    try:
        _, pending = await asyncio.wait(others, timeout=BOUND_S) if others else (set(), set())
        assert not pending, f"a task still waits for the closed connection: {pending}"
        await asyncio.to_thread(thread.join, BOUND_S)
        assert not thread.is_alive()
    finally:
        for task in others:
            task.cancel()
        await asyncio.gather(*others, return_exceptions=True)


@pytest.mark.asyncio
async def test_the_graceful_close_of_a_live_connection_closes_it() -> None:
    """Terminating a healthy connection still closes it: nothing leaks a file handle."""
    raw = await _raw_connection()
    connection = raw._connection
    async with asyncio.timeout(BOUND_S):
        await raw._terminate_graceful_close()
    await asyncio.to_thread(connection._thread.join, BOUND_S)
    assert not connection._thread.is_alive()
    assert connection._connection is None
