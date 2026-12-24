# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept's label webhook, part three: bursts and the hub-wide cap (1.9.0 P5a, #489, spec B3).

The cap is the module ``RateLimiter`` of ``kept_execute`` (key ``kept-webhook``, 120 a minute).
Tests that count tokens freeze the limiter's clock, so a refill cannot blur an exact count; the
5 second budget is proved with a printer that never answers, by order and not by a stopwatch
(``tests/helpers/bounds.py``). Every name,
code and id is invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from app.inbox import kept_execute
from app.integrations.kept import once
from app.models.inbox import InboxItem
from app.models.job import Job

from tests.helpers.bounds import HANG_BOUND_S, ends_near
from tests.helpers.kept_rig import _page_polls_at_once, _tape_backend, frozen_cap, gate_preflight
from tests.integration.api.test_kept_label_webhook_routing import (
    CARRIER,
    COPIES5,
    INBOX,
    _Crash,
    body,
    bump_version,
    calls,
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
    tokens_left,
    until,
)

pytestmark = pytest.mark.asyncio

__all__ = ["_page_polls_at_once", "_tape_backend", "frozen_cap"]

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def code_n(n: int) -> str:
    """A valid, distinct short code for every ``n`` below 1024."""
    return f"K7D{_ALPHABET[n // 32]}{_ALPHABET[n % 32]}Q"


@pytest.fixture(autouse=True)
def _fresh_cap() -> Iterator[None]:
    """Every test starts with a full cap bucket and leaves none behind."""
    kept_execute.cap_limiter.clear()
    CARRIER.clear()  # signed times stay within minutes of now however many tests ran before
    yield
    kept_execute.cap_limiter.clear()


async def all_jobs_done() -> bool:
    return all(j.state == "done" for j in await jobs())


# --- a burst ---------------------------------------------------------------------------------


async def test_a_burst_of_30_print_now_deliveries_is_accepted_and_every_job_row_exists_in_arrival_order(  # noqa: E501
    _tape_backend,
) -> None:
    # Sequential on purpose: this pins that every job row exists before its answer and that the
    # rows follow the order of the answers' ``job_ids``. It says nothing about concurrency; the
    # concurrent variant below is the burst proper (no order is asserted there).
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


async def test_30_concurrent_print_now_deliveries_are_all_accepted_with_distinct_jobs(
    _tape_backend, frozen_cap, caplog: pytest.LogCaptureFixture
) -> None:
    names = [f"Concurrent item {i:02d}" for i in range(30)]

    async def kept_print(rig: Any, i: int, name: str) -> Any:
        """One Print in Kept, and a person pressing Try again after a 429 (too many at once):
        Kept never retries by itself, and every press is a new print with a new delivery id."""
        for attempt in range(10):
            answer = await rig.send(
                body(code=code_n(i), name=name, copies=2, target_id=f"conc-{i}"),
                t=now_t(),
                delivery=f"conc-{i}-{attempt}",
            )
            if answer.status_code != 429:
                return answer
            assert answer.headers["Retry-After"] == "2"
            await asyncio.sleep(0.5)
        return answer

    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        answers = await asyncio.gather(*(kept_print(rig, i, n) for i, n in enumerate(names)))
        assert [a.status_code for a in answers] == [202] * 30, [a.text for a in answers]
        answered = [j for a in answers for j in a.json()["job_ids"]]
        rows = await jobs()
        assert len(set(answered)) == 60
        assert {str(j.id) for j in rows} == set(answered)
        counts: dict[str, int] = {}
        for job in rows:
            name = str(label_of(job)["primary_id"])
            counts[name] = counts.get(name, 0) + 1
        assert counts == dict.fromkeys(names, 2)  # no order is promised, only the multiset
        assert tokens_left() == 90.0  # 30 accepted deliveries paid one token each
        await until(all_jobs_done, timeout=60.0)

        async def logged() -> bool:
            return len([c for c in await calls() if c.outcome == "printed"]) == 30

        # The call-log row is written after the answer, outside the gate, and a failing write is
        # only logged: all 30 must be there, with no "could not record" warning.
        await until(logged, timeout=30.0)
        # No duration is asserted here: the 5 second budget is proved by order with a silent
        # printer (``test_every_answer_completes_while_the_printer_is_still_silent``), and a
        # limit on real work fails on a slow runner for nothing. The call log must still hold a
        # duration for every call (the operator reads it in the call list).
        assert all(c.duration_ms >= 0 for c in await calls())
        # every refusal on the way was the admission bound, so a rise in refusals stays visible
        refused = [c for c in await calls() if c.http_status == 429]
        assert {c.reason for c in refused} <= {"admission_busy"}, [c.reason for c in refused]
    assert "Could not record a webhook call" not in caplog.text


async def test_only_a_few_deliveries_write_at_once_so_a_burst_never_locks_the_database(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Root cause of ``database is locked`` under 30 concurrent deliveries (a 500 for Kept): each
    delivery writes in about a dozen short transactions and SQLite wakes its waiting writers in no
    fixed order, so with all of them writing at once one writer waits past the 5 s busy timeout.
    The receiver therefore lets only ``ADMISSION`` deliveries work at a time. A slow accept holds
    each admitted delivery in place; the others must wait outside, answering nothing yet."""
    from app.services.print_service import PrintService

    real = PrintService.accept_deferred_job
    inside = {"now": 0, "max": 0}
    gate = asyncio.Event()

    async def slow_accept(self: PrintService, *args: Any, **kw: Any) -> Any:
        inside["now"] += 1
        inside["max"] = max(inside["max"], inside["now"])
        try:
            await gate.wait()
            return await real(self, *args, **kw)
        finally:
            inside["now"] -= 1

    async def admitted() -> bool:
        return inside["now"] >= kept_execute.ADMISSION

    monkeypatch.setattr(PrintService, "accept_deferred_job", slow_accept)
    monkeypatch.setattr(kept_execute, "ADMISSION_WAIT_S", 60.0)  # this test is about the bound
    deliveries = 12
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        sends = [
            asyncio.create_task(
                rig.send(
                    body(code=code_n(i), name=f"Gated {i}", target_id=f"gate-{i}"),
                    t=now_t(),
                    delivery=f"gate-{i}",
                )
            )
            for i in range(deliveries)
        ]
        await until(admitted, timeout=20.0)
        await asyncio.sleep(0.5)  # the others had every chance to get in
        assert inside["max"] == kept_execute.ADMISSION
        gate.set()
        answers = await asyncio.gather(*sends)
        assert [a.status_code for a in answers] == [202] * deliveries, [a.text for a in answers]
        assert len(await jobs()) == deliveries
        await until(all_jobs_done, timeout=60.0)


@pytest.mark.timeout(40)  # a missing deadline fails the test, it does not hang the run
async def test_a_delivery_that_cannot_get_a_place_in_time_answers_429_and_stores_nothing(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A late answer would show Kept an error for a label that printed, and a new Print would
    print it twice, so the wait for a place is bounded: past it, a fast 429 with nothing stored."""
    from app.services.print_service import PrintService

    real = PrintService.accept_deferred_job
    gate = asyncio.Event()

    async def held_accept(self: PrintService, *args: Any, **kw: Any) -> Any:
        await gate.wait()
        return await real(self, *args, **kw)

    monkeypatch.setattr(PrintService, "accept_deferred_job", held_accept)
    # A short wait, so the refusal is near its own bound and a bound far longer is seen at once
    # (``ends_near``): the test reads the constant the code reads.
    wait_s = 0.2
    monkeypatch.setattr(kept_execute, "ADMISSION_WAIT_S", wait_s)
    total = kept_execute.ADMISSION + 2

    async def sent(i: int) -> Any:
        return await rig.send(
            body(code=code_n(i), name=f"Held {i}", target_id=f"held-{i}"),
            t=now_t(),
            delivery=f"held-{i}",
        )

    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        sends = [asyncio.create_task(sent(i)) for i in range(total)]

        async def two_refused() -> bool:
            return sum(1 for send in sends if send.done()) >= 2

        # By order: with the gate still closed the two deliveries that cannot get a place are
        # answered by the bound of the wait (``ADMISSION_WAIT_S``, here 0.2 s), and that it is
        # **that** bound is pinned relatively (``ends_near``: the configured wait plus a slack no
        # slow runner uses up), so a refusal after 50 s fails.
        try:
            async with ends_near(wait_s):
                await until(two_refused, timeout=HANG_BOUND_S)
        finally:
            done = [send for send in sends if send.done()]
            if len(done) != 2:  # let the held deliveries end, so the rig can shut down
                gate.set()
                await asyncio.wait(sends, timeout=30.0)
        assert len(done) == 2, f"{len(done)} answers with the gate closed"
        refused = [send.result() for send in done]
        for answer in refused:
            assert (answer.status_code, code_of(answer)) == (429, "rate_limit_exceeded")
            assert answer.headers["Retry-After"] == "2"
        # nothing of the refused two was stored, and no cap token was taken for them
        states = [r for r in await kept_rows() if r.scope_key.startswith(once.STATE_PREFIX)]
        assert len(states) == kept_execute.ADMISSION
        assert tokens_left() == float(kept_execute.CAP_PER_MINUTE - kept_execute.ADMISSION)
        gate.set()
        rest = list(await asyncio.gather(*sends))
        assert sorted(a.status_code for a in rest) == [202] * kept_execute.ADMISSION + [429] * 2

        async def logged() -> bool:
            return len([c for c in await calls() if c.reason == "admission_busy"]) == 2

        await until(logged, timeout=20.0)
        await until(all_jobs_done, timeout=60.0)
    assert len(await jobs()) == kept_execute.ADMISSION  # one copy each, none for the refused two


async def test_every_answer_completes_while_the_printer_is_still_silent(
    _tape_backend,
) -> None:
    """The property behind Kept's 5 second budget is that an answer does not wait for the printer.
    It is proved by **order**, not by a stopwatch: the printer never answers its status query
    until the test lets it, every answer completes while that gate is still closed, and only then
    is the gate opened. An answer that waited for the printer would hang on the gate. The bound
    on each send only turns such a hang into a failure; it is not the property, so a runner that
    is two or three times slower cannot turn a correct hub red (CI of 1.9.0 P4: one delivery
    needed over 5 seconds on a slow runner and failed the test for nothing)."""
    release = gate_preflight(_tape_backend)
    async with rig_with_web(_tape_backend) as rig:
        try:
            await set_rules(INBOX, COPIES5)
            for i in range(10):
                async with asyncio.timeout(HANG_BOUND_S):
                    resp = await rig.send(
                        body(code=code_n(i), name=f"Slow {i}", copies=2),
                        t=now_t(),
                        delivery=f"slow-{i}",
                    )
                # (``release`` is only set in the ``finally`` below: the answer came while the
                # printer was silent, by the order of this code and not by an assertion.)
                assert resp.status_code == 202, resp.text
                assert len(resp.json()["job_ids"]) == 2
            # Every answer came while the printer was silent: the 20 jobs exist and none ended.
            rows = await jobs()
            assert len(rows) == 20
            assert not any(j.state == "done" for j in rows)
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
    # The observable contract: with the bucket empty, a duplicate still answers 200 and every
    # refusal keeps its own code. Never a 429, which a request that reached the cap would get.
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        first = await rig.send(raw, t=t, delivery="d-first")
        assert first.status_code == 202
        while kept_execute.cap_limiter.check_and_consume_with_retry_after(
            kept_execute.CAP_KEY, limit_per_minute=kept_execute.CAP_PER_MINUTE
        )[0]:
            pass
        assert tokens_left() == 0.0
        answers = [
            await rig.send(raw, t=t, delivery="d-other-id"),  # a duplicate of the signed message
            await rig.send(raw, t=t, delivery="d-first"),  # and by delivery id
            await rig.send(body(name="Other"), t=now_t(), signature="t=1,v1=" + "0" * 64),
            await rig.send(body(name="Other"), t=now_t(), content_type="text/plain"),
            await rig.send(body(name="Other", copies=0), t=now_t(), delivery="d-p"),
            await rig.send(body(name="Other", copies=11), t=now_t(), delivery="d-c"),
            await rig.send(body(name="Other"), t=now_t(), delivery=None),
            await rig.send(b" " * (64 * 1024 + 1)),
        ]
        assert [r.status_code for r in answers] == [200, 200, 401, 415, 422, 422, 400, 413]
        assert [r.json()["detail"]["error_code"] for r in answers[2:]] == [
            "invalid_signature",
            "json_required",
            "kept_label_invalid",
            "kept_copies_too_many",
            "delivery_id_invalid",
            "body_too_large",
        ]
        assert tokens_left() == 0.0
        assert len(await jobs()) == 1


async def test_a_refusal_after_reserve_refunds_the_token(_tape_backend, frozen_cap) -> None:
    # (The refusal comes from the prepare step, after the cap and before the reservation.)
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
    assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
    assert len(await jobs()) == 1
    return raw, t


@pytest.mark.parametrize("scenario", ["duplicate", "rules_changed", "closed_late"])
async def test_a_duplicate_a_rules_change_and_a_closed_late_delivery_never_consume_the_cap(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    # These answer in the once-only settle, before the cap is reached: the cap is not even asked.
    async with rig_with_web(_tape_backend) as rig:
        if scenario == "duplicate":
            await set_rules(INBOX, COPIES5)
            raw, t = body(), now_t()
            assert (await rig.send(raw, t=t, delivery="d-A")).status_code == 202
        elif scenario == "rules_changed":
            await _partial(rig, monkeypatch)
            await bump_version()
        else:
            await set_rules(INBOX, COPIES5)
            crash_finalize_delivery(monkeypatch, RuntimeError("closed late"))
            assert (await rig.send(body(), t=now_t(), delivery="d-A")).status_code == 409
        real = kept_execute.cap_limiter.check_and_consume_with_retry_after
        asked = {"n": 0}

        def spy(*args: Any, **kw: Any) -> Any:
            asked["n"] += 1
            return real(*args, **kw)

        monkeypatch.setattr(kept_execute.cap_limiter, "check_and_consume_with_retry_after", spy)
        before = tokens_left()
        if scenario == "duplicate":
            resp = await rig.send(raw, t=now_t(), delivery="d-A")
            assert resp.status_code == 200 and resp.json()["outcome"] == "duplicate"
        elif scenario == "rules_changed":
            resp = await rig.send(body(copies=3, name="Again"), t=now_t(), delivery="d-A")
            assert (resp.status_code, code_of(resp)) == (409, "kept_rules_changed")
        else:
            resp = await rig.send(body(name="Again"), t=now_t(), delivery="d-A")
            assert resp.status_code == 200 and resp.json()["outcome"] == "duplicate"
        assert asked["n"] == 0
        assert tokens_left() == before


@pytest.mark.parametrize("scenario", ["incomplete", "prepare_refused", "storage_failed"])
async def test_a_run_that_reaches_the_cap_and_claims_nothing_refunds_the_token(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        if scenario == "incomplete":  # units held by a crashed run
            await set_rules(INBOX, COPIES5)
            crash_finalize(monkeypatch, 1, _Crash())
            with pytest.raises(_Crash):
                await rig.send(body(), t=now_t(), delivery="d-A")
            before = tokens_left()
            resp = await rig.send(body(name="Again"), t=now_t(), delivery="d-A")
            assert (resp.status_code, code_of(resp)) == (409, "kept_delivery_incomplete")
        elif scenario == "prepare_refused":  # a resume whose printer went away
            await _partial(rig, monkeypatch)
            await set_printer_enabled("tape-1", False)
            before = tokens_left()
            resp = await rig.send(body(copies=3, name="Again"), t=now_t(), delivery="d-A")
            assert (resp.status_code, code_of(resp)) == (503, "kept_label_printer_unavailable")
        else:  # an unexpected failure before the first claim
            await set_rules(INBOX, COPIES5)
            assert (await rig.send(body(), t=now_t(), delivery="d-0")).status_code == 202

            async def broken(*_a: Any, **_kw: Any) -> Any:
                raise RuntimeError("unexpected")

            monkeypatch.setattr(once, "reserve", broken)
            before = tokens_left()
            resp = await rig.send(body(name="Again"), t=now_t(), delivery="d-B")
            assert (resp.status_code, code_of(resp)) == (500, "kept_label_failed")
        assert before < float(kept_execute.CAP_PER_MINUTE)  # an earlier claim kept its token
        assert tokens_left() == before


async def test_a_request_that_claimed_a_unit_keeps_its_token(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        raw, t = await _partial(rig, monkeypatch)
        # The failed run claimed its first unit and paid, although it answered 409.
        assert tokens_left() == 119.0
        resumed = await rig.send(raw, t=t, delivery="d-A")  # the resume claims the other two
        assert resumed.status_code == 202, resumed.text
        assert tokens_left() == 118.0
    assert len(await jobs()) == 3


async def test_burst_of_parked_deliveries_stops_at_inbox_full_409(
    _tape_backend, frozen_cap
) -> None:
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
        assert tokens_left() == 117.0  # three accepted paid; the five inbox_full refusals refunded
        # Room made, the same label can be sent again and is accepted (it was not remembered).
        await set_store(rig, {"inbox.max_items": 10})
        again = await rig.send(
            body(code=code_n(3), name="Parked 3", target_id="parked-3"),
            t=now_t(),
            delivery="parked-3",
        )
        assert again.status_code == 202, again.text
