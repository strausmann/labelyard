# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The pure parts of the accepted-once rule (1.9.0 P5a, #489, ADR 0086).

The database-backed parts are in ``tests/integration/test_kept_once_database.py``.
"""

from __future__ import annotations

import asyncio
import hashlib
from uuid import uuid4

import pytest
from app.inbox.rules import ResolvedDecision
from app.integrations.kept.once import (
    DeliveryLocks,
    ExpectedUnits,
    decode_ids,
    delivery_binding,
    delivery_id_valid,
    delivery_scope,
    encode_ids,
    fingerprint_of,
    signature_scope,
    state_scope,
    stored_outcome,
    unit_scope,
)

# The check constraint of inbox_idempotency.outcome.
CONSTRAINT = {"parked", "merged", "printed"}
DIGEST = "a" * 64
BINDING = delivery_binding("loc", "thing", "t1")


def decision(
    *, printer: str | None = "p1", sheet_type: str | None = None, copies: int = 1
) -> ResolvedDecision:
    return ResolvedDecision(
        target="print_now",
        printer=printer,
        sheet_type=sheet_type,
        layout={"kind": "content_type", "content_type": "qr_two_lines"},
        cut="full",
        copies=copies,
    )


def test_every_outcome_the_route_can_produce_is_storable() -> None:
    for outcome in ("printed", "parked", "mixed", "skipped", "test"):
        assert stored_outcome(outcome) in CONSTRAINT
    # The raw answer values would violate the check; they are never stored as they are.
    assert {"mixed", "skipped", "test", "duplicate"}.isdisjoint(CONSTRAINT)
    assert [stored_outcome(o) for o in ("printed", "mixed", "skipped", "test")] == ["printed"] * 4


def test_all_merged_park_stores_merged() -> None:
    assert stored_outcome("parked", all_merged=True) == "merged"
    assert stored_outcome("parked") == "parked"
    assert stored_outcome("printed", all_merged=True) == "printed"


def test_delivery_id_validity_table() -> None:
    assert not delivery_id_valid("")
    assert delivery_id_valid("x")
    assert delivery_id_valid("x" * 128)
    assert not delivery_id_valid("x" * 129)
    assert delivery_id_valid("a b~!")
    assert not delivery_id_valid("a\nb")
    assert not delivery_id_valid("a\x7fb")
    assert not delivery_id_valid("grün")
    assert not delivery_id_valid(None)
    assert not delivery_id_valid(12)


def test_delivery_ids_with_colons_cannot_collide() -> None:
    scopes = {delivery_scope(value, BINDING) for value in ("x", "x:park", "x:print:0:0")}
    assert len(scopes) == 3
    assert delivery_scope("x", BINDING) == (
        "kept-webhook:" + hashlib.sha256(f"x\n{BINDING}".encode()).hexdigest()
    )
    assert delivery_scope("x", BINDING) != delivery_scope("x", delivery_binding("l", "thing", "t2"))
    assert "x" not in delivery_scope("x", BINDING)  # the id never appears in clear


def test_scopes_have_distinct_namespaces() -> None:
    d0 = DIGEST
    assert state_scope(d0) == f"kept-webhook-state:{d0}"
    assert signature_scope(d0) == f"kept-webhook-sig:{d0}"
    assert unit_scope(d0, "print:0:2") == f"kept-webhook-unit:{d0}:print:0:2"
    with pytest.raises(ValueError, match="unit name"):
        unit_scope(d0, "print:x")
    with pytest.raises(ValueError, match="unit name"):
        unit_scope(d0, "park:1")


def test_ids_round_trip_and_reject_unknown_tags() -> None:
    items, jobs = [uuid4(), uuid4()], [uuid4()]
    assert decode_ids(encode_ids(items, jobs)) == (items, jobs)
    assert decode_ids(None) == ([], [])
    assert decode_ids([]) == ([], [])
    with pytest.raises(ValueError, match="tagged"):
        decode_ids(["x:" + str(uuid4())])
    with pytest.raises(ValueError, match="tagged"):
        decode_ids(["nonsense"])


def test_expected_units_name_every_effect_and_round_trip() -> None:
    expected = ExpectedUnits(park=True, print_copies=(2, 1), fingerprint="0123456789abcdef")
    assert expected.units() == ["park", "print:0:0", "print:0:1", "print:1:0"]
    stored = expected.encode("r1")
    assert stored == "v=r1;d=0123456789abcdef;p=1;c=2,1"
    assert ExpectedUnits.decode(stored) == ("r1", expected)
    none = ExpectedUnits(park=False, print_copies=(), fingerprint="0123456789abcdef")
    assert none.units() == []
    assert ExpectedUnits.decode(none.encode("r1")) == ("r1", none)
    with pytest.raises(ValueError, match="stored plan"):
        ExpectedUnits.decode("garbage")
    with pytest.raises(ValueError, match="cannot carry"):
        expected.encode("a;b")
    with pytest.raises(ValueError, match="cannot carry"):
        ExpectedUnits(True, (), "short").encode("r1")


def test_fingerprint_resolves_a_missing_printer_to_the_default() -> None:
    same_a = fingerprint_of([decision(printer=None)], "p1")
    same_b = fingerprint_of([decision(printer="p1")], "p1")
    other_default = fingerprint_of([decision(printer=None)], "p2")
    assert same_a == same_b != other_default
    assert len(same_a) == 16
    assert same_a != fingerprint_of([decision(printer="p1", copies=2)], "p1")
    assert same_a != fingerprint_of([decision(printer="p1", sheet_type="s")], "p1")
    assert fingerprint_of([decision(), decision(copies=2)], "p") != fingerprint_of(
        [decision(copies=2), decision()], "p"
    )


async def test_delivery_locks_are_taken_in_sorted_order_and_removed_when_idle() -> None:
    locks = DeliveryLocks()
    assert DeliveryLocks.keys_for("x", DIGEST) == sorted(DeliveryLocks.keys_for("x", DIGEST))
    sig_key = ("sig", DIGEST)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def holder() -> None:  # holds the digest lock only: a second request meets it
        async with locks.hold(delivery_id="other", digest=DIGEST):
            entered.set()
            await release.wait()

    first = asyncio.create_task(holder())
    await entered.wait()

    async def second() -> None:
        async with locks.hold(delivery_id="x", digest=DIGEST) as held:
            await held.lock_d0("d0")

    task = asyncio.create_task(second())
    await asyncio.sleep(0.05)
    id_key = ("id", hashlib.sha256(b"x").hexdigest())
    # The id lock is already held while the request waits for the digest lock: sorted order.
    assert locks._entries[id_key].lock.locked()
    assert locks._entries[sig_key].lock.locked()
    assert ("d0", "d0") not in locks._entries
    release.set()
    await asyncio.gather(first, task)
    assert len(locks) == 0  # removed when idle


async def test_the_d0_lock_is_last_and_in_its_own_namespace() -> None:
    locks = DeliveryLocks()
    async with locks.hold(delivery_id="x", digest=DIGEST) as held:
        await held.lock_d0(DIGEST)  # a creator: D0 equals its digest, no self-deadlock
        await held.lock_d0(DIGEST)  # again: a no-op
        assert len(locks) == 3
        await held.lock_d0("another")  # a re-resolve: the first d0 lock is released
        assert ("d0", DIGEST) not in locks._entries
        assert ("d0", "another") in locks._entries
    assert len(locks) == 0


async def test_a_cancelled_waiter_leaves_no_entry_behind() -> None:
    locks = DeliveryLocks()
    ready = asyncio.Event()
    stop = asyncio.Event()

    async def holder() -> None:
        async with locks.hold(delivery_id="x", digest=DIGEST):
            ready.set()
            await stop.wait()

    first = asyncio.create_task(holder())
    await ready.wait()
    waiter = asyncio.create_task(locks.hold(delivery_id="x", digest=DIGEST).__aenter__())
    await asyncio.sleep(0.02)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    stop.set()
    await first
    assert len(locks) == 0
