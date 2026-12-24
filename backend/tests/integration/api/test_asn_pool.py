# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""No ASN path holds a pooled connection while it needs another (1.9.0 P4, #151, Task 28b2).

A request holds one pooled connection on its own session as soon as authentication or a first
read has run. A second session opened meanwhile (or a wait for Paperless that keeps the first)
makes parallel requests wait for each other's second connection until the pool times out. ``/info``
is the sharpest case (every page load, also before the sign-in), the job and the retry the most
involved. The proof is **who holds**, never a clock: a pool hook records which task holds which
connection, so a request that holds one connection and opens a second is seen at the moment it
does (the count of its own task reaches 2) and refused at once, whatever the speed of the machine.
For that the pool must be **larger than the requests that meet** (``POOL_SIZE`` connections for at
most ``POOL * 3`` requests): a second checkout is then granted immediately and the hook sees it
within milliseconds. A pool as small as the crowd would make the second checkout wait for a
connection that none of the waiting tasks can give back, and the test would go red only after the
pool's own timeout (``HANG_BOUND_S``, 60 s), a deadlock and not the proof. That timeout stays as
the guard against a hang. Barriers and events, no sleeps. Every host, token and number is
invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any

import app.db.engine as engine_module
import app.main as main_module
import httpx
import pytest
import pytest_asyncio
import respx
from app.db import session as session_module
from app.db.engine import _apply_pragmas
from app.repositories import printers as printers_repo
from app.repositories.write_lock import install_statement_counter
from app.sheets import print_service
from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlmodel import SQLModel

from tests.helpers.bounds import HANG_BOUND_S
from tests.integration.api.asn_job_support import JobRig, job_rig
from tests.integration.api.test_asn_retry import _failed_page, _retry

pytestmark = pytest.mark.asyncio

POOL = 3
POOL_SIZE = POOL * 6
"""More connections than any test here has requests meeting at once (``POOL * 3`` at most, plus the
hub's own background tasks): a second checkout of a task is granted at once, so the hook sees it."""


class Checkouts:
    """Which task holds which pooled connection, from the pool's own checkout and checkin events.

    ``mine()`` is how many the **current task** holds right now; ``most`` is the highest number
    any one task held at once. A request that opens a second session while it holds its first
    shows as 2 at that moment, on any machine."""

    def __init__(self) -> None:
        self.owner: dict[int, asyncio.Task[Any] | None] = {}
        self.most = 0

    def checkout(self, dbapi_connection: Any, *_args: Any) -> None:
        task = asyncio.current_task()
        self.owner[id(dbapi_connection)] = task
        self.most = max(self.most, self.held_by(task))
        if self.held_by(task) > 1:
            # Refused at once (the request ends in a 500 and ``most`` says why): the pool has
            # connections to spare, so this is seen in milliseconds and not at a pool timeout.
            del self.owner[id(dbapi_connection)]
            raise AssertionError("a task asked for a second pooled connection while holding one")

    def checkin(self, dbapi_connection: Any, *_args: Any) -> None:
        self.owner.pop(id(dbapi_connection), None)

    def held_by(self, task: asyncio.Task[Any] | None) -> int:
        return sum(1 for owner in self.owner.values() if owner is task)

    def mine(self) -> int:
        return self.held_by(asyncio.current_task())


@pytest_asyncio.fixture
async def small_pool(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> AsyncIterator[Checkouts]:
    """The production engine settings with a pool of ``POOL_SIZE`` connections, no overflow."""
    eng = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'small_pool.db'}",
        echo=False,
        hide_parameters=True,
        isolation_level="SERIALIZABLE",
        connect_args={"check_same_thread": False},
        pool_size=POOL_SIZE,
        max_overflow=0,
        pool_timeout=HANG_BOUND_S,  # only the guard against a hang; it is never the proof
    )
    event.listen(eng.sync_engine, "connect", _apply_pragmas)
    install_statement_counter(eng.sync_engine)
    checkouts = Checkouts()
    event.listen(eng.sync_engine, "checkout", checkouts.checkout)
    event.listen(eng.sync_engine, "checkin", checkouts.checkin)
    async with eng.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    sess = async_sessionmaker(bind=eng, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(engine_module, "engine", eng)
    monkeypatch.setattr(engine_module, "async_session", sess)
    monkeypatch.setattr(main_module, "engine", eng)
    monkeypatch.setattr(main_module, "async_session", sess)
    monkeypatch.setattr(session_module, "async_session", sess)
    yield checkouts
    await eng.dispose()


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


async def test_parallel_info_requests_above_the_pool_size_never_hold_two_connections_each(
    router: Any, small_pool: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a Paperless connection configured ``features.asn`` reads the page printers. It does so
    on the request's own session: the ``POOL`` requests that meet at the printer read each hold
    exactly one connection (seen at the barrier), and no task ever holds a second while it holds
    the first. Counter-test: a second session there and the hook of the pool refuses the second
    checkout within milliseconds (the pool has connections to spare), the request ends in a 500
    and the count of one per task above fails."""
    barrier = asyncio.Barrier(POOL)
    real = printers_repo.list_all
    at_the_barrier: list[int] = []

    async def meet(session: AsyncSession, **kwargs: Any) -> Any:
        at_the_barrier.append(small_pool.mine())
        async with asyncio.timeout(HANG_BOUND_S):
            await barrier.wait()  # every request holds its connection now
        return await real(session, **kwargs)

    async with job_rig(router) as env:
        monkeypatch.setattr(printers_repo, "list_all", meet)

        responses = await asyncio.gather(*(env.client.get("/api/v1/info") for _ in range(POOL * 3)))

    assert [r.status_code for r in responses] == [200] * (POOL * 3), [r.text for r in responses]
    assert {r.json()["features"]["asn"] for r in responses} == {True}
    assert at_the_barrier and set(at_the_barrier) == {1}, at_the_barrier
    assert small_pool.most == 1, "a request held two pooled connections at once"


class Held:
    """What the current task holds at the moments that matter."""

    def __init__(self, pool: Checkouts) -> None:
        self.pool = pool
        self.at: dict[str, int] = {}

    def note(self, where: str) -> None:
        self.at[where] = self.pool.mine()

    def assert_none_held(self) -> None:
        assert self.at, "no checkpoint was reached"
        assert all(n == 0 for n in self.at.values()), self.at


def _watch_paperless(env: JobRig, held: Held) -> None:
    async def hook(_request: httpx.Request) -> None:
        held.note("paperless")

    env.archive.on_list = hook


def _watch(monkeypatch: pytest.MonkeyPatch, held: Held, *names: str) -> None:
    """Note what the pool hands out when the print service is entered (the route's session must
    not hold a connection then: ``print_sheets`` and the retry open their own)."""
    for name in names:
        real = getattr(print_service, name)

        def make(real: Any, name: str) -> Any:
            async def wrapped(*args: Any, **kwargs: Any) -> Any:
                held.note(name)
                return await real(*args, **kwargs)

            return wrapped

        monkeypatch.setattr(print_service, name, make(real, name))


async def test_the_preview_holds_no_connection_while_it_asks_paperless(
    router: Any, small_pool: Checkouts
) -> None:
    async with job_rig(router) as env:
        held = Held(small_pool)
        _watch_paperless(env, held)

        response = await env.preview(count=3)

        assert response.status_code == 200, response.text
        held.assert_none_held()
        assert "paperless" in held.at


async def test_the_job_holds_no_connection_while_it_asks_paperless_or_enters_print_sheets(
    router: Any, small_pool: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Counter-test: a read of the route's session left open before ``print_sheets`` (or before
    the question to Paperless) shows as one connection more than the baseline."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        held = Held(small_pool)
        _watch_paperless(env, held)
        _watch(monkeypatch, held, "print_sheets")

        response = await env.job(previewed, count=3)

        assert response.status_code == 202, response.text
        held.assert_none_held()
        assert set(held.at) == {"paperless", "print_sheets"}


async def test_a_stale_job_holds_no_connection_while_it_makes_the_fresh_preview(
    router: Any, small_pool: Checkouts
) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        env.archive.numbers.add(previewed[0])  # taken since the preview
        held = Held(small_pool)
        _watch_paperless(env, held)

        response = await env.job(previewed, count=3)

        assert response.status_code == 409, response.text
        held.assert_none_held()
        assert "paperless" in held.at  # the check and the fresh read both asked


async def test_the_retry_holds_no_connection_while_it_asks_paperless_or_enters_the_service(
    router: Any, small_pool: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        held = Held(small_pool)
        _watch_paperless(env, held)
        _watch(monkeypatch, held, "check_retry_page", "execute_retry_page")

        response = await _retry(env, page["job_id"])

        assert response.status_code == 201, response.text
        held.assert_none_held()
        assert set(held.at) == {"paperless", "check_retry_page", "execute_retry_page"}


async def test_parallel_jobs_above_the_pool_size_meet_at_paperless_without_holding_a_connection(
    router: Any, small_pool: Checkouts
) -> None:
    """More jobs than connections ask Paperless at the same moment (a barrier there): each holds
    none then (seen per task at the barrier), so the others can start; had any kept the route's
    connection while it waited, the barrier of ``2 * POOL`` could never fill."""
    n = POOL * 2
    async with job_rig(router) as env:
        barrier = asyncio.Barrier(n)
        at_the_barrier: list[int] = []

        async def meet(_request: httpx.Request) -> None:
            at_the_barrier.append(small_pool.mine())
            async with asyncio.timeout(HANG_BOUND_S):
                await barrier.wait()

        env.archive.on_list = meet
        bodies = [list(range(20001 + 3 * i, 20004 + 3 * i)) for i in range(n)]

        responses = await asyncio.gather(*(env.job(b, count=3) for b in bodies))

        assert [r.status_code for r in responses] == [202] * n, [r.text for r in responses]
        assert at_the_barrier and set(at_the_barrier) == {0}, at_the_barrier
        assert small_pool.most == 1, "a job held two pooled connections at once"
