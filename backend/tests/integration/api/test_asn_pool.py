# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""No ASN path holds a pooled connection while it needs another (1.9.0 P4, #151, Task 28b2).

A request holds one pooled connection on its own session as soon as authentication or a first
read has run. A second session opened meanwhile (or a wait for Paperless that keeps the first)
makes parallel requests wait for each other's second connection until the pool times out. ``/info``
is the sharpest case (every page load, also before the sign-in), the job and the retry the most
involved. The engine here has a **small pool** (3 connections, no overflow, a short timeout), so
a path that needs two at once fails by the pool timeout. Barriers and events, no sleeps. Every
host, token and number is invented.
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
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlmodel import SQLModel

from tests.integration.api.asn_job_support import JobRig, job_rig
from tests.integration.api.test_asn_retry import _failed_page, _retry

pytestmark = pytest.mark.asyncio

POOL = 3


@pytest_asyncio.fixture
async def small_pool(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> AsyncIterator[AsyncEngine]:
    """The production engine settings with a pool of ``POOL`` connections and nothing beyond."""
    eng = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'small_pool.db'}",
        echo=False,
        hide_parameters=True,
        isolation_level="SERIALIZABLE",
        connect_args={"check_same_thread": False},
        pool_size=POOL,
        max_overflow=0,
        pool_timeout=2,
    )
    event.listen(eng.sync_engine, "connect", _apply_pragmas)
    install_statement_counter(eng.sync_engine)
    async with eng.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    sess = async_sessionmaker(bind=eng, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(engine_module, "engine", eng)
    monkeypatch.setattr(engine_module, "async_session", sess)
    monkeypatch.setattr(main_module, "engine", eng)
    monkeypatch.setattr(main_module, "async_session", sess)
    monkeypatch.setattr(session_module, "async_session", sess)
    yield eng
    await eng.dispose()


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


def _checked_out() -> int:
    return int(engine_module.engine.pool.checkedout())  # type: ignore[attr-defined]


async def test_parallel_info_requests_above_the_pool_size_all_answer_200(
    router: Any, small_pool: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a Paperless connection configured ``features.asn`` reads the page printers. It does so
    on the request's own session: ``POOL`` requests that hold their one connection and meet at the
    printer read must all pass. Counter-test: a second session there and all of them wait for a
    connection that none of them can give back, until the pool timeout (a 500)."""
    barrier = asyncio.Barrier(POOL)
    real = printers_repo.list_all

    async def meet(session: AsyncSession, **kwargs: Any) -> Any:
        async with asyncio.timeout(15):
            await barrier.wait()  # every request holds its connection now
        return await real(session, **kwargs)

    async with job_rig(router) as env:
        monkeypatch.setattr(printers_repo, "list_all", meet)

        responses = await asyncio.gather(*(env.client.get("/api/v1/info") for _ in range(POOL * 3)))

    assert [r.status_code for r in responses] == [200] * (POOL * 3), [r.text for r in responses]
    assert {r.json()["features"]["asn"] for r in responses} == {True}


class Held:
    """What the pool hands out at the moments that matter, against the baseline of the test."""

    def __init__(self) -> None:
        self.baseline = _checked_out()
        self.at: dict[str, int] = {}

    def note(self, where: str) -> None:
        self.at[where] = _checked_out() - self.baseline

    def assert_none_held(self) -> None:
        assert self.at, "no checkpoint was reached"
        assert all(n <= 0 for n in self.at.values()), self.at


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
    router: Any, small_pool: AsyncEngine
) -> None:
    async with job_rig(router) as env:
        held = Held()
        _watch_paperless(env, held)

        response = await env.preview(count=3)

        assert response.status_code == 200, response.text
        held.assert_none_held()
        assert "paperless" in held.at


async def test_the_job_holds_no_connection_while_it_asks_paperless_or_enters_print_sheets(
    router: Any, small_pool: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Counter-test: a read of the route's session left open before ``print_sheets`` (or before
    the question to Paperless) shows as one connection more than the baseline."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        held = Held()
        _watch_paperless(env, held)
        _watch(monkeypatch, held, "print_sheets")

        response = await env.job(previewed, count=3)

        assert response.status_code == 202, response.text
        held.assert_none_held()
        assert set(held.at) == {"paperless", "print_sheets"}


async def test_a_stale_job_holds_no_connection_while_it_makes_the_fresh_preview(
    router: Any, small_pool: AsyncEngine
) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        env.archive.numbers.add(previewed[0])  # taken since the preview
        held = Held()
        _watch_paperless(env, held)

        response = await env.job(previewed, count=3)

        assert response.status_code == 409, response.text
        held.assert_none_held()
        assert "paperless" in held.at  # the check and the fresh read both asked


async def test_the_retry_holds_no_connection_while_it_asks_paperless_or_enters_the_service(
    router: Any, small_pool: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        held = Held()
        _watch_paperless(env, held)
        _watch(monkeypatch, held, "check_retry_page", "execute_retry_page")

        response = await _retry(env, page["job_id"])

        assert response.status_code == 201, response.text
        held.assert_none_held()
        assert set(held.at) == {"paperless", "check_retry_page", "execute_retry_page"}


async def test_parallel_jobs_above_the_pool_size_meet_at_paperless_without_holding_a_connection(
    router: Any, small_pool: AsyncEngine
) -> None:
    """More jobs than connections ask Paperless at the same moment (a barrier there): had any of
    them kept the route's connection while it waited, the others could not even start."""
    n = POOL * 2
    async with job_rig(router) as env:
        barrier = asyncio.Barrier(n)

        async def meet(_request: httpx.Request) -> None:
            async with asyncio.timeout(15):
                await barrier.wait()

        env.archive.on_list = meet
        bodies = [list(range(20001 + 3 * i, 20004 + 3 * i)) for i in range(n)]

        responses = await asyncio.gather(*(env.job(b, count=3) for b in bodies))

        assert [r.status_code for r in responses] == [202] * n, [r.text for r in responses]
