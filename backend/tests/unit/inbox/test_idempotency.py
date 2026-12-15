# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Idempotency records and the in-memory duplicate window (P3 Task 4)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.inbox import idempotency as idem
from app.inbox.idempotency import (
    DuplicateWindow,
    IdempotencyConflictError,
    lookup,
    purge,
    remember,
    request_hash,
    scope_key,
)
from app.inbox.settlements import settle
from app.models.inbox import InboxIdempotency
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
SECRET_KEY = "fake-key-do-not-leak-123"  # pragma: allowlist secret


@pytest.fixture
async def session(async_session_factory: async_sessionmaker[AsyncSession]):
    async with async_session_factory() as s:
        yield s


async def _count(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(InboxIdempotency))).scalar_one()


def test_scope_key_and_request_hash_are_stable() -> None:
    assert scope_key("webhook", "k1") == "webhook:k1"
    assert request_hash({"a": 1, "b": [2]}) == request_hash({"b": [2], "a": 1})
    assert request_hash({"a": 1}) != request_hash({"a": 2})


async def test_same_key_same_body_returns_the_first_result(session: AsyncSession) -> None:
    sk, h = scope_key("c1", "k"), request_hash({"x": 1})
    item_id = uuid4()
    first = await remember(session, sk, h, item_id=item_id, outcome="parked", job_ids=None)
    hit = await lookup(session, sk, h)
    assert hit is not None
    assert (hit.item_id, hit.outcome) == (item_id, "parked")
    assert first.item_id == item_id
    assert await lookup(session, scope_key("c1", "other"), h) is None


async def test_same_key_other_body_is_a_conflict_naming_only_the_index(
    session: AsyncSession,
) -> None:
    sk = scope_key("c1", SECRET_KEY)
    await remember(session, sk, request_hash({"x": 1}), item_id=uuid4(), outcome="parked")
    with pytest.raises(IdempotencyConflictError) as exc:
        await lookup(session, sk, request_hash({"secret-body": "zzz-body"}))
    text = f"{exc.value} {exc.value!r} {exc.value.args}"
    assert SECRET_KEY not in text
    assert "zzz-body" not in text
    assert exc.value.error_code == "idempotency_conflict"
    assert exc.value.status == 409


async def test_key_is_scoped_per_caller(session: AsyncSession) -> None:
    h = request_hash({"x": 1})
    a, b = uuid4(), uuid4()
    await remember(session, scope_key("c1", "k"), h, item_id=a, outcome="parked")
    await remember(session, scope_key("c2", "k"), h, item_id=b, outcome="parked")
    hit_a = await lookup(session, scope_key("c1", "k"), h)
    hit_b = await lookup(session, scope_key("c2", "k"), h)
    assert hit_a is not None and hit_b is not None
    assert (hit_a.item_id, hit_b.item_id) == (a, b)


async def test_key_after_print_adds_nothing(session: AsyncSession) -> None:
    sk, h = scope_key("c1", "k"), request_hash({"x": 1})
    item_id = uuid4()
    await remember(session, sk, h, item_id=item_id, outcome="parked")
    await settle(session, [item_id], "printed", job_ids=["j1"], now=NOW)
    hit = await lookup(session, sk, h)
    assert hit is not None, "a settled record must still be found within the retention window"
    assert hit.item_id == item_id
    assert hit.final_state == "printed"
    assert hit.job_ids == ["j1"]


async def test_a_settled_record_with_a_different_body_still_conflicts(
    session: AsyncSession,
) -> None:
    sk = scope_key("c1", "k")
    item_id = uuid4()
    await remember(session, sk, request_hash({"x": 1}), item_id=item_id, outcome="parked")
    await settle(session, [item_id], "printed", job_ids=["j1"], now=NOW)
    with pytest.raises(IdempotencyConflictError):
        await lookup(session, sk, request_hash({"x": 2}))


async def test_settle_ignores_unknown_and_already_settled(session: AsyncSession) -> None:
    sk, h = scope_key("c1", "k"), request_hash({"x": 1})
    item_id = uuid4()
    await remember(session, sk, h, item_id=item_id, outcome="parked")
    await settle(session, [item_id, uuid4()], "removed", now=NOW)
    await settle(session, [item_id], "printed", now=NOW + timedelta(days=1))
    row = (await session.execute(select(InboxIdempotency))).scalar_one()
    assert row.final_state == "removed"
    assert row.settled_at is not None
    assert row.settled_at.replace(tzinfo=UTC) == NOW


async def test_purge_keeps_unsettled_and_recent_settled(session: AsyncSession) -> None:
    h = request_hash({"x": 1})
    old, recent, open_ = uuid4(), uuid4(), uuid4()
    for key, iid in (("old", old), ("recent", recent), ("open", open_)):
        await remember(session, scope_key("c", key), h, item_id=iid, outcome="parked")
    await settle(session, [old], "printed", now=NOW - timedelta(days=40))
    await settle(session, [recent], "printed", now=NOW - timedelta(days=5))
    removed = await purge(session, now=NOW, days=30)
    assert removed == 1
    assert await lookup(session, scope_key("c", "old"), h) is None
    assert await lookup(session, scope_key("c", "recent"), h) is not None
    assert await lookup(session, scope_key("c", "open"), h) is not None


async def test_remember_after_a_unique_violation_returns_the_existing_hit(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    sk, h = scope_key("c1", "k"), request_hash({"x": 1})
    winner, loser = uuid4(), uuid4()
    async with async_session_factory() as a, async_session_factory() as b:
        # Both passed the lookup before either wrote: the race window.
        assert await lookup(a, sk, h) is None
        assert await lookup(b, sk, h) is None
        first = await remember(a, sk, h, item_id=winner, outcome="parked")
        assert first.replayed is False  # the caller's own record
        await a.commit()
        hit = await remember(b, sk, h, item_id=loser, outcome="parked")
        assert hit.item_id == winner
        assert hit.replayed is True  # the winner's record: the route rolls its own work back
        await b.commit()
    async with async_session_factory() as c:
        assert await _count(c) == 1


async def test_two_parallel_requests_with_one_key_leave_one_record(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    sk, h = scope_key("c1", "k"), request_hash({"x": 1})

    async def attempt() -> object:
        async with async_session_factory() as s:
            hit = await lookup(s, sk, h)
            if hit is None:
                hit = await remember(s, sk, h, item_id=uuid4(), outcome="parked")
            await s.commit()
            return hit.item_id

    ids = await asyncio.gather(*(attempt() for _ in range(6)))
    assert len(set(ids)) == 1
    async with async_session_factory() as c:
        assert await _count(c) == 1


async def test_remember_unique_violation_with_other_body_is_a_conflict(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    sk = scope_key("c1", "k")
    async with async_session_factory() as a, async_session_factory() as b:
        await remember(a, sk, request_hash({"x": 1}), item_id=uuid4(), outcome="parked")
        await a.commit()
        with pytest.raises(IdempotencyConflictError):
            await remember(b, sk, request_hash({"x": 2}), item_id=uuid4(), outcome="parked")


class _Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def test_window_expires_after_its_seconds() -> None:
    clock = _Clock()
    w = DuplicateWindow(60.0, clock=clock)
    w.remember("c", "h", "first")
    clock.t += 59.0
    assert w.recall("c", "h") == "first"
    clock.t += 2.0
    assert w.recall("c", "h") is None


def test_window_is_per_caller_and_body() -> None:
    w = DuplicateWindow(60.0, clock=_Clock())
    w.remember("c1", "h1", "r")
    assert w.recall("c2", "h1") is None
    assert w.recall("c1", "h2") is None
    assert w.recall("c1", "h1") == "r"


def test_window_returns_the_first_result_and_is_bounded() -> None:
    clock = _Clock()
    w = DuplicateWindow(60.0, clock=clock, max_entries=3)
    w.remember("c", "h", "first")
    w.remember("c", "h", "second")
    assert w.recall("c", "h") == "first"
    for i in range(10):
        clock.t += 0.1
        w.remember("c", f"b{i}", i)
    assert len(w) <= 3
    # the newest entries survive the bound
    assert w.recall("c", "b9") == 9


def test_window_needs_room_for_at_least_one_entry() -> None:
    with pytest.raises(ValueError, match="max_entries"):
        DuplicateWindow(60.0, max_entries=0)


def test_remember_prunes_the_expired_entries_without_a_recall() -> None:
    clock = _Clock()
    w = DuplicateWindow(60.0, clock=clock, max_entries=10)
    w.remember("c", "old", 1)
    w.remember("c", "old2", 2)
    clock.t += 61.0
    assert len(w) == 2  # nothing has looked at the window yet
    w.remember("c", "new", 3)
    assert len(w) == 1  # the write itself dropped the expired pair
    assert w.recall("c", "new") == 3


def test_window_prunes_only_the_expired_front_and_keeps_order() -> None:
    clock = _Clock()
    w = DuplicateWindow(60.0, clock=clock, max_entries=10)
    for i in range(5):
        w.remember("c", f"b{i}", i)
        clock.t += 20.0
    # b0..b2 are 100, 80, 60 s old (expired or at the edge); b3, b4 are 40 and 20 s old
    assert w.recall("c", "b4") == 4
    assert [w.recall("c", f"b{i}") for i in range(5)] == [None, None, None, 3, 4]
    assert len(w) == 2


def test_request_hash_refuses_a_value_json_cannot_carry() -> None:
    assert request_hash({"b": 1, "a": 2}) == request_hash({"a": 2, "b": 1})
    with pytest.raises(TypeError):
        request_hash({"id": uuid4()})


def test_modules_have_no_api_import() -> None:
    """``settlements.py`` states the constraint; ``idempotency.py`` follows it too."""
    import ast
    import pathlib

    from app.inbox import settlements

    for module in (idem, settlements):
        assert module.__file__ is not None
        tree = ast.parse(pathlib.Path(module.__file__).read_text())
        mods = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module]
        assert not [m for m in mods if m.startswith("app.api")], module.__name__
