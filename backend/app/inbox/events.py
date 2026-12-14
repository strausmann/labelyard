# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ``inbox`` event channel and the summary every client resyncs from (spec 8.1, B25).

Events carry counts and line ids only, never titles or snapshot data: upstream text stays out of
the event log and the metrics, and clients refetch ``GET /inbox``. The channel has no printer
restriction (like ``sheets``): every event stream subscribes to it. Publishers call
``publish_changed`` after the write has committed, so a client that reacts by reading sees the
new state.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.models.inbox import InboxItem, InboxState
from app.services.event_bus import BusEvent, EventBus

logger = logging.getLogger(__name__)

INBOX_CHANNEL = "inbox"
INBOX_CHANGED = "inbox.changed"
INBOX_EXPIRING = "inbox.expiring"
# The default warning window of M14 (``inbox.expiry_warning_days``): lines expiring within this
# many days count as "expiring soon". The live value comes from the settings store through
# ``bind_warning_days``.
EXPIRING_SOON_DAYS = 3

WarningDaysSource = Callable[[], int]
_warning_days_source: WarningDaysSource | None = None


def bind_warning_days(source: WarningDaysSource | None) -> WarningDaysSource | None:
    """Read the warning window from ``source`` (the settings store at startup).

    Returns the source it replaces.
    """
    global _warning_days_source
    previous, _warning_days_source = _warning_days_source, source
    return previous


def warning_days() -> int:
    """The one warning window: the summary count, the page text and the daily warning follow it."""
    source = _warning_days_source
    return EXPIRING_SOON_DAYS if source is None else int(source())


ChangeReason = Literal["added", "updated", "removed", "printed", "expired", "accepted"]
FrameReason = ChangeReason | Literal["snapshot"]
"""What an ``inbox.changed`` frame carries; ``snapshot`` is the connect frame, not a change."""


def changed_data(
    *,
    revision: int,
    reason: FrameReason,
    item_ids: Sequence[UUID],
    lines: int,
    labels: int,
    waiting: int,
) -> dict[str, object]:
    """The ``data`` of an ``inbox.changed`` frame: the one place its shape is written down."""
    return {
        "revision": revision,
        "reason": reason,
        "item_ids": [str(i) for i in item_ids],
        "lines": lines,
        "labels": labels,
        "waiting": waiting,
    }


def _publish(bus: EventBus, event_type: str, data: dict[str, object]) -> None:
    bus.publish(
        INBOX_CHANNEL,
        BusEvent(
            channel=INBOX_CHANNEL,
            event_id=bus.next_event_id(INBOX_CHANNEL),
            event_type=event_type,
            timestamp=datetime.now(UTC),
            data=data,
        ),
    )


def publish_changed(
    bus: EventBus | None,
    *,
    revision: int,
    reason: ChangeReason,
    item_ids: Sequence[UUID],
    lines: int,
    labels: int,
    waiting: int,
) -> None:
    """Publish ``inbox.changed``. A failing subscriber must not hide a committed write."""
    if bus is None:
        return
    try:
        _publish(
            bus,
            INBOX_CHANGED,
            changed_data(
                revision=revision,
                reason=reason,
                item_ids=item_ids,
                lines=lines,
                labels=labels,
                waiting=waiting,
            ),
        )
    except Exception:
        logger.exception("inbox.changed (%s) could not be published", reason)


def publish_expiring(
    bus: EventBus | None, *, lines: int, labels: int, earliest_expires_at: datetime
) -> None:
    """Publish ``inbox.expiring`` (daily cleanup, M14); never raises."""
    if bus is None:
        return
    try:
        _publish(
            bus,
            INBOX_EXPIRING,
            {
                "lines": lines,
                "labels": labels,
                "earliest_expires_at": earliest_expires_at.isoformat(),
            },
        )
    except Exception:
        logger.exception("inbox.expiring could not be published")


@dataclass(frozen=True)
class InboxSummary:
    """Counts of the inbox (internal; ``GET /inbox`` serialises it as spec 8.1)."""

    lines: int
    labels: int
    waiting: int
    expiring_soon_lines: int
    expiring_soon_labels: int
    revision: int


async def inbox_summary(session: AsyncSession, *, now: datetime | None = None) -> InboxSummary:
    """Counts labels (copies included), not lines; ``waiting`` = labels of lines not from the UI."""
    horizon = (now or datetime.now(UTC)) + timedelta(days=warning_days())
    soon = col(InboxItem.expires_at) <= horizon
    copies = col(InboxItem.copies)
    row = (
        await session.execute(
            select(
                func.count(),
                func.coalesce(func.sum(copies), 0),
                func.coalesce(func.sum(copies).filter(col(InboxItem.origin) != "ui"), 0),
                func.count().filter(soon),
                func.coalesce(func.sum(copies).filter(soon), 0),
            )
        )
    ).one()
    state = await session.get(InboxState, 1)
    return InboxSummary(
        lines=int(row[0]),
        labels=int(row[1]),
        waiting=int(row[2]),
        expiring_soon_lines=int(row[3]),
        expiring_soon_labels=int(row[4]),
        revision=state.revision if state is not None else 0,
    )
