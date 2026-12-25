# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A round of the real app ends with nothing of it alive (1.9.0 P4, #151).

One round is what a test does: build the app, run its lifespan (the printer runtime, the shutdown
watch, the Paperless connections, the event bus, the print queue, the cleanup task, every task and
thread they start), answer one request, stop the lifespan. After a round, neither the app nor any
object it put into ``app.state`` may be alive, no task of the loop and no thread of the process may
be left over. Counted with weak references and ``threading`` / ``asyncio`` counts, never with
megabytes: a leak of one app is found after one round, not after 4 GB.

The pin of the cause is ``tests/unit/test_apps_are_released.py`` (FastAPI's callable caches keep
every app); this test is the end-to-end guard for what a real lifespan starts.
"""

from __future__ import annotations

import asyncio
import gc
import threading
import weakref
from typing import Any

import pytest
from app.main import create_app
from httpx import ASGITransport, AsyncClient

from tests.helpers.fastapi_callable_cache import release_callable_caches

pytestmark = pytest.mark.asyncio

ROUNDS = 3


async def _one_round() -> list[weakref.ReferenceType[Any]]:
    """Build the app, run its real lifespan with one request, stop it; return weak references."""
    app = create_app()._app
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            assert (await client.get("/healthz")).status_code == 200
        # Everything the lifespan put into ``app.state`` (starlette keeps it in ``_state``).
        refs: list[weakref.ReferenceType[Any]] = [weakref.ref(app)]
        refs.extend(weakref.ref(v) for v in app.state._state.values() if _weakrefable(v))
    # A floor: a value that cannot be weakly referenced is left out without a word.
    assert len(refs) > 10, f"only {len(refs)} objects of the round are followed"
    return refs


def _weakrefable(value: object) -> bool:
    try:
        weakref.ref(value)
    except TypeError:
        return False
    return True


def _other_tasks() -> set[asyncio.Task[Any]]:
    return {t for t in asyncio.all_tasks() if t is not asyncio.current_task()}


async def test_a_round_of_the_real_app_leaves_nothing_alive() -> None:
    release_callable_caches()
    threads_before = set(threading.enumerate())  # objects: CPython reuses the ident of a thread
    tasks_before = _other_tasks()
    rounds: list[list[weakref.ReferenceType[Any]]] = []

    for _ in range(ROUNDS):
        rounds.append(await _one_round())
        release_callable_caches()
        await asyncio.sleep(0)  # the loop runs the callbacks of the last close

    gc.collect()
    alive = [
        f"round {n}: {type(ref()).__name__}"
        for n, refs in enumerate(rounds, start=1)
        for ref in refs
        if ref() is not None
    ]
    assert not alive, f"objects of an ended round are alive: {sorted(set(alive))}"
    assert _other_tasks() <= tasks_before, "a task of an ended round is still pending"
    # The default executor of the test's loop (``asyncio.to_thread`` in the lifespan; its workers
    # are named ``asyncio_N``) lives as long as the loop, not as long as a round.
    new_threads = [
        t
        for t in threading.enumerate()
        if t not in threads_before and not t.name.startswith("asyncio_")
    ]
    for thread in new_threads:  # one that is just ending gets a moment (aiosqlite's stop)
        thread.join(timeout=1)
    left = [t.name for t in new_threads if t.is_alive()]
    assert not left, f"threads of an ended round are still running: {left}"
