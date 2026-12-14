# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one settlement function (P3 Task 4, ruling F6b).

Every path that deletes a line for good (print finish, remove, clear, expiry) calls ``settle``,
so the idempotency retention clock and the call-log settlement note (Task 16b, B47) live in one
place. Unparking a line does not: it returns the line to the inbox, so nothing is settled.
This module must not import from ``app.api``.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import bindparam, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inbox import InboxIdempotency
from app.models.webhook_call import WebhookCall

_log = logging.getLogger(__name__)

FinalState = Literal["printed", "removed", "expired"]


async def settle(
    session: AsyncSession,
    item_ids: Sequence[UUID],
    final_state: FinalState,
    job_ids: Sequence[str] | None = None,
    *,
    now: datetime | None = None,
) -> int:
    """Mark the idempotency records of ``item_ids`` settled; return how many were updated.

    The record is kept (not deleted) so a retried request still finds it and adds nothing; it is
    purged ``idempotency_days`` after ``settled_at``. A record settles once: later calls leave
    the first ``final_state`` and ``settled_at`` alone. The caller commits.
    """
    if not item_ids:
        return 0
    at = now if now is not None else datetime.now(UTC)
    await note_settled(session, item_ids, final_state, job_ids, at=at)
    rows = (
        (
            await session.execute(
                select(InboxIdempotency).where(
                    InboxIdempotency.item_id.in_(list(item_ids)),  # type: ignore[union-attr]
                    InboxIdempotency.settled_at.is_(None),  # type: ignore[union-attr]
                )
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.settled_at = at
        row.final_state = final_state
        if job_ids is not None:
            row.job_ids = list(job_ids)
        session.add(row)
    await session.flush()
    return len(rows)


_NAMING_CHUNK = 500
"""Ids per statement: far below SQLite's bound-parameter limit."""

_NAMES_ANY = text(
    "CASE WHEN json_type(webhook_calls.inbox_item_ids) = 'array' "
    "THEN EXISTS (SELECT 1 FROM json_each(webhook_calls.inbox_item_ids) "
    "WHERE json_each.value IN :wanted) ELSE 0 END"
).bindparams(bindparam("wanted", expanding=True))


async def _calls_naming(session: AsyncSession, wanted: set[str]) -> list[WebhookCall]:
    """The call records whose ``inbox_item_ids`` name any of ``wanted``.

    The database matches the id lists (``json_each``), so only the rows that name a line are
    loaded, not the id list of every record. A column that is not a JSON array matches nothing.
    """
    ordered = sorted(wanted)
    found: dict[Any, WebhookCall] = {}
    for start in range(0, len(ordered), _NAMING_CHUNK):
        chunk = ordered[start : start + _NAMING_CHUNK]
        rows = await session.execute(select(WebhookCall).where(_NAMES_ANY.bindparams(wanted=chunk)))
        found.update({row.id: row for row in rows.scalars()})
    return list(found.values())


async def note_settled(
    session: AsyncSession,
    item_ids: Sequence[UUID],
    final_state: FinalState,
    job_ids: Sequence[str] | None,
    *,
    at: datetime,
) -> int:
    """Append the final state of ``item_ids`` to ``settlements`` of the call records naming them.

    The live line is gone once it is settled, so the call log could not tell printed from removed
    or expired; this note is the one thing the live join cannot know (B47). Called by ``settle``
    only, so every settling path notes it exactly once. Returns how many records changed. The
    call log never blocks settling: the work runs in a savepoint and any failure is logged (ids
    only) and swallowed. The caller commits.
    """
    wanted = {str(i) for i in item_ids}
    if not wanted:
        return 0
    try:
        async with session.begin_nested():
            rows = await _calls_naming(session, wanted)
            for row in rows:
                notes = [n for n in (row.settlements or []) if isinstance(n, dict)]
                noted = {n.get("item_id") for n in notes}
                for item_id in row.inbox_item_ids:
                    if item_id in wanted and item_id not in noted:
                        notes.append(
                            {
                                "item_id": item_id,
                                "state": final_state,
                                "job_ids": list(job_ids or []),
                                "at": at.isoformat(),
                            }
                        )
                row.settlements = notes  # a new list: the JSON column notices the change
                session.add(row)
            await session.flush()
        return len(rows)
    except Exception:
        _log.warning(
            "call log: could not note settlement of %d line(s)", len(wanted), exc_info=False
        )
        return 0


async def note_jobs(session: AsyncSession, item_ids: Sequence[UUID], job_ids: Sequence[str]) -> int:
    """Add ``job_ids`` to the call records that produced ``item_ids`` (a partly printed line).

    The line stays in the inbox, so nothing is settled; the job is the part of M17's final status
    that would otherwise be lost once the remainder is removed. Never blocks the caller (savepoint,
    failures logged without payload). Returns how many records changed.
    """
    wanted = {str(i) for i in item_ids}
    if not wanted or not job_ids:
        return 0
    try:
        async with session.begin_nested():
            rows = await _calls_naming(session, wanted)
            for row in rows:
                merged = list(dict.fromkeys([*(row.job_ids or []), *job_ids]))
                if merged != list(row.job_ids or []):
                    row.job_ids = merged
                    session.add(row)
            await session.flush()
        return len(rows)
    except Exception:
        _log.warning("call log: could not note job of %d line(s)", len(wanted), exc_info=False)
        return 0
