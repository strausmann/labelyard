# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Idempotency records and the in-memory duplicate window (P3 spec 6.5, Task 4).

A retried request with the same key and body returns the first result and adds nothing; the same
key with another body is a conflict. The error never carries the key or the body: the route
(Task 6) maps it to ``409 idempotency_conflict`` and names the item index itself.
Settling a record lives in ``app.inbox.settlements``.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.inbox.layouts import InboxApiError
from app.models.inbox import InboxIdempotency


class IdempotencyConflictError(InboxApiError):
    status = 409
    error_code = "idempotency_conflict"
    message = "The idempotency key was used with a different request."


@dataclass(frozen=True)
class IdempotencyHit:
    item_id: UUID | None
    outcome: str
    job_ids: list[str] | None
    final_state: str | None
    settled: bool
    replayed: bool = False
    """True when ``remember`` lost a race: this is the winner's record, not the caller's."""


def scope_key(caller: str, key: str) -> str:
    return f"{caller}:{key}"


def request_hash(body: object) -> str:
    """SHA-256 of the canonical JSON of ``body`` (sorted keys, no whitespace).

    Raises:
        TypeError: if ``body`` holds a value JSON cannot carry (a ``UUID``, a ``datetime``, a
            ``bytes``); the caller passes ``model_dump(mode="json")`` output, never raw objects.
    """
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _hit(row: InboxIdempotency) -> IdempotencyHit:
    return IdempotencyHit(
        item_id=row.item_id,
        outcome=row.outcome,
        job_ids=list(row.job_ids) if row.job_ids is not None else None,
        final_state=row.final_state,
        settled=row.settled_at is not None,
    )


async def _find(
    session: AsyncSession, scope: str, *, refresh: bool = False
) -> InboxIdempotency | None:
    statement = select(InboxIdempotency).where(InboxIdempotency.scope_key == scope)  # type: ignore[arg-type]
    if refresh:
        # A row this session loaded earlier is kept as it was; another session may have changed
        # it since. A decision must read the stored state, not the remembered one.
        statement = statement.execution_options(populate_existing=True)
    return (await session.execute(statement)).scalar_one_or_none()


async def fetch(session: AsyncSession, scope: str) -> InboxIdempotency | None:
    """The stored record of ``scope`` as the database holds it now (never a stale copy)."""
    return await _find(session, scope, refresh=True)


async def lookup(session: AsyncSession, scope: str, body_hash: str) -> IdempotencyHit | None:
    row = await _find(session, scope)
    if row is None:
        return None
    if row.request_hash != body_hash:
        raise IdempotencyConflictError()
    return _hit(row)


async def remember(
    session: AsyncSession,
    scope: str,
    body_hash: str,
    *,
    item_id: UUID | None,
    outcome: str,
    job_ids: Sequence[str] | None = None,
    settled: bool = False,
) -> IdempotencyHit:
    """Store the first result; on a lost race (unique violation) return the winner's record.

    ``settled`` writes the row with ``settled_at`` set, for records nothing settles later (the
    Kept webhook rows): the purge then removes them after the retention.

    A lost race rolls back only the savepoint of this record. Whatever the caller flushed before
    (for example its new inbox line) stays in the session, so when the returned hit has
    ``replayed`` set the caller must roll back its own transaction to drop that line.
    """
    row = InboxIdempotency(
        scope_key=scope,
        request_hash=body_hash,
        item_id=item_id,
        outcome=outcome,
        job_ids=list(job_ids) if job_ids is not None else None,
        settled_at=datetime.now(UTC) if settled else None,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        existing = await _find(session, scope)
        if existing is None:  # a different constraint failed; do not hide it
            raise
        if existing.request_hash != body_hash:
            raise IdempotencyConflictError() from None
        return replace(_hit(existing), replayed=True)
    return _hit(row)


async def finalize(
    session: AsyncSession,
    scope: str,
    *,
    item_id: UUID | None,
    outcome: str,
    job_ids: Sequence[str],
) -> bool:
    """Turn a reserved record (``job_ids`` still ``None``) into a final one.

    Returns ``False`` and changes nothing when the record is missing or already final. The
    caller owns the transaction.
    """
    row = await _find(session, scope, refresh=True)
    if row is None or row.job_ids is not None:
        return False
    row.item_id = item_id
    row.outcome = outcome
    row.job_ids = list(job_ids)
    session.add(row)
    await session.flush()
    return True


async def release(session: AsyncSession, scopes: Sequence[str]) -> None:
    """Delete the records of ``scopes``; the caller owns the transaction."""
    if not scopes:
        return
    await session.execute(
        delete(InboxIdempotency).where(InboxIdempotency.scope_key.in_(list(scopes)))  # type: ignore[attr-defined]
    )


async def purge(session: AsyncSession, *, now: datetime, days: int) -> int:
    """Delete records settled more than ``days`` ago; unsettled records stay."""
    result = await session.execute(
        delete(InboxIdempotency).where(
            InboxIdempotency.settled_at.is_not(None),  # type: ignore[union-attr]
            InboxIdempotency.settled_at < now - timedelta(days=days),  # type: ignore[arg-type,operator]
        )
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


class DuplicateWindow:
    """In-memory duplicate window for keyless adds; one per process, bounded."""

    def __init__(
        self,
        window_s: float,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = 10_000,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self._window = window_s
        self._clock = clock
        self._max = max_entries
        # Insertion order is time order (entries are only appended, with a monotonic clock), so
        # the expired ones are always at the front.
        self._entries: dict[tuple[str, str], tuple[float, Any]] = {}

    def __len__(self) -> int:
        return len(self._entries)

    def _prune(self) -> None:
        cutoff = self._clock() - self._window
        while self._entries:
            oldest = next(iter(self._entries))
            if self._entries[oldest][0] > cutoff:
                break
            del self._entries[oldest]

    def recall(self, caller: str, body_hash: str) -> object | None:
        self._prune()
        entry = self._entries.get((caller, body_hash))
        return entry[1] if entry is not None else None

    def forget(self, caller: str, body_hash: str) -> None:
        """Drop an entry reserved for a request that then failed, so a retry is not a duplicate."""
        self._entries.pop((caller, body_hash), None)

    def remember(self, caller: str, body_hash: str, result: object) -> None:
        self._prune()
        key = (caller, body_hash)
        if key in self._entries:
            return  # the first result stays
        while len(self._entries) >= self._max:
            del self._entries[next(iter(self._entries))]  # oldest first (insertion order)
        self._entries[key] = (self._clock(), result)
