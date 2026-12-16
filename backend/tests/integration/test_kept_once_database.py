# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A signed Kept delivery is accepted once, against the real table and constraint.

(1.9.0 P5a, #489, ADR 0086, spec 6.3.) The concurrency tests drive the module through a small
stand-in for ``process_delivery`` (Task 8) with event-gated interleavings and real database
transactions. Every lock claim has a counter-test: the same scenario with ``NoLocks`` goes red.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.inbox import idempotency as idem
from app.integrations.kept import once
from app.integrations.kept.once import (
    AlreadyFinal,
    Claimed,
    Created,
    DeliveryLocks,
    Duplicate,
    Existing,
    ExpectedUnits,
    ReleaseAfterFinalError,
    Reserved,
    Resume,
    RulesChanged,
    attach_digest,
    claim_unit,
    decode_ids,
    delivery_binding,
    delivery_scope,
    duplicate_of,
    encode_ids,
    finalize_delivery,
    finalize_unit,
    is_complete,
    peek_duplicate,
    record_test,
    release_failed,
    release_unit,
    reserve,
    resolve,
    resolved_by_delivery_id,
    settle_open,
    signature_scope,
    state_scope,
    unit_scope,
)
from app.models.inbox import InboxIdempotency
from app.repositories.write_lock import write_transaction
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

FP = "0123456789abcdef"
FP2 = "fedcba9876543210"
PARK = ExpectedUnits(park=True, print_copies=(), fingerprint=FP)
THREE = ExpectedUnits(park=False, print_copies=(3,), fingerprint=FP)
EMPTY = ExpectedUnits(park=False, print_copies=(), fingerprint=FP)
TIMEOUT = 20


def signed(n: int) -> str:
    return hashlib.sha256(f"invented-signed-message-{n}".encode()).hexdigest()


S0, S1, S2 = signed(0), signed(1), signed(2)
BIND = delivery_binding("loc-1", "thing", "thing-1")
OTHER = delivery_binding("loc-1", "thing", "thing-2")

Factory = async_sessionmaker[AsyncSession]


@pytest.fixture
def factory(async_session_factory: Factory) -> Factory:
    return async_session_factory


@pytest.fixture
async def session(factory: Factory):
    async with factory() as s:
        yield s


async def rows(factory: Factory, prefix: str) -> list[InboxIdempotency]:
    async with factory() as s:
        found = await s.execute(
            select(InboxIdempotency).where(InboxIdempotency.scope_key.like(f"{prefix}%"))  # type: ignore[attr-defined]
        )
        return list(found.scalars())


async def count_state(factory: Factory) -> int:
    return len(await rows(factory, once.STATE_PREFIX))


async def count_all(factory: Factory) -> int:
    async with factory() as s:
        return (await s.execute(select(func.count()).select_from(InboxIdempotency))).scalar_one()


async def make(
    session: AsyncSession, delivery_id: str = "A", digest: str = S0, expected: ExpectedUnits = PARK
) -> str:
    made = await reserve(
        session,
        delivery_id=delivery_id,
        binding=BIND,
        digest=digest,
        rules_version="r1",
        expected=expected,
    )
    assert isinstance(made, Created)
    return made.d0


async def run_unit(session: AsyncSession, d0: str, unit: str) -> tuple[list, list]:
    assert isinstance(await claim_unit(session, d0=d0, unit=unit), Claimed)
    items, jobs = [uuid4()], [uuid4()]
    await finalize_unit(session, d0=d0, unit=unit, item_ids=items, job_ids=jobs)
    return items, jobs


# --- storage ---


@pytest.mark.parametrize("outcome", ["printed", "parked", "mixed", "skipped", "test"])
async def test_every_outcome_the_route_can_produce_is_storable(
    factory: Factory, session: AsyncSession, outcome: str
) -> None:
    d0 = await make(session, expected=EMPTY)
    assert await finalize_delivery(session, d0=d0, outcome=outcome)  # type: ignore[arg-type]
    [state] = await rows(factory, state_scope(d0))
    assert state.outcome in ("parked", "merged", "printed")


async def test_the_raw_answer_values_violate_the_check_constraint(session: AsyncSession) -> None:
    for raw in ("mixed", "skipped", "test", "duplicate"):
        with pytest.raises(IntegrityError):
            session.add(InboxIdempotency(scope_key=f"raw-{raw}", request_hash="h", outcome=raw))
            await session.flush()
        await session.rollback()


async def test_all_merged_park_stores_merged(factory: Factory, session: AsyncSession) -> None:
    d0 = await make(session)
    await run_unit(session, d0, "park")
    assert await finalize_delivery(session, d0=d0, outcome="parked", all_merged=True)
    [state] = await rows(factory, state_scope(d0))
    assert state.outcome == "merged"


async def test_a_reserved_row_has_null_ids_and_the_placeholder_outcome(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    for scope in (state_scope(d0), signature_scope(S0), delivery_scope("A", BIND)):
        [row] = await rows(factory, scope)  # a fresh session, not the writer's identity map
        assert row.job_ids is None
        assert row.outcome == "parked"
        assert row.settled_at is not None  # nothing settles a Kept row later


async def test_reserved_is_decided_from_the_python_value_for_json_null_and_unset(
    factory: Factory, session: AsyncSession
) -> None:
    session.add(
        InboxIdempotency(scope_key="k-null", request_hash="h", outcome="parked", job_ids=None)
    )
    session.add(InboxIdempotency(scope_key="k-unset", request_hash="h", outcome="parked"))
    session.add(
        InboxIdempotency(scope_key="k-empty", request_hash="h", outcome="parked", job_ids=[])
    )
    await session.commit()
    async with factory() as fresh:
        found = {r.scope_key: r for r in (await fresh.execute(select(InboxIdempotency))).scalars()}
        assert once._reserved(found["k-null"]) and once._reserved(found["k-unset"])
        assert not once._reserved(found["k-empty"])  # an empty list is final
        sql_null: dict[str, int] = dict(
            (
                await fresh.execute(
                    text("SELECT scope_key, job_ids IS NULL FROM inbox_idempotency")
                )
            ).all()
        )
    # A JSON column stores None as the JSON value null, not as SQL NULL: SQL cannot decide this
    # (never SQL NULL, so ``job_ids IS NULL`` would call a reserved row final).
    assert sql_null["k-null"] == sql_null["k-unset"] == 0


async def test_duplicate_of_a_reserved_row_answers_empty_ids_and_of_a_final_row_its_ids(
    session: AsyncSession,
) -> None:
    d0 = await make(session)
    assert await duplicate_of(session, d0) == Duplicate([], [])
    items, jobs = await run_unit(session, d0, "park")
    assert await finalize_delivery(session, d0=d0, outcome="parked")
    assert await duplicate_of(session, d0) == Duplicate(items, jobs)


async def test_multi_line_park_returns_all_ids(factory: Factory, session: AsyncSession) -> None:
    d0 = await make(session)
    assert isinstance(await claim_unit(session, d0=d0, unit="park"), Claimed)
    items, jobs = [uuid4() for _ in range(4)], [uuid4() for _ in range(4)]
    await finalize_unit(session, d0=d0, unit="park", item_ids=items, job_ids=jobs)
    assert await finalize_delivery(session, d0=d0, outcome="parked")
    assert await duplicate_of(session, d0) == Duplicate(items, jobs)
    [state] = await rows(factory, state_scope(d0))
    assert state.item_id == items[0]
    assert decode_ids(state.job_ids) == (items, jobs)


async def test_finalize_delivery_copies_the_ids_to_both_aliases(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    items, jobs = await run_unit(session, d0, "park")
    assert await finalize_delivery(session, d0=d0, outcome="parked")
    for scope in (signature_scope(S0), delivery_scope("A", BIND)):
        [alias] = await rows(factory, scope)
        assert decode_ids(alias.job_ids) == (items, jobs)
    # A replay under a fresh delivery id answers the first result's ids.
    assert await peek_duplicate(session, delivery_id="fresh", digest=S0) == Duplicate(items, jobs)


async def test_same_delivery_id_with_another_body_is_a_duplicate_not_a_conflict(
    session: AsyncSession,
) -> None:
    d0 = await make(session)
    items, jobs = await run_unit(session, d0, "park")
    await finalize_delivery(session, d0=d0, outcome="parked")
    # Kept's repeat: the same id, a new signed message (sent_at differs).
    assert await resolve(session, delivery_id="A", binding=BIND, digest=S1) == d0
    assert await resolved_by_delivery_id(session, delivery_id="A", binding=BIND, digest=S1)
    await attach_digest(session, d0=d0, digest=S1, delivery_id="A", binding=BIND)
    assert await peek_duplicate(session, delivery_id="A", digest=S1) == Duplicate(items, jobs)


async def test_same_signed_message_with_a_fresh_delivery_id_is_a_duplicate_when_final(
    session: AsyncSession,
) -> None:
    d0 = await make(session)
    assert (
        await peek_duplicate(session, delivery_id="B", digest=S0) is None
    )  # open: not a duplicate
    items, jobs = await run_unit(session, d0, "park")
    await finalize_delivery(session, d0=d0, outcome="parked")
    assert await peek_duplicate(session, delivery_id="B", digest=S0) == Duplicate(items, jobs)
    assert await peek_duplicate(session, delivery_id="B", digest=S1) is None  # unknown digest


async def test_peek_duplicate_is_read_only_and_ignores_an_open_delivery(
    factory: Factory, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    d0 = await make(session)
    before = await count_all(factory)

    def forbidden(_session: AsyncSession):
        raise AssertionError("a read-only fast path must not open a write transaction")

    monkeypatch.setattr(once, "write_transaction", forbidden)
    assert await peek_duplicate(session, delivery_id="A", digest=S0) is None
    assert await peek_duplicate(session, delivery_id="A", digest=S2) is None
    assert await resolve(session, delivery_id="A", binding=BIND, digest=S2) == d0  # by the id alias
    assert await resolve(session, delivery_id="Z", binding=BIND, digest=S2) is None
    assert await count_all(factory) == before


# --- creation and aliases ---


async def test_two_concurrent_reserves_one_fresh_one_duplicate(factory: Factory) -> None:
    async def one(delivery_id: str):
        async with factory() as s:
            return await reserve(
                s,
                delivery_id=delivery_id,
                binding=BIND,
                digest=S0,
                rules_version="r1",
                expected=PARK,
            )

    results = await asyncio.wait_for(asyncio.gather(one("A"), one("A")), TIMEOUT)
    assert sorted(type(r).__name__ for r in results) == ["Created", "Existing"]
    assert await count_state(factory) == 1


async def test_a_lost_creation_race_leaves_the_loser_no_row(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_insert = once._insert

    async def yielding_insert(*args, **kwargs):
        done = await real_insert(*args, **kwargs)
        await asyncio.sleep(0.05)  # a yield point after each insert: the other request may run
        return done

    monkeypatch.setattr(once, "_insert", yielding_insert)

    async def one(delivery_id: str):
        async with factory() as s:
            return await reserve(
                s,
                delivery_id=delivery_id,
                binding=BIND,
                digest=S0,
                rules_version="r1",
                expected=PARK,
            )

    results = await asyncio.wait_for(asyncio.gather(one("A"), one("B")), TIMEOUT)
    assert sorted(type(r).__name__ for r in results) == ["Created", "Existing"]
    assert {r.d0 for r in results} == {S0}
    assert await count_state(factory) == 1
    assert len(await rows(factory, once.SIGNATURE_PREFIX)) == 1
    # Exactly one delivery-id alias: the winner's. The loser's rolled back with its attempt.
    assert len(await rows(factory, once.DELIVERY_PREFIX)) == 1


async def test_a_request_meeting_an_existing_open_delivery_keeps_its_new_alias(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    assert isinstance(
        await reserve(
            session, delivery_id="A", binding=BIND, digest=S1, rules_version="r1", expected=PARK
        ),
        Existing,
    )
    await attach_digest(session, d0=d0, digest=S1, delivery_id="A", binding=BIND)
    assert await resolve(session, delivery_id="other", binding=BIND, digest=S1) == d0
    assert len(await rows(factory, once.SIGNATURE_PREFIX)) == 2  # S0 and S1, both kept
    assert await count_state(factory) == 1


async def test_a_request_that_matches_an_existing_signed_message_resumes_that_delivery_whatever_its_delivery_id(  # noqa: E501
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    assert await resolve(session, delivery_id="B", binding=BIND, digest=S0) == d0
    assert not await resolved_by_delivery_id(session, delivery_id="B", binding=BIND, digest=S0)
    await attach_digest(session, d0=d0, digest=S0, delivery_id=None)
    # Spec 6.3: an id that arrives with already-known signed bytes is unsigned and attacker
    # chosen; it is not recorded, so Kept's genuine later delivery with that id is not dropped.
    assert await rows(factory, delivery_scope("B", BIND)) == []
    assert await resolve(session, delivery_id="B", binding=BIND, digest=S2) is None


async def test_a_new_signed_message_with_the_same_delivery_id_resumes_the_same_delivery(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    assert (
        await resolve(session, delivery_id="A", binding=BIND, digest=S1) == d0
    )  # Kept's Try again
    assert await resolved_by_delivery_id(session, delivery_id="A", binding=BIND, digest=S1)
    await attach_digest(session, d0=d0, digest=S1, delivery_id="A", binding=BIND)
    assert await resolve(session, delivery_id="other", binding=BIND, digest=S1) == d0
    assert await count_state(factory) == 1


async def test_units_are_scoped_to_the_canonical_digest_not_the_delivery_id(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session, expected=THREE)
    via_signature = await resolve(session, delivery_id="B", binding=BIND, digest=S0)
    via_id = await resolve(session, delivery_id="A", binding=BIND, digest=S1)
    assert via_signature == via_id == d0
    assert unit_scope(via_signature, "print:0:0") == unit_scope(via_id, "print:0:0")
    assert isinstance(await claim_unit(session, d0=via_signature, unit="print:0:0"), Claimed)
    assert isinstance(await claim_unit(session, d0=via_id, unit="print:0:0"), Reserved)
    assert len(await rows(factory, once.UNIT_PREFIX)) == 1


async def test_delivery_alias_without_a_state_row_is_none_for_reserve(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    async with factory() as other:
        await other.execute(
            text("DELETE FROM inbox_idempotency WHERE scope_key = :k"), {"k": state_scope(d0)}
        )
        await other.commit()
    again = await reserve(
        session, delivery_id="A", binding=BIND, digest=S0, rules_version="r1", expected=PARK
    )
    assert isinstance(again, Created)  # the stale aliases were replaced, not trusted
    assert await count_state(factory) == 1


# --- precedence ---


async def test_settle_open_under_another_version_answers_rules_changed_only_when_a_unit_row_exists(
    session: AsyncSession,
) -> None:
    d0 = await make(session, expected=THREE)
    other = ExpectedUnits(False, (2,), FP2)
    # (2) no unit row: nothing was done, so the plan is rewritten and the delivery resumes.
    assert (
        await settle_open(session, d0=d0, rules_version="r2", fingerprint=FP2, expected=other)
        == Resume()
    )
    state = await idem.fetch(session, state_scope(d0))
    assert ExpectedUnits.decode(state.request_hash) == ("r2", other)  # type: ignore[union-attr]
    # A unit row exists now.
    assert isinstance(await claim_unit(session, d0=d0, unit="print:0:0"), Claimed)
    # (3) another version or another fingerprint: rules changed.
    assert (
        await settle_open(session, d0=d0, rules_version="r3", fingerprint=FP2, expected=other)
        == RulesChanged()
    )
    assert (
        await settle_open(session, d0=d0, rules_version="r2", fingerprint=FP, expected=other)
        == RulesChanged()
    )
    # (4) the same version and fingerprint: resume.
    assert (
        await settle_open(session, d0=d0, rules_version="r2", fingerprint=FP2, expected=other)
        == Resume()
    )


async def test_settle_open_complete_delivery_is_a_duplicate_whatever_differs(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session, expected=THREE)
    done = [await run_unit(session, d0, f"print:0:{copy}") for copy in range(2)]
    # Two of three final, one never claimed: not complete, so rules changed answers 409.
    assert not await is_complete(session, d0)
    assert (
        await settle_open(session, d0=d0, rules_version="r9", fingerprint=FP2, expected=THREE)
        == RulesChanged()
    )
    done.append(await run_unit(session, d0, "print:0:2"))
    assert await is_complete(session, d0)
    answer = await settle_open(session, d0=d0, rules_version="r9", fingerprint=FP2, expected=THREE)
    assert answer == Duplicate(
        [i for items, _ in done for i in items], [j for _, jobs in done for j in jobs]
    )
    [state] = await rows(factory, state_scope(d0))
    assert state.job_ids is not None  # finalised by the run that found it complete


# --- units ---


async def test_open_delivery_resumes_and_reinserts_the_unit_under_the_unique_key(
    factory: Factory,
) -> None:
    async with factory() as setup:
        d0 = await make(setup, expected=THREE)

    async def claim() -> object:
        async with factory() as s:
            return await claim_unit(s, d0=d0, unit="print:0:0")

    results = await asyncio.wait_for(asyncio.gather(claim(), claim()), TIMEOUT)
    assert sorted(type(r).__name__ for r in results) == ["Claimed", "Reserved"]
    async with factory() as s:
        assert await release_unit(s, d0=d0, unit="print:0:0")
        assert isinstance(await claim_unit(s, d0=d0, unit="print:0:0"), Claimed)  # re-inserted
        done = await run_unit(s, d0, "print:0:1")
        assert await claim_unit(s, d0=d0, unit="print:0:1") == AlreadyFinal(*done)


async def test_release_unit_deletes_only_a_reserved_row(session: AsyncSession) -> None:
    d0 = await make(session, expected=THREE)
    assert not await release_unit(session, d0=d0, unit="print:0:0")  # no row
    await run_unit(session, d0, "print:0:0")
    assert not await release_unit(session, d0=d0, unit="print:0:0")  # final: kept
    assert isinstance(await claim_unit(session, d0=d0, unit="print:0:0"), AlreadyFinal)


async def test_release_failed_removes_nothing_once_any_unit_row_exists(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session, expected=THREE)
    assert isinstance(await claim_unit(session, d0=d0, unit="print:0:0"), Claimed)  # reserved
    before = await count_all(factory)
    assert not await release_failed(session, d0=d0, delivery_id="A", digest=S0)
    await run_unit(session, d0, "print:0:1")  # a final unit as well
    assert not await release_failed(session, d0=d0, delivery_id="A", digest=S0)
    assert await count_all(factory) == before + 1  # only the second unit row was added
    assert (
        await resolve(session, delivery_id="A", binding=BIND, digest=S0) == d0
    )  # the aliases stay


async def test_release_failed_removes_the_state_row_and_aliases_when_no_unit_exists(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    await attach_digest(
        session, d0=d0, digest=S1, delivery_id="A", binding=BIND
    )  # another request's alias
    await attach_digest(session, d0=d0, digest=S2, delivery_id="B", binding=BIND)
    assert await release_failed(session, d0=d0, delivery_id="B", digest=S2)
    assert await count_all(factory) == 0  # the state row and every alias, whoever created it


async def test_release_after_finalisation_is_refused(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    await run_unit(session, d0, "park")
    await finalize_delivery(session, d0=d0, outcome="parked")
    before = await count_all(factory)
    with pytest.raises(ReleaseAfterFinalError):
        await release_unit(session, d0=d0, unit="park")
    with pytest.raises(ReleaseAfterFinalError):
        await release_failed(session, d0=d0, delivery_id="A", digest=S0)
    assert await count_all(factory) == before
    [unit] = await rows(factory, unit_scope(d0, "park"))
    assert unit.job_ids is not None  # the final unit row is untouched


async def test_finalisation_waits_while_a_unit_is_reserved_but_not_final(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session, expected=THREE)
    await run_unit(session, d0, "print:0:0")
    await run_unit(session, d0, "print:0:1")
    assert isinstance(await claim_unit(session, d0=d0, unit="print:0:2"), Claimed)  # reserved
    assert not await finalize_delivery(session, d0=d0, outcome="printed")
    [state] = await rows(factory, state_scope(d0))
    assert state.job_ids is None  # still open
    await finalize_unit(session, d0=d0, unit="print:0:2", item_ids=[], job_ids=[uuid4()])
    assert await finalize_delivery(session, d0=d0, outcome="printed")


async def test_a_never_claimed_unit_keeps_the_delivery_incomplete(session: AsyncSession) -> None:
    d0 = await make(session, expected=THREE)
    await run_unit(session, d0, "print:0:0")
    await run_unit(session, d0, "print:0:1")  # every existing row is final, one unit has no row
    assert not await is_complete(session, d0)
    assert not await finalize_delivery(session, d0=d0, outcome="printed")


async def test_record_test_writes_a_final_state_row_and_its_alias_only(
    factory: Factory, session: AsyncSession
) -> None:
    await record_test(session, digest=S0)
    assert await count_all(factory) == 2
    [state] = await rows(factory, once.STATE_PREFIX)
    [alias] = await rows(factory, once.SIGNATURE_PREFIX)
    assert state.job_ids == [] and alias.job_ids == []
    assert state.outcome == alias.outcome == "printed"
    await record_test(session, digest=S0)  # idempotent
    assert await count_all(factory) == 2
    assert await peek_duplicate(session, delivery_id="any", digest=S0) == Duplicate([], [])


async def test_all_kept_rows_are_purged_after_the_retention(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    await attach_digest(session, d0=d0, digest=S1, delivery_id="A", binding=BIND)
    await run_unit(session, d0, "park")
    await finalize_delivery(session, d0=d0, outcome="parked")
    total = await count_all(factory)
    assert total == 5  # state, two aliases, the id alias is shared, one unit row
    now = datetime.now(UTC)
    assert await idem.purge(session, now=now + timedelta(days=6), days=7) == 0
    assert await idem.purge(session, now=now + timedelta(days=8), days=7) == total
    await session.commit()
    assert await count_all(factory) == 0


async def test_remember_without_settled_keeps_the_existing_behaviour(session: AsyncSession) -> None:
    first = await idem.remember(session, "grocy:k", "h", item_id=None, outcome="parked")
    assert not first.settled  # existing callers: settled_at stays unset until a settlement
    other = await idem.remember(
        session, "grocy:j", "h", item_id=None, outcome="parked", settled=True
    )
    assert other.settled


# --- a stand-in for process_delivery (Task 8) ---


class Refused(Exception):  # noqa: N818 - a failure before the effect was accepted
    pass


class NoLocks:
    """The counter-test: no in-process locks."""

    @asynccontextmanager
    async def hold(self, *, delivery_id: str, digest: str):
        del delivery_id, digest
        yield self

    async def lock_d0(self, d0: str) -> None:
        del d0


@dataclass
class Rig:
    factory: Factory
    locks: DeliveryLocks | NoLocks
    printed: list[str] = field(default_factory=list)


Effect = Callable[[str, str], Awaitable[None]]


async def deliver(
    rig: Rig,
    delivery_id: str,
    digest: str,
    *,
    expected: ExpectedUnits = PARK,
    binding: str = BIND,
    after_resolve: Callable[[str | None], Awaitable[None]] | None = None,
    after_d0_lock: Callable[[str | None], Awaitable[None]] | None = None,
    before_reserve: Callable[[], Awaitable[None]] | None = None,
    effect: Effect | None = None,
) -> str:
    async with (
        rig.factory() as session,
        rig.locks.hold(delivery_id=delivery_id, digest=digest) as held,
    ):
        if before_reserve is not None:
            await before_reserve()  # stands for prepare
        d0 = await resolve(session, delivery_id=delivery_id, binding=binding, digest=digest)
        if after_resolve is not None:
            await after_resolve(d0)
        if d0 is not None:
            await held.lock_d0(d0)
            if after_d0_lock is not None:
                await after_d0_lock(d0)
            d0 = await resolve(
                session, delivery_id=delivery_id, binding=binding, digest=digest
            )  # re-resolve
            if d0 is not None and await idem.fetch(session, state_scope(d0)) is None:
                d0 = None  # an alias without a state row is none
        created = False
        if d0 is None:
            await held.lock_d0(digest)
            made = await reserve(
                session,
                delivery_id=delivery_id,
                binding=binding,
                digest=digest,
                rules_version="r1",
                expected=expected,
            )
            d0, created = made.d0, isinstance(made, Created)
            if not created:
                await held.lock_d0(d0)
        if not created:
            by_id = await resolved_by_delivery_id(
                session, delivery_id=delivery_id, binding=binding, digest=digest
            )
            await attach_digest(
                session, d0=d0, digest=digest, delivery_id=delivery_id if by_id else None
            )
            decided = await settle_open(
                session, d0=d0, rules_version="r1", fingerprint=FP, expected=expected
            )
            if isinstance(decided, Duplicate):
                return "duplicate"
            if isinstance(decided, RulesChanged):
                return "rules_changed"
        state = await idem.fetch(session, state_scope(d0))
        _, plan = ExpectedUnits.decode(state.request_hash)  # type: ignore[union-attr]
        refused = False
        for unit in plan.units():
            if not isinstance(await claim_unit(session, d0=d0, unit=unit), Claimed):
                continue
            try:
                if effect is not None:
                    await effect(d0, unit)
                rig.printed.append(f"{d0}/{unit}")
                await finalize_unit(session, d0=d0, unit=unit, item_ids=[], job_ids=[uuid4()])
            except Refused:
                await release_unit(session, d0=d0, unit=unit)
                refused = True
                break
        if refused:
            await release_failed(session, d0=d0, delivery_id=delivery_id, digest=digest)
            return "refused"
        if await finalize_delivery(session, d0=d0, outcome="printed"):
            return "created" if created else "resumed"
        return "incomplete"


def rig_for(factory: Factory, locks: DeliveryLocks | NoLocks | None = None) -> Rig:
    return Rig(factory, locks if locks is not None else DeliveryLocks())


async def gate(event: asyncio.Event, *, timeout: float = 1.5) -> None:
    """Wait for ``event``; a blocked peer (a held lock) makes this time out, which is the point."""
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(event.wait(), timeout)


async def test_the_same_delivery_id_with_two_different_valid_signatures_concurrently_makes_exactly_one_state_row(  # noqa: E501
    factory: Factory,
) -> None:
    rig = rig_for(factory)
    results = await asyncio.wait_for(
        asyncio.gather(
            deliver(rig, "A", S1, expected=THREE), deliver(rig, "A", S2, expected=THREE)
        ),
        TIMEOUT,
    )
    assert sorted(results) == ["created", "duplicate"] or sorted(results) == ["created", "resumed"]
    assert await count_state(factory) == 1
    assert len(rig.printed) == 3  # each copy once


@pytest.mark.parametrize("locked", [True, False])
async def test_a_replay_of_the_try_again_bytes_racing_the_genuine_try_again_makes_exactly_one_state_row(  # noqa: E501
    factory: Factory, locked: bool
) -> None:
    async with factory() as s:
        await make(s, "A", S0, expected=PARK)  # the original (A, S0) reserved, then crashed
    rig = rig_for(factory, DeliveryLocks() if locked else NoLocks())
    b_done = asyncio.Event()

    async def genuine_waits(d0: str | None) -> None:
        # The genuine Try again (A, S1) resolved the delivery through the id. The replay (B, S1)
        # carries a fresh id and an unknown digest, so it resolved nothing: it must not get ahead
        # of the genuine request's alias recording. Only the locks stop it.
        assert d0 is not None
        await gate(b_done)

    async def replay_done(_d0: str | None) -> None:
        b_done.set()

    async def go_genuine():
        return await deliver(rig, "A", S1, expected=PARK, after_resolve=genuine_waits)

    async def go_replay():
        try:
            return await deliver(rig, "B", S1, expected=PARK, after_resolve=replay_done)
        finally:
            b_done.set()

    await asyncio.wait_for(asyncio.gather(go_genuine(), go_replay()), TIMEOUT)
    states = await count_state(factory)
    if locked:
        assert states == 1  # one delivery: the replay waited and resumed it
        assert len(rig.printed) == len(set(rig.printed)) == 1
    else:
        assert states == 2  # the counter-test: two deliveries, the effect happens twice
        assert len(rig.printed) == 2


async def test_a_creator_takes_its_digest_lock_and_its_d0_lock_without_self_deadlock(
    factory: Factory,
) -> None:
    rig = rig_for(factory)
    assert await asyncio.wait_for(deliver(rig, "A", S0), 5) == "created"
    assert len(rig.locks) == 0  # type: ignore[arg-type]  # removed when idle


async def test_crash_then_a_replay_that_fails_and_releases_then_a_waiting_try_again_makes_exactly_one_d0(  # noqa: E501
    factory: Factory,
) -> None:
    async with factory() as s:
        d0 = await make(s, "A", S0, expected=PARK)  # the original crashed before any unit
    rig = rig_for(factory)
    try_resolved = asyncio.Event()

    async def refuse_after_try_resolved(_d0: str, _unit: str) -> None:
        await gate(try_resolved)  # the Try again resolved D0 while this replay holds the D0 lock
        raise Refused

    async def try_resolved_hook(found: str | None) -> None:
        assert found == d0
        try_resolved.set()

    replay = deliver(rig, "B", S0, expected=PARK, effect=refuse_after_try_resolved)
    try_again = deliver(rig, "A", S1, expected=PARK, after_resolve=try_resolved_hook)
    results = await asyncio.wait_for(asyncio.gather(replay, try_again), TIMEOUT)
    assert results[0] == "refused"
    assert results[1] == "created"  # re-resolved under the D0 lock: none left, a fresh delivery
    states = await rows(factory, once.STATE_PREFIX)
    assert [r.scope_key for r in states] == [state_scope(S1)]  # exactly one D0
    assert rig.printed == [f"{S1}/park"]  # the unit ran once


@pytest.mark.parametrize("locked", [True, False])
async def test_a_try_again_and_an_original_bytes_replay_with_disjoint_locks_serialise_on_d0(
    factory: Factory, locked: bool
) -> None:
    """Copy 3 of the original delivery is printed exactly once, by whoever runs it second.

    The Try again (A, S1) and the replay (B, S0) hold disjoint id and digest locks yet resolve
    the same D0. The try claims copy 3 and fails before the accept, holding the reservation until
    the replay has run. With the D0 lock the replay waits, the try releases the unit, and the
    replay prints it. Without it the replay skips copy 3 as reserved, the failed try releases it
    and copy 3 is never printed.
    """
    async with factory() as s:
        d0 = await make(s, "A", S0, expected=THREE)
        await run_unit(s, d0, "print:0:0")
        await run_unit(s, d0, "print:0:1")  # the original delivered copies 1 and 2 only
    rig = rig_for(factory, DeliveryLocks() if locked else NoLocks())
    replay_finished = asyncio.Event()
    try_claimed = asyncio.Event()
    resolved = {"try": asyncio.Event(), "replay": asyncio.Event()}

    async def fail_copy_three(_d0: str, _unit: str) -> None:
        try_claimed.set()
        await gate(replay_finished)  # a held D0 lock keeps the replay out: this times out
        raise Refused

    def hook(name: str, other: str) -> Callable[[str | None], Awaitable[None]]:
        async def run(found: str | None) -> None:
            assert found == d0
            resolved[name].set()
            await gate(resolved[other])
            if name == "replay":
                await gate(try_claimed)  # the try has reserved copy 3 before the replay acts

        return run

    async def go_replay() -> str:
        try:
            return await deliver(rig, "B", S0, expected=THREE, after_resolve=hook("replay", "try"))
        finally:
            replay_finished.set()

    results = await asyncio.wait_for(
        asyncio.gather(
            deliver(
                rig,
                "A",
                S1,
                expected=THREE,
                after_resolve=hook("try", "replay"),
                effect=fail_copy_three,
            ),
            go_replay(),
        ),
        TIMEOUT,
    )
    assert results[0] == "refused"
    [state] = await rows(factory, state_scope(d0))
    if locked:
        assert rig.printed == [f"{d0}/print:0:2"]  # copy 3 printed exactly once
        assert results[1] == "resumed"
        assert state.job_ids is not None  # and the delivery is final
    else:
        assert rig.printed == []  # the counter-test: copy 3 is never printed
        assert results[1] == "incomplete"
        assert state.job_ids is None


async def test_release_failed_after_finalisation_raises_and_keeps_the_result(
    factory: Factory, session: AsyncSession
) -> None:
    # (That an exception after finalize_delivery is logged and swallowed is a property of the
    # route, tested with the real publish in Task 8.)
    d0 = await make(session)
    items, jobs = await run_unit(session, d0, "park")
    assert await finalize_delivery(session, d0=d0, outcome="parked")
    with pytest.raises(ReleaseAfterFinalError):
        await release_failed(session, d0=d0, delivery_id="A", digest=S0)
    assert await duplicate_of(session, d0) == Duplicate(items, jobs)
    assert await count_state(factory) == 1


async def test_an_id_with_another_target_is_not_a_repeat(factory: Factory) -> None:
    """A captured fresh message of print C sent under the id of print A must not drop C."""
    rig = rig_for(factory)
    assert await deliver(rig, "A", S0, binding=BIND) == "created"
    # (A, S2) of another target: matches nothing, creates its own delivery, prints once.
    assert await deliver(rig, "A", S2, binding=OTHER) == "created"
    # Kept's genuine (C, S2) for that target: the signed message is a known alias, a duplicate.
    assert await deliver(rig, "C", S2, binding=OTHER) == "duplicate"
    assert rig.printed == [f"{S0}/park", f"{S2}/park"]
    assert await count_state(factory) == 2


async def test_the_id_alias_of_an_unbound_key_would_drop_the_other_print(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Counter-run: with the old id-only key, C is never printed (answered as a duplicate of A).
    monkeypatch.setattr(
        once,
        "delivery_scope",
        lambda delivery_id, _binding: once.DELIVERY_PREFIX + once.delivery_hash(delivery_id),
    )
    rig = rig_for(factory)
    assert await deliver(rig, "A", S0, binding=BIND) == "created"
    assert await deliver(rig, "A", S2, binding=OTHER) == "duplicate"
    assert await deliver(rig, "C", S2, binding=OTHER) == "duplicate"
    assert rig.printed == [f"{S0}/park"]  # C never printed


async def test_a_genuine_repeat_after_a_rename_still_resolves_by_id(
    session: AsyncSession,
) -> None:
    d0 = await make(session)
    # Same location, kind and target id; the name, path and sent_at changed: another signed body.
    same = delivery_binding("loc-1", "thing", "thing-1")
    assert same == BIND
    assert await resolve(session, delivery_id="A", binding=same, digest=S1) == d0
    assert await resolved_by_delivery_id(session, delivery_id="A", binding=same, digest=S1)
    other = delivery_binding("loc-1", "place", "thing-1")
    assert await resolve(session, delivery_id="A", binding=other, digest=S1) is None


async def backdate(factory: Factory, days: float) -> None:
    async with factory() as s:
        for row in (await s.execute(select(InboxIdempotency))).scalars():
            row.settled_at = datetime.now(UTC) - timedelta(days=days)
            s.add(row)
        await s.commit()


async def test_purge_never_leaves_an_alias_without_its_state_row(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    await run_unit(session, d0, "park")  # a final unit row
    await backdate(factory, 6)  # the delivery was created six days ago
    await attach_digest(session, d0=d0, digest=S1, delivery_id="A", binding=BIND)  # on "day 6"
    await idem.purge(session, now=datetime.now(UTC) + timedelta(days=2), days=7)
    await session.commit()
    assert len(await rows(factory, once.STATE_PREFIX)) == 1
    assert len(await rows(factory, once.SIGNATURE_PREFIX)) == 2
    assert len(await rows(factory, once.UNIT_PREFIX)) == 1  # state, aliases and units together


async def test_purge_during_an_open_run_does_not_remove_its_state_row(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session, expected=THREE)
    await backdate(factory, 6)
    assert isinstance(await claim_unit(session, d0=d0, unit="print:0:0"), Claimed)
    await idem.purge(session, now=datetime.now(UTC) + timedelta(days=2), days=7)
    await session.commit()
    await finalize_unit(session, d0=d0, unit="print:0:0", item_ids=[], job_ids=[uuid4()])
    for copy in (1, 2):
        await run_unit(session, d0, f"print:0:{copy}")
    assert await finalize_delivery(session, d0=d0, outcome="printed")  # no DeliveryStateError


async def test_a_later_run_finalising_an_all_merged_park_stores_merged(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    assert isinstance(await claim_unit(session, d0=d0, unit="park"), Claimed)
    await finalize_unit(
        session, d0=d0, unit="park", item_ids=[uuid4()], job_ids=[], all_merged=True
    )  # the run crashed before finalize_delivery
    answer = await settle_open(session, d0=d0, rules_version="r1", fingerprint=FP, expected=PARK)
    assert isinstance(answer, Duplicate)
    [state] = await rows(factory, state_scope(d0))
    assert state.outcome == "merged"


async def test_a_replay_arriving_while_the_original_is_held_before_reserve_commits_waits_and_makes_exactly_one_state_row(  # noqa: E501
    factory: Factory,
) -> None:
    rig = rig_for(factory)
    inside = asyncio.Event()

    async def slow_prepare() -> None:
        inside.set()
        await asyncio.sleep(0.2)  # the original has not reserved yet

    async def replay() -> str:
        await inside.wait()
        return await deliver(rig, "B", S0, expected=PARK)

    results = await asyncio.wait_for(
        asyncio.gather(deliver(rig, "A", S0, expected=PARK, before_reserve=slow_prepare), replay()),
        TIMEOUT,
    )
    assert sorted(results) == ["created", "duplicate"]
    assert await count_state(factory) == 1
    assert rig.printed == [f"{S0}/park"]


# --- transactions ---


async def test_every_write_call_runs_inside_write_transaction(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered: list[str] = []
    real = write_transaction

    def spy(target: AsyncSession):
        entered.append("x")
        return real(target)

    monkeypatch.setattr(once, "write_transaction", spy)
    d0 = S0

    async def step(name: str, call: Callable[[], Awaitable[object]]) -> None:
        before = len(entered)
        await call()
        assert len(entered) > before, name

    await step(
        "reserve",
        lambda: reserve(
            session, delivery_id="A", binding=BIND, digest=S0, rules_version="r1", expected=THREE
        ),
    )
    await step(
        "attach_digest",
        lambda: attach_digest(session, d0=d0, digest=S1, delivery_id="A", binding=BIND),
    )
    await step(
        "settle_open",
        lambda: settle_open(session, d0=d0, rules_version="r1", fingerprint=FP, expected=THREE),
    )
    await step("claim_unit", lambda: claim_unit(session, d0=d0, unit="print:0:0"))
    await step(
        "finalize_unit",
        lambda: finalize_unit(session, d0=d0, unit="print:0:0", item_ids=[], job_ids=[uuid4()]),
    )
    await step("release_unit", lambda: release_unit(session, d0=d0, unit="print:0:1"))
    await step("finalize_delivery", lambda: finalize_delivery(session, d0=d0, outcome="printed"))
    await step("release_failed", lambda: release_failed(session, d0=d0, delivery_id="A", digest=S0))
    await step("record_test", lambda: record_test(session, digest=S2))


async def test_a_burst_of_reserves_does_not_hit_database_is_locked_with_a_read_transaction_open(
    factory: Factory,
) -> None:
    async def one(n: int) -> object:
        async with factory() as s:
            await s.execute(select(func.count()).select_from(InboxIdempotency))  # left open
            assert s.in_transaction()
            return await reserve(
                s,
                delivery_id=f"id-{n}",
                binding=BIND,
                digest=signed(100 + n),
                rules_version="r1",
                expected=PARK,
            )

    results = await asyncio.wait_for(asyncio.gather(*(one(n) for n in range(12))), TIMEOUT)
    assert all(isinstance(r, Created) for r in results)
    assert await count_state(factory) == 12


async def test_encode_ids_is_what_the_state_row_holds(
    factory: Factory, session: AsyncSession
) -> None:
    d0 = await make(session)
    items, jobs = await run_unit(session, d0, "park")
    await finalize_delivery(session, d0=d0, outcome="parked")
    [state] = await rows(factory, state_scope(d0))
    assert state.job_ids == encode_ids(items, jobs)
