# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one settlement function (P3 Task 4, ruling F6b).

Every path that ends a line's life (print finish, remove, clear, expiry) calls ``settle``, so
the idempotency retention clock and, later (Task 16b), the call-log settlement hook live in one
place. This module must not import from ``app.api``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inbox import InboxIdempotency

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
