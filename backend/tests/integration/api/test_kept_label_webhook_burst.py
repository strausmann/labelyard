# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept's label webhook, part three: bursts and the hub-wide cap (1.9.0 P5a, #489, spec B3).

The cap is the module ``RateLimiter`` of ``kept_execute`` (key ``kept-webhook``, 120 a minute).
Tests that count tokens freeze the limiter's clock, so a refill cannot blur an exact count; the
5 second budget is proved with a printer that never answers, not with a stopwatch. Every name,
code and id is invented.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from app.inbox import kept_execute
from app.models.inbox import InboxItem
from app.models.job import Job

from tests.helpers.kept_rig import _page_polls_at_once, _tape_backend
from tests.integration.api.test_kept_label_webhook_routing import (
    CARRIER,
    COPIES5,
    INBOX,
    _Crash,
    body,
    bump_version,
    code_of,
    count,
    crash_finalize,
    crash_finalize_delivery,
    fail_accept,
    items,
    jobs,
    kept_rows,
    label_of,
    now_t,
    rig_with_web,
    set_printer_enabled,
    set_rules,
    set_store,
    until,
)

pytestmark = pytest.mark.asyncio

__all__ = ["_page_polls_at_once", "_tape_backend"]

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def code_n(n: int) -> str:
    """A valid, distinct short code for every ``n`` below 1024."""
    return f"K7D{_ALPHABET[n // 32]}{_ALPHABET[n % 32]}Q"


@pytest.fixture(autouse=True)
def _fresh_cap() -> Iterator[None]:
    """Every test starts with a full cap bucket and leaves none behind."""
    kept_execute.cap_limiter.clear()
    CARRIER["label"] = 0  # signed times stay within minutes of now however many tests ran before
    yield
    kept_execute.cap_limiter.clear()


@pytest.fixture
def frozen_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """The limiter reads a clock that does not move: no refill, exact token counts."""
    monkeypatch.setattr("app.services.rate_limiter.time", SimpleNamespace(monotonic=lambda: 1000.0))


def tokens_left() -> float:
    bucket = kept_execute.cap_limiter._buckets.get(kept_execute.CAP_KEY)
    return float(kept_execute.CAP_PER_MINUTE) if bucket is None else float(bucket.tokens)


async def all_jobs_done() -> bool:
    return all(j.state == "done" for j in await jobs())


# --- a burst ---------------------------------------------------------------------------------


async def test_a_burst_of_30_print_now_deliveries_is_accepted_and_every_job_row_exists_in_arrival_order(  # noqa: E501
    _tape_backend,
) -> None:
    names = [f"Burst item {i:02d}" for i in range(30)]
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        answers = [
            await rig.send(
                body(code=code_n(i), name=name, copies=2, target_id=f"burst-{i}"),
                t=now_t(),
                delivery=f"burst-{i}",
            )
            for i, name in enumerate(names)
        ]
        for resp in answers:
            assert resp.status_code == 202, resp.text
            assert resp.json()["outcome"] == "printed"
            assert len(resp.json()["job_ids"]) == 2
        rows = await jobs()
        # The job rows are created in arrival order. The hand-off to the queue is not promised
        # in any order: each deferred job finishes in its own task.
        assert [label_of(j)["primary_id"] for j in rows] == [n for n in names for _ in range(2)]
        assert [str(j.id) for j in rows] == [i for r in answers for i in r.json()["job_ids"]]

        await until(all_jobs_done, timeout=60.0)
    assert len(rows) == 60


async def test_every_answer_is_within_the_5_second_budget_with_a_slow_printer(
    _tape_backend,
) -> None:
    # The printer never answers its status query until the test lets it. An answer that waited
    # for the printer would hang on the gate, so the time limit below cannot pass by accident
    # and cannot flake on a slow runner: the margin is the whole gate.
    release = asyncio.Event()
    original = _tape_backend.preflight_check

    async def gated() -> Any:
        await release.wait()
        return await original()

    _tape_backend.preflight_check = gated
    async with rig_with_web(_tape_backend) as rig:
        try:
            await set_rules(INBOX, COPIES5)
            started = time.monotonic()
            for i in range(10):
                async with asyncio.timeout(5):
                    resp = await rig.send(
                        body(code=code_n(i), name=f"Slow {i}", copies=2),
                        t=now_t(),
                        delivery=f"slow-{i}",
                    )
                assert resp.status_code == 202, resp.text
                assert len(resp.json()["job_ids"]) == 2
            assert not release.is_set()  # every answer came while the printer was still silent
            assert time.monotonic() - started < 5 * 10
            assert len(await jobs()) == 20
        finally:
            release.set()
        await until(all_jobs_done, timeout=60.0)


# --- the cap ---------------------------------------------------------------------------------


async def test_the_121st_delivery_in_a_minute_is_429_with_retry_after_and_stores_nothing(
    _tape_backend, frozen_cap
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [])
        for i in range(120):
            resp = await rig.send(
                body(code=code_n(i), name=f"Cap {i}", target_id=f"cap-{i}"),
                t=now_t(),
                delivery=f"cap-{i}",
            )
            assert resp.status_code == 202, (i, resp.text)
        assert tokens_left() == 0.0
        stored = (len(await kept_rows()), len(await items()), len(await jobs()))
        limited = await rig.send(
            body(code=code_n(500), name="Cap 121", target_id="cap-121"),
            t=now_t(),
            delivery="cap-121",
        )
        assert limited.status_code == 429
        assert code_of(limited) == "rate_limit_exceeded"
        assert int(limited.headers["Retry-After"]) >= 1
        assert (len(await kept_rows()), len(await items()), len(await jobs())) == stored


async def test_duplicates_and_refusals_do_not_consume_the_cap(_tape_backend, frozen_cap) -> None:
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        first = await rig.send(raw, t=t, delivery="d-first")
        assert first.status_code == 202
        assert tokens_left() == 119.0  # the accepted delivery paid
        refusals = [
            await rig.send(raw, t=t, delivery="d-other-id"),  # a duplicate of the signed message
            await rig.send(raw, t=t, delivery="d-first"),  # and by delivery id
            await rig.send(body(name="Other"), t=now_t(), signature="t=1,v1=" + "0" * 64),  # 401
            await rig.send(body(name="Other"), t=now_t(), content_type="text/plain"),  # 415
            await rig.send(body(name="Other", copies=0), t=now_t(), delivery="d-p"),  # 422
            await rig.send(body(name="Other", copies=11), t=now_t(), delivery="d-c"),  # 422
            await rig.send(body(name="Other"), t=now_t(), delivery=None),  # 400
            await rig.send(b" " * (64 * 1024 + 1)),  # 413
        ]
        assert [r.status_code for r in refusals] == [200, 200, 401, 415, 422, 422, 400, 413]
        assert tokens_left() == 119.0
        assert len(await jobs()) == 1


async def test_a_refusal_after_reserve_refunds_the_token(_tape_backend, frozen_cap) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        await set_printer_enabled("tape-1", False)
        # 121 refusals: with no refund the 121st would meet an empty bucket and answer 429.
        for i in range(121):
            resp = await rig.send(
                body(code=code_n(i), name=f"Refused {i}", target_id=f"ref-{i}"),
                t=now_t(),
                delivery=f"ref-{i}",
            )
            assert resp.status_code == 503, (i, resp.text)
            assert code_of(resp) == "kept_label_printer_unavailable"
        assert tokens_left() == float(kept_execute.CAP_PER_MINUTE)
    assert await jobs() == []


async def _partial(rig: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[bytes, int]:
    """A delivery of three copies of which the first was accepted and the second raised."""
    await set_rules(INBOX, COPIES5)
    fail_accept(monkeypatch, 2)
    raw, t = body(copies=3), now_t()
    failed = await rig.send(raw, t=t, delivery="d-A")
    assert failed.status_code == 500
    assert len(await jobs()) == 1
    return raw, t


@pytest.mark.parametrize(
    "scenario", ["duplicate", "rules_changed", "incomplete", "nothing_to_claim"]
)
async def test_every_no_unit_outcome_refunds_the_token(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        if scenario == "duplicate":
            await set_rules(INBOX, COPIES5)
            raw, t = body(), now_t()
            assert (await rig.send(raw, t=t, delivery="d-A")).status_code == 202
            before = tokens_left()
            resp = await rig.send(raw, t=now_t(), delivery="d-A")
            assert resp.status_code == 200 and resp.json()["outcome"] == "duplicate"
        elif scenario == "rules_changed":
            await _partial(rig, monkeypatch)
            await bump_version()
            before = tokens_left()
            resp = await rig.send(body(copies=3, name="Again"), t=now_t(), delivery="d-A")
            assert (resp.status_code, code_of(resp)) == (409, "kept_rules_changed")
        elif scenario == "incomplete":
            await set_rules(INBOX, COPIES5)
            crash_finalize(monkeypatch, 1, _Crash())
            with pytest.raises(_Crash):
                await rig.send(body(), t=now_t(), delivery="d-A")
            before = tokens_left()
            resp = await rig.send(body(name="Again"), t=now_t(), delivery="d-A")
            assert (resp.status_code, code_of(resp)) == (409, "kept_delivery_incomplete")
        else:
            await set_rules(INBOX, COPIES5)
            crash_finalize_delivery(monkeypatch, RuntimeError("closed late"))
            first = await rig.send(body(), t=now_t(), delivery="d-A")
            assert first.status_code == 500
            before = tokens_left()
            resp = await rig.send(body(name="Again"), t=now_t(), delivery="d-A")
            assert resp.status_code == 200 and resp.json()["outcome"] == "duplicate"
        assert tokens_left() == before
        assert before < float(kept_execute.CAP_PER_MINUTE)  # the earlier claim kept its token


async def test_a_request_that_claimed_a_unit_keeps_its_token(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        raw, t = await _partial(rig, monkeypatch)
        # The failed run claimed its first unit and paid, although it answered 500.
        assert tokens_left() == 119.0
        resumed = await rig.send(raw, t=t, delivery="d-A")  # the resume claims the other two
        assert resumed.status_code == 202, resumed.text
        assert tokens_left() == 118.0
    assert len(await jobs()) == 3


async def test_burst_of_parked_deliveries_stops_at_inbox_full_409(_tape_backend) -> None:
    async with rig_with_web(_tape_backend, settings={"inbox.max_items": 3}) as rig:
        await set_rules(INBOX, [])
        answers = [
            await rig.send(
                body(code=code_n(i), name=f"Parked {i}", target_id=f"parked-{i}"),
                t=now_t(),
                delivery=f"parked-{i}",
            )
            for i in range(8)
        ]
        assert [a.status_code for a in answers] == [202, 202, 202] + [409] * 5
        assert {code_of(a) for a in answers[3:]} == {"inbox_full"}
        assert await count(InboxItem) == 3
        assert await count(Job) == 0
        # Room made, the same label can be sent again and is accepted (it was not remembered).
        await set_store(rig, {"inbox.max_items": 10})
        again = await rig.send(
            body(code=code_n(3), name="Parked 3", target_id="parked-3"),
            t=now_t(),
            delivery="parked-3",
        )
        assert again.status_code == 202, again.text
