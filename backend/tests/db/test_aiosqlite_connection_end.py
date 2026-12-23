# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What an invalidated, cancelled or disposed aiosqlite connection leaves behind (1.9.0 P4, #151).

The workaround for omnilib/aiosqlite#403 (``app.compat.aiosqlite_stop_once``) changes how a
connection is stopped. These tests are the data claims it must keep, on a real file in WAL mode
with the busy timeout of the hub, read back through a second, plain ``sqlite3`` connection:

* an uncommitted row is rolled back, never committed;
* the write lock is free once the connection is gone: a second writer gets it;
* no asyncio task and no worker thread stays behind;
* ``engine.dispose()`` works with a connection that was returned with an open transaction.

Every wait is bounded and generous (a slow CI machine must not turn these red); the bounds are
far above what a healthy run needs (milliseconds) and far below a hang (the 300 s test timeout).
"""

from __future__ import annotations

import asyncio
import contextlib
import sqlite3
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path

import app.db.engine  # noqa: F401 - importing the engine module installs the workaround
import pytest_asyncio
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.util import greenlet_spawn

BOUND_S = 30.0
#: About a second of work for SQLite on a quiet machine; the tests do not depend on how long.
LONG_STATEMENT = (
    "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 4000000) "
    "SELECT count(*) FROM c"
)


@pytest_asyncio.fixture
async def database(tmp_path: Path) -> AsyncIterator[tuple[AsyncEngine, Path]]:
    path = tmp_path / "connection_end.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{path}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _pragmas(dbapi_connection: object, _record: object) -> None:
        cur = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cur.execute("PRAGMA journal_mode = WAL")
        cur.execute("PRAGMA busy_timeout = 5000")
        cur.close()

    async with engine.begin() as conn:
        await conn.execute(text("CREATE TABLE t (x INTEGER)"))
        await conn.execute(text("INSERT INTO t VALUES (1)"))
    yield engine, path
    await engine.dispose()


def _rows(path: Path) -> list[int]:
    con = sqlite3.connect(path)
    try:
        return [r[0] for r in con.execute("SELECT x FROM t ORDER BY x")]
    finally:
        con.close()


def _seconds_until_second_writer_gets_the_lock(path: Path) -> float:
    """A plain second connection, busy timeout 0, polling: how long until it can write."""
    con = sqlite3.connect(path, timeout=0, isolation_level=None)
    started = time.monotonic()
    try:
        while True:
            try:
                con.execute("BEGIN IMMEDIATE")
                con.execute("ROLLBACK")
                return time.monotonic() - started
            except sqlite3.OperationalError:
                if time.monotonic() - started > BOUND_S:
                    raise
                time.sleep(0.005)
    finally:
        con.close()


def _others() -> set[asyncio.Task[object]]:
    return {t for t in asyncio.all_tasks() if t is not asyncio.current_task()}


async def _uncommitted_insert(engine: AsyncEngine) -> tuple[AsyncConnection, threading.Thread]:
    conn = await engine.connect()
    await conn.execute(text("INSERT INTO t VALUES (2)"))  # begins a write transaction, no commit
    raw = await conn.get_raw_connection()
    thread = raw.driver_connection._thread  # type: ignore[union-attr]
    return conn, thread


async def _nothing_stays(thread: threading.Thread) -> None:
    await asyncio.to_thread(thread.join, BOUND_S)
    assert not thread.is_alive(), "the worker thread of the connection is still running"
    pending = _others()
    if pending:
        _, still = await asyncio.wait(pending, timeout=BOUND_S)
        assert not still, f"tasks are still waiting: {still}"


async def test_an_invalidated_connection_rolls_its_uncommitted_row_back(
    database: tuple[AsyncEngine, Path],
) -> None:
    engine, path = database
    conn, thread = await _uncommitted_insert(engine)

    raw = await conn.get_raw_connection()
    await greenlet_spawn(raw.invalidate)  # what a cancelled statement does: terminate
    with contextlib.suppress(Exception):
        await conn.close()

    await _nothing_stays(thread)
    assert _rows(path) == [1]  # the uncommitted row never appears: rolled back, not committed


async def test_a_second_writer_gets_the_lock_after_an_invalidate(
    database: tuple[AsyncEngine, Path],
) -> None:
    engine, path = database
    conn, thread = await _uncommitted_insert(engine)

    raw = await conn.get_raw_connection()
    await greenlet_spawn(raw.invalidate)
    with contextlib.suppress(Exception):
        await conn.close()

    waited = await asyncio.to_thread(_seconds_until_second_writer_gets_the_lock, path)
    assert waited < BOUND_S
    await _nothing_stays(thread)


async def test_a_task_cancelled_in_the_middle_of_a_statement_leaves_nothing_behind(
    database: tuple[AsyncEngine, Path],
) -> None:
    """The production trigger: a closing event stream cancels the query that is running."""
    engine, path = database
    conn, thread = await _uncommitted_insert(engine)
    statement = asyncio.create_task(conn.execute(text(LONG_STATEMENT)))
    await asyncio.sleep(0.1)  # the statement is running in the worker thread
    statement.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await statement
    with contextlib.suppress(Exception):
        await conn.close()

    await _nothing_stays(thread)
    assert _rows(path) == [1]
    waited = await asyncio.to_thread(_seconds_until_second_writer_gets_the_lock, path)
    assert waited < BOUND_S


async def test_dispose_works_with_a_connection_that_was_returned_open(
    database: tuple[AsyncEngine, Path],
) -> None:
    engine, path = database
    conn, thread = await _uncommitted_insert(engine)
    await conn.close()  # back to the pool; the pool's reset rolls the transaction back

    await engine.dispose()

    await _nothing_stays(thread)
    assert _rows(path) == [1]
    assert await asyncio.to_thread(_seconds_until_second_writer_gets_the_lock, path) < BOUND_S
