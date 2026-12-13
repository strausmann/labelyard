# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one settlement function (P3 Task 4, ruling F6b).

Every path that ends a line's life (print finish, remove, clear, expiry) calls ``settle``, so
the idempotency retention clock and the call-log settlement note (Task 16b, B47) live in one
place. This module must not import from ``app.api``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.models.inbox import InboxIdempotency
from app.models.webhook_call import WebhookCall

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
    caller commits.
    """
    wanted = {str(i) for i in item_ids}
    if not wanted:
        return 0
    # At most a couple of thousand rows (the log's retention cap): filter the id lists here, which
    # works the same on every database, instead of querying inside a JSON column.
    candidates = (
        await session.execute(select(col(WebhookCall.id), col(WebhookCall.inbox_item_ids)))
    ).all()
    hit = [row_id for row_id, ids in candidates if wanted.intersection(ids or [])]
    if not hit:
        return 0
    rows = (
        (await session.execute(select(WebhookCall).where(col(WebhookCall.id).in_(hit))))
        .scalars()
        .all()
    )
    for row in rows:
        notes = list(row.settlements or [])
        for item_id in row.inbox_item_ids:
            if item_id in wanted:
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
