# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A signed Kept delivery is accepted once (1.9.0 P5a, #489, ADR 0086, spec 6.3).

The records live in ``inbox_idempotency`` and need no migration. One delivery has one canonical
digest ``d0``: the signed-message digest of the request that created it. Everything hangs off it:

* the **state row** ``kept-webhook-state:<d0>`` (the expected unit set, the rule-set version and
  the decision fingerprint in ``request_hash``; the delivery's ids once final),
* two **aliases** that both carry ``d0`` in ``request_hash``: the signed message
  (``kept-webhook-sig:<digest>``) and Kept's delivery id (``kept-webhook:<sha256 of the id>``),
* one **unit row** per effect (``kept-webhook-unit:<d0>:<unit>``), scoped to ``d0`` and never to
  the delivery id, because the id is unsigned and a replay can carry any id.

A row is *reserved* while ``job_ids`` is ``None`` and *final* once it holds a list (possibly
empty). That is decided from the Python value, never in SQL: a JSON column stores an explicit
``None`` as the JSON value ``null``. A reserved row carries the placeholder outcome ``parked``,
which the check constraint allows; finalising replaces it.

Every function that writes, or reads in order to decide, runs inside ``write_transaction`` and
commits its own work, so a burst of deliveries never meets ``database is locked``. The unique keys
protect single inserts only; a delivery is built over several statements, so ``DeliveryLocks`` is
load-bearing and one worker process is assumed (ADR 0047, ADR 0086). Error texts carry no id,
digest or delivery id.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.inbox import idempotency as idem
from app.inbox.rules import ResolvedDecision
from app.models.inbox import InboxIdempotency
from app.repositories.write_lock import write_transaction

PLACEHOLDER = "parked"
STATE_PREFIX = "kept-webhook-state:"
SIGNATURE_PREFIX = "kept-webhook-sig:"
DELIVERY_PREFIX = "kept-webhook:"
UNIT_PREFIX = "kept-webhook-unit:"

AnswerOutcome = Literal["printed", "parked", "mixed", "skipped", "test"]
StoredOutcome = Literal["parked", "merged", "printed"]

_UNIT = re.compile(r"park|print:[0-9]+:[0-9]+")
_VERSION = re.compile(r"[A-Za-z0-9._-]+")
_FINGERPRINT = re.compile(r"[0-9a-f]{16}")
_DIGEST = re.compile(r"[0-9a-f]{64}")


class ReleaseAfterFinalError(Exception):
    """A release was asked for after the delivery was finalised; nothing was deleted."""

    def __init__(self) -> None:
        super().__init__("a final delivery is never released")


class DeliveryStateError(Exception):
    """A record the caller relies on is missing or in the wrong state (no value in the text)."""


# --- scopes, ids, outcomes ---------------------------------------------------------------------


def state_scope(d0: str) -> str:
    return f"{STATE_PREFIX}{d0}"


def signature_scope(digest: str) -> str:
    return f"{SIGNATURE_PREFIX}{digest}"


def delivery_hash(delivery_id: str) -> str:
    return hashlib.sha256(delivery_id.encode("utf-8")).hexdigest()


def delivery_binding(location_id: str, kind: str, target_id: str) -> str:
    """What a delivery id is bound to: the location and the target Kept derives the id from.

    The id is unsigned. Bound to the target, an id seen on the network cannot make a captured
    signed message of another print look like a repeat. Copies are not part of it (Kept's default
    can change between two sends), nor is any field that changes with a rename or a move.
    """
    return hashlib.sha256(f"{location_id}|{kind}|{target_id}".encode()).hexdigest()


def delivery_scope(delivery_id: str, binding: str) -> str:
    key = hashlib.sha256(f"{delivery_id}\n{binding}".encode()).hexdigest()
    return f"{DELIVERY_PREFIX}{key}"


def unit_scope(d0: str, unit: str) -> str:
    if not _UNIT.fullmatch(unit):
        raise ValueError("not a unit name")
    return f"{UNIT_PREFIX}{d0}:{unit}"


def delivery_id_valid(value: object) -> bool:
    """1 to 128 printable ASCII characters (space to tilde)."""
    return (
        isinstance(value, str)
        and 1 <= len(value) <= 128
        and all(0x20 <= ord(char) <= 0x7E for char in value)
    )


def stored_outcome(outcome: AnswerOutcome, *, all_merged: bool = False) -> StoredOutcome:
    """The value the check constraint allows for the answer's outcome.

    A delivery that only parked stores ``parked`` (``merged`` when every line merged into an
    existing one); anything else, ``skipped`` and test deliveries included, stores ``printed``.
    The answer's own outcome is not stored: a repeat always answers ``duplicate``.
    """
    if outcome == "parked":
        return "merged" if all_merged else "parked"
    return "printed"


def encode_ids(item_ids: Sequence[UUID], job_ids: Sequence[UUID]) -> list[str]:
    return [f"i:{item}" for item in item_ids] + [f"j:{job}" for job in job_ids]


def decode_ids(job_ids: Sequence[str] | None) -> tuple[list[UUID], list[UUID]]:
    items: list[UUID] = []
    jobs: list[UUID] = []
    for tagged in job_ids or ():
        tag, sep, value = tagged.partition(":")
        if not sep or tag not in ("i", "j"):
            raise ValueError("not a tagged id")
        (items if tag == "i" else jobs).append(UUID(value))
    return items, jobs


@dataclass(frozen=True)
class Duplicate:
    item_ids: list[UUID]
    job_ids: list[UUID]


@dataclass(frozen=True)
class Created:
    d0: str


@dataclass(frozen=True)
class Existing:
    d0: str


@dataclass(frozen=True)
class RulesChanged:
    pass


@dataclass(frozen=True)
class Resume:
    pass


@dataclass(frozen=True)
class Claimed:
    pass


@dataclass(frozen=True)
class AlreadyFinal:
    item_ids: list[UUID]
    job_ids: list[UUID]


@dataclass(frozen=True)
class Reserved:
    pass


# --- the expected unit set ---------------------------------------------------------------------


@dataclass(frozen=True)
class ExpectedUnits:
    """The effects a delivery consists of, computed once by the run that created it."""

    park: bool
    print_copies: tuple[int, ...]
    fingerprint: str

    def units(self) -> list[str]:
        names = ["park"] if self.park else []
        for decision, copies in enumerate(self.print_copies):
            names.extend(f"print:{decision}:{copy}" for copy in range(copies))
        return names

    def encode(self, rules_version: str) -> str:
        if not _VERSION.fullmatch(rules_version) or not _FINGERPRINT.fullmatch(self.fingerprint):
            raise ValueError("version or fingerprint has a form the stored plan cannot carry")
        copies = ",".join(str(count) for count in self.print_copies)
        return f"v={rules_version};d={self.fingerprint};p={int(self.park)};c={copies}"

    @staticmethod
    def decode(stored: str) -> tuple[str, ExpectedUnits]:
        """``(rules_version, expected)`` of a stored plan; ``ValueError`` when it is not one."""
        fields = dict(part.partition("=")[::2] for part in stored.split(";"))
        if set(fields) != {"v", "d", "p", "c"} or fields["p"] not in ("0", "1"):
            raise ValueError("not a stored plan")
        copies = tuple(int(part) for part in fields["c"].split(",")) if fields["c"] else ()
        return fields["v"], ExpectedUnits(fields["p"] == "1", copies, fields["d"])


def fingerprint_of(decisions: Sequence[ResolvedDecision], default_printer_id: str) -> str:
    """First 16 hex characters of the SHA-256 of the canonical JSON of the decisions in order.

    A decision without a printer is resolved to the default printer first, so a change of the
    default printer between two tries counts as a difference.
    """
    canonical = [
        [
            decision.target,
            decision.printer if decision.printer is not None else default_printer_id,
            decision.sheet_type,
            decision.layout,
            decision.copies,
        ]
        for decision in decisions
    ]
    text = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# --- reading -----------------------------------------------------------------------------------


def _reserved(row: InboxIdempotency) -> bool:
    return row.job_ids is None


def _duplicate_of(row: InboxIdempotency) -> Duplicate:
    items, jobs = decode_ids(row.job_ids)
    return Duplicate(items, jobs)


async def _unit_rows(session: AsyncSession, d0: str) -> list[InboxIdempotency]:
    rows = (
        await session.execute(
            select(InboxIdempotency)
            .where(
                col(InboxIdempotency.scope_key).startswith(f"{UNIT_PREFIX}{d0}:", autoescape=True)
            )
            .order_by(col(InboxIdempotency.scope_key))
            .execution_options(populate_existing=True)
        )
    ).scalars()
    return list(rows)


async def _alias_rows(session: AsyncSession, d0: str) -> list[InboxIdempotency]:
    """Every alias (signed message or delivery id) that points at ``d0``."""
    rows = (
        await session.execute(
            select(InboxIdempotency)
            .where(
                InboxIdempotency.request_hash == d0,  # type: ignore[arg-type]
                or_(
                    col(InboxIdempotency.scope_key).startswith(SIGNATURE_PREFIX, autoescape=True),
                    col(InboxIdempotency.scope_key).startswith(DELIVERY_PREFIX, autoescape=True),
                ),
            )
            .execution_options(populate_existing=True)
        )
    ).scalars()
    return list(rows)


async def _resolve(
    session: AsyncSession, delivery_id: str, binding: str, digest: str
) -> tuple[str, str] | None:
    """``(d0, "sig" | "id")``: the signed-message alias first, because it is authenticated."""
    row = await idem.fetch(session, signature_scope(digest))
    if row is not None:
        return row.request_hash, "sig"
    row = await idem.fetch(session, delivery_scope(delivery_id, binding))
    if row is not None:
        return row.request_hash, "id"
    return None


async def resolve(
    session: AsyncSession, *, delivery_id: str, binding: str, digest: str
) -> str | None:
    """``d0`` of the delivery this request belongs to, or ``None``. Read-only.

    An alias whose state row is gone still resolves; the caller treats it as none after it holds
    the ``d0`` lock.
    """
    found = await _resolve(session, delivery_id, binding, digest)
    return None if found is None else found[0]


async def resolved_by_delivery_id(
    session: AsyncSession, *, delivery_id: str, binding: str, digest: str
) -> bool:
    """True when the request found its delivery through the unsigned id alone (no signed alias).

    Only then may ``attach_digest`` record the delivery-id alias.
    """
    found = await _resolve(session, delivery_id, binding, digest)
    return found is not None and found[1] == "id"


async def peek_duplicate(
    session: AsyncSession, *, delivery_id: str, digest: str
) -> Duplicate | None:
    """Read-only fast path: the digest is an alias of a delivery whose state row is final.

    The delivery id is irrelevant (a signed message is the authenticated identity). An unknown
    digest and an open delivery give ``None``, so the locked path runs.
    """
    del delivery_id
    alias = await idem.fetch(session, signature_scope(digest))
    if alias is None:
        return None
    state = await idem.fetch(session, state_scope(alias.request_hash))
    if state is None or _reserved(state):
        return None
    return _duplicate_of(state)


async def duplicate_of(session: AsyncSession, d0: str) -> Duplicate:
    """What a duplicate answers: the delivery's ids, or none while it is still open."""
    state = await idem.fetch(session, state_scope(d0))
    if state is None:
        raise DeliveryStateError("the delivery has no state row")
    return _duplicate_of(state) if not _reserved(state) else Duplicate([], [])


async def expected_of(session: AsyncSession, d0: str) -> ExpectedUnits:
    """The expected unit set stored in the delivery's state row (what a resumed run executes)."""
    state = await idem.fetch(session, state_scope(d0))
    if state is None:
        raise DeliveryStateError("the delivery has no state row")
    return ExpectedUnits.decode(state.request_hash)[1]


async def has_state(session: AsyncSession, d0: str) -> bool:
    """Whether the delivery ``d0`` has a state row (an alias without one counts as none)."""
    return await idem.fetch(session, state_scope(d0)) is not None


async def park_merged(session: AsyncSession, d0: str) -> bool:
    """Whether the delivery's park unit merged every line into an existing one."""
    row = await idem.fetch(session, unit_scope(d0, "park"))
    return row is not None and row.outcome == "merged"


async def is_complete(session: AsyncSession, d0: str) -> bool:
    """Every expected unit has a final row and no unit row is reserved-but-not-final.

    The one place that decides it. A released or never-claimed unit leaves no row, so
    completeness is never inferred from the rows that happen to exist.
    """
    state = await idem.fetch(session, state_scope(d0))
    if state is None:
        raise DeliveryStateError("the delivery has no state row")
    _, expected = ExpectedUnits.decode(state.request_hash)
    rows = {row.scope_key: row for row in await _unit_rows(session, d0)}
    if any(_reserved(row) for row in rows.values()):
        return False
    return all(unit_scope(d0, unit) in rows for unit in expected.units())


# --- writing -----------------------------------------------------------------------------------


async def _insert(
    session: AsyncSession,
    scope: str,
    request_hash: str,
    *,
    item_id: UUID | None = None,
    outcome: str = PLACEHOLDER,
    job_ids: Sequence[str] | None = None,
) -> bool:
    """Insert a settled row; ``False`` when the unique key was taken first."""
    try:
        hit = await idem.remember(
            session,
            scope,
            request_hash,
            item_id=item_id,
            outcome=outcome,
            job_ids=job_ids,
            settled=True,
        )
    except idem.IdempotencyConflictError:
        return False
    return not hit.replayed


class _Lost(Exception):  # noqa: N818 - internal control flow
    pass


async def _delete_rows(session: AsyncSession, rows: Sequence[InboxIdempotency]) -> None:
    await idem.release(session, [row.scope_key for row in rows])


async def reserve(
    session: AsyncSession,
    *,
    delivery_id: str,
    binding: str,
    digest: str,
    rules_version: str,
    expected: ExpectedUnits,
) -> Created | Existing:
    """Create a delivery: state row, signed-message alias and delivery-id alias, one transaction.

    Creation only. When an alias already resolves to a delivery with a state row the answer is
    ``Existing(d0)`` and nothing is written; the precedence belongs to ``settle_open``. The loser
    of a creation race returns ``Existing`` and leaves no row.
    """
    plan = expected.encode(rules_version)
    async with write_transaction(session):
        found = await _resolve(session, delivery_id, binding, digest)
        if found is not None:
            if await idem.fetch(session, state_scope(found[0])) is not None:
                await session.commit()
                return Existing(found[0])
            # An alias without a state row is none: remove it so the delivery can be created.
            await _delete_rows(session, await _alias_rows(session, found[0]))
        try:
            async with session.begin_nested():
                created = (
                    await _insert(session, state_scope(digest), plan),
                    await _insert(session, signature_scope(digest), digest),
                    await _insert(session, delivery_scope(delivery_id, binding), digest),
                )
                if not all(created):
                    raise _Lost
        except _Lost:
            lost = await _resolve(session, delivery_id, binding, digest)
            await session.commit()
            return Existing(lost[0] if lost is not None else digest)
        await session.commit()
        return Created(digest)


async def _touch(session: AsyncSession, d0: str) -> None:
    """Age the whole delivery from its last write: state row, aliases and unit rows, now.

    Each row is purged from its own ``settled_at``. Without this the state row (the oldest)
    could be purged while an alias or unit row written later still lives, or in the middle of a
    run that spans the retention boundary.
    """
    now = datetime.now(UTC)
    await session.execute(
        update(InboxIdempotency)
        .where(
            or_(
                col(InboxIdempotency.scope_key) == state_scope(d0),
                col(InboxIdempotency.scope_key).startswith(f"{UNIT_PREFIX}{d0}:", autoescape=True),
                (col(InboxIdempotency.request_hash) == d0)
                & or_(
                    col(InboxIdempotency.scope_key).startswith(SIGNATURE_PREFIX, autoescape=True),
                    col(InboxIdempotency.scope_key).startswith(DELIVERY_PREFIX, autoescape=True),
                ),
            )
        )
        .values(settled_at=now)
        .execution_options(synchronize_session=False)
    )


async def attach_digest(
    session: AsyncSession,
    *,
    d0: str,
    digest: str,
    delivery_id: str | None = None,
    binding: str | None = None,
) -> None:
    """Record the request's signed-message alias against ``d0`` when it is not yet an alias.

    Runs on every path that meets an existing delivery, the duplicate answer included. The
    delivery-id alias is recorded only when ``delivery_id`` is given, and the caller gives it only
    when the request resolved by that id (``resolved_by_delivery_id``): an id that arrives with
    already-known signed bytes is attacker-chosen and unsigned. ``binding`` (the target the id is
    bound to) is required with ``delivery_id``. Nothing is written when the delivery has no state
    row; every write touches ``settled_at`` of the whole delivery so it ages together.
    """
    async with write_transaction(session):
        state = await idem.fetch(session, state_scope(d0))
        if state is not None:
            fields = (
                {"item_id": state.item_id, "outcome": state.outcome, "job_ids": state.job_ids}
                if not _reserved(state)
                else {}
            )
            if await idem.fetch(session, signature_scope(digest)) is None:
                await _insert(session, signature_scope(digest), d0, **fields)  # type: ignore[arg-type]
            if (
                delivery_id is not None
                and binding is not None
                and await idem.fetch(session, delivery_scope(delivery_id, binding)) is None
            ):
                await _insert(session, delivery_scope(delivery_id, binding), d0, **fields)  # type: ignore[arg-type]
            await _touch(session, d0)
        await session.commit()


async def settle_open(
    session: AsyncSession,
    *,
    d0: str,
    rules_version: str,
    fingerprint: str,
    expected: ExpectedUnits,
) -> Duplicate | RulesChanged | Resume:
    """Decide what a request that meets an open delivery does. First match wins.

    1. Complete: finalise and answer a duplicate, whatever differs.
    2. No unit row: nothing was done; rewrite the expected set, version and fingerprint, resume.
    3. The version or the fingerprint differs: rules changed.
    4. Otherwise resume.
    """
    new_plan = ExpectedUnits(expected.park, expected.print_copies, fingerprint).encode(
        rules_version
    )
    async with write_transaction(session):
        state = await idem.fetch(session, state_scope(d0))
        if state is None:
            raise DeliveryStateError("the delivery has no state row")
        if not _reserved(state):
            await session.commit()
            return _duplicate_of(state)
        await _touch(session, d0)
        stored_version, stored = ExpectedUnits.decode(state.request_hash)
        if await is_complete(session, d0):
            park = await idem.fetch(session, unit_scope(d0, "park"))
            merged = park is not None and park.outcome == "merged"
            await _finalize(session, d0, _derived_outcome(stored), merged)
            await session.commit()
            return await _duplicate_after_finalize(session, d0)
        if not await _unit_rows(session, d0):
            state.request_hash = new_plan
            session.add(state)
            await session.flush()
            await session.commit()
            return Resume()
        await session.commit()
        if stored_version != rules_version or stored.fingerprint != fingerprint:
            return RulesChanged()
        return Resume()


def _derived_outcome(expected: ExpectedUnits) -> AnswerOutcome:
    """The answer outcome of a delivery a later run finalises (it only picks the stored value)."""
    if expected.print_copies:
        return "printed" if not expected.park else "mixed"
    return "parked" if expected.park else "skipped"


async def _duplicate_after_finalize(session: AsyncSession, d0: str) -> Duplicate:
    state = await idem.fetch(session, state_scope(d0))
    if state is None:
        raise DeliveryStateError("the delivery has no state row")
    return _duplicate_of(state)


async def claim_unit(
    session: AsyncSession, *, d0: str, unit: str
) -> Claimed | AlreadyFinal | Reserved:
    """Insert the unit row under its unique key before the effect runs.

    ``Reserved`` means another run, or a crash, holds the unit: the caller skips it.
    """
    scope = unit_scope(d0, unit)
    async with write_transaction(session):
        if await _insert(session, scope, d0):
            await _touch(session, d0)
            await session.commit()
            return Claimed()
        row = await idem.fetch(session, scope)
        await session.commit()
        if row is None or _reserved(row):
            return Reserved()
        items, jobs = decode_ids(row.job_ids)
        return AlreadyFinal(items, jobs)


async def finalize_unit_locked(
    session: AsyncSession,
    *,
    d0: str,
    unit: str,
    item_ids: Sequence[UUID],
    job_ids: Sequence[UUID],
    all_merged: bool = False,
) -> None:
    """:func:`finalize_unit` without its own transaction: the caller holds ``write_transaction``.

    The park unit writes its lines and finalises its row in one transaction, so they commit (or
    roll back) together; this neither locks nor commits.
    """
    done = await idem.finalize(
        session,
        unit_scope(d0, unit),
        item_id=item_ids[0] if item_ids else None,
        outcome=("merged" if all_merged else "parked") if unit == "park" else "printed",
        job_ids=encode_ids(item_ids, job_ids),
    )
    if not done:
        raise DeliveryStateError("the unit is not reserved")
    await _touch(session, d0)


async def finalize_unit(
    session: AsyncSession,
    *,
    d0: str,
    unit: str,
    item_ids: Sequence[UUID],
    job_ids: Sequence[UUID],
    all_merged: bool = False,
) -> None:
    """Replace a reserved unit row's placeholder with the ids the effect produced.

    ``all_merged`` marks a park unit whose every line merged into an existing one; a later run
    that finalises the delivery reads it back (``settle_open``).
    """
    async with write_transaction(session):
        await finalize_unit_locked(
            session,
            d0=d0,
            unit=unit,
            item_ids=item_ids,
            job_ids=job_ids,
            all_merged=all_merged,
        )
        await session.commit()


async def _state_final(session: AsyncSession, d0: str) -> bool:
    state = await idem.fetch(session, state_scope(d0))
    return state is not None and not _reserved(state)


async def release_unit(session: AsyncSession, *, d0: str, unit: str) -> bool:
    """Delete a unit row that is still reserved (a failure before the effect was accepted).

    Raises ``ReleaseAfterFinalError`` once the delivery is final. A final unit row is never
    deleted (``False``).
    """
    scope = unit_scope(d0, unit)
    async with write_transaction(session):
        if await _state_final(session, d0):
            raise ReleaseAfterFinalError
        row = await idem.fetch(session, scope)
        released = row is not None and _reserved(row)
        if released:
            await idem.release(session, [scope])
        await session.commit()
        return released


async def _finalize(
    session: AsyncSession, d0: str, outcome: AnswerOutcome, all_merged: bool
) -> bool:
    state = await idem.fetch(session, state_scope(d0))
    if state is None:
        raise DeliveryStateError("the delivery has no state row")
    if not _reserved(state):
        return True
    if not await is_complete(session, d0):
        return False
    items: list[UUID] = []
    jobs: list[UUID] = []
    for row in await _unit_rows(session, d0):
        unit_items, unit_jobs = decode_ids(row.job_ids)
        items.extend(item for item in unit_items if item not in items)
        jobs.extend(job for job in unit_jobs if job not in jobs)
    stored = stored_outcome(outcome, all_merged=all_merged)
    tagged = encode_ids(items, jobs)
    first = items[0] if items else None
    for row in [state, *await _alias_rows(session, d0)]:
        row.item_id = first
        row.outcome = stored
        row.job_ids = list(tagged)
        session.add(row)
    await session.flush()
    await _touch(session, d0)
    return True


async def finalize_delivery(
    session: AsyncSession, *, d0: str, outcome: AnswerOutcome, all_merged: bool = False
) -> bool:
    """Finalise the state row and copy the ids to every alias that points at ``d0``.

    Only when the delivery is complete and no unit is reserved-but-not-final; otherwise nothing
    changes and the answer is ``False`` (the delivery stays open).
    """
    async with write_transaction(session):
        done = await _finalize(session, d0, outcome, all_merged)
        await session.commit()
        return done


async def release_failed(session: AsyncSession, *, d0: str, delivery_id: str, digest: str) -> bool:
    """Remove the delivery after a failure before anything was accepted.

    Removes nothing once any unit row of ``d0`` exists, final or reserved (``False``). When none
    exists, it removes the state row and every alias that points at ``d0``, whoever created it,
    so no alias is left without a state row. Raises ``ReleaseAfterFinalError`` once final.
    """
    del (
        delivery_id,
        digest,
    )  # the aliases that point at d0 are the ones to remove, whoever made them
    async with write_transaction(session):
        if await _state_final(session, d0):
            raise ReleaseAfterFinalError
        if await _unit_rows(session, d0):
            await session.commit()
            return False
        await _delete_rows(session, await _alias_rows(session, d0))
        await idem.release(session, [state_scope(d0)])
        await session.commit()
        return True


async def record_test(session: AsyncSession, *, digest: str) -> None:
    """A final state row ``d0 = digest`` with empty ids and its signed-message alias. Idempotent."""
    async with write_transaction(session):
        state = await idem.fetch(session, state_scope(digest))
        if state is not None and not _reserved(state):
            await session.commit()
            return
        outcome = stored_outcome("test")
        if state is None:
            await _insert(session, state_scope(digest), "test", outcome=outcome, job_ids=[])
        else:
            await idem.finalize(
                session, state_scope(digest), item_id=None, outcome=outcome, job_ids=[]
            )
        if await idem.fetch(session, signature_scope(digest)) is None:
            await _insert(session, signature_scope(digest), digest, outcome=outcome, job_ids=[])
        await session.commit()


# --- locks -------------------------------------------------------------------------------------


@dataclass
class _Entry:
    lock: asyncio.Lock
    users: int = 0


class HeldLocks:
    """The locks one request holds; ``lock_d0`` adds the delivery lock, always last."""

    def __init__(self, owner: DeliveryLocks) -> None:
        self._owner = owner
        self._held: list[tuple[str, str]] = []
        self._d0: tuple[str, str] | None = None

    async def _take(self, key: tuple[str, str]) -> None:
        await self._owner._acquire(key)
        self._held.append(key)

    async def lock_d0(self, d0: str) -> None:
        """Hold the lock of delivery ``d0`` (its own namespace) for the whole execution.

        A creator holds its digest lock and this one for the same digest; the namespaces are
        separate, so it cannot deadlock on itself. A second call for another ``d0`` (a re-resolve
        under the lock) releases the first one before it takes the new one.
        """
        key = ("d0", d0)
        if self._d0 == key:
            return
        if self._d0 is not None:
            self._held.remove(self._d0)
            self._owner._release(self._d0)
            self._d0 = None
        await self._take(key)
        self._d0 = key

    async def release_all(self) -> None:
        for key in reversed(self._held):
            self._owner._release(key)
        self._held.clear()
        self._d0 = None


class DeliveryLocks:
    """In-process locks that serialise the requests of one delivery (ADR 0086).

    A request takes the delivery-id lock and the digest lock in sorted key order, resolves
    ``d0``, then takes the lock of ``d0``, always last, and holds all of them until the delivery
    ends. Every request takes the levels in the same order, so there is no cycle. Entries are
    removed when idle. Valid for one worker process only.
    """

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str], _Entry] = {}

    def __len__(self) -> int:
        return len(self._entries)

    @staticmethod
    def keys_for(delivery_id: str, digest: str) -> list[tuple[str, str]]:
        return sorted({("id", delivery_hash(delivery_id)), ("sig", digest)})

    async def _acquire(self, key: tuple[str, str]) -> None:
        entry = self._entries.setdefault(key, _Entry(asyncio.Lock()))
        entry.users += 1
        try:
            await entry.lock.acquire()
        except BaseException:
            self._drop(key, entry)
            raise

    def _release(self, key: tuple[str, str]) -> None:
        entry = self._entries[key]
        entry.lock.release()
        self._drop(key, entry)

    def _drop(self, key: tuple[str, str], entry: _Entry) -> None:
        entry.users -= 1
        if entry.users == 0:
            del self._entries[key]

    @asynccontextmanager
    async def hold(self, *, delivery_id: str, digest: str) -> AsyncIterator[HeldLocks]:
        held = HeldLocks(self)
        try:
            for key in self.keys_for(delivery_id, digest):
                await held._take(key)
            yield held
        finally:
            await held.release_all()


__all__ = [
    "AlreadyFinal",
    "Claimed",
    "Created",
    "DeliveryLocks",
    "DeliveryStateError",
    "Duplicate",
    "Existing",
    "ExpectedUnits",
    "HeldLocks",
    "ReleaseAfterFinalError",
    "Reserved",
    "Resume",
    "RulesChanged",
    "attach_digest",
    "claim_unit",
    "decode_ids",
    "delivery_binding",
    "delivery_id_valid",
    "delivery_scope",
    "duplicate_of",
    "encode_ids",
    "expected_of",
    "finalize_delivery",
    "finalize_unit",
    "finalize_unit_locked",
    "fingerprint_of",
    "has_state",
    "is_complete",
    "park_merged",
    "peek_duplicate",
    "record_test",
    "release_failed",
    "release_unit",
    "reserve",
    "resolve",
    "resolved_by_delivery_id",
    "settle_open",
    "signature_scope",
    "state_scope",
    "stored_outcome",
    "unit_scope",
]
