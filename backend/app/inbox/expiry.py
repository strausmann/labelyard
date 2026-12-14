# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Expiry of inbox lines and the scheduled purge of the inbox's side tables (P3 Task 26).

Maintainer decision M14: a line expires after ``inbox.expiry_days`` (30); a warning goes out
``inbox.expiry_warning_days`` (3) before; a line never disappears silently. ``expire_once`` is
the one scheduled job (plan review I5) the daily cleanup runs:

1. warn lines inside the warning window once (``expiry_warned_at``, one ``inbox.expiring``),
2. remove lines at or past ``expires_at`` through ``settle(expired)`` with one
   ``inbox.changed reason=expired`` and one ``inbox_expired`` notice,
3. delete settled idempotency records past their retention,
4. delete expired refresh rows (the in-process ``refresh_running`` lock is never derived from
   rows, F25),
5. delete image rows no line references,
6. prune the webhook call log by its retention.

Every step runs in its own transaction; a failing step is logged (step name and exception type,
never data) and the others still run. Events go out after the commit only. A line a print holds
(live claim) is deferred to the next run: removal takes the same write lock as ``claim_lines``,
so a claim and an expiry never interleave, and the claim is read under that lock.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

from app.api.webhook_call_log import prune_calls
from app.inbox import idempotency
from app.inbox.events import InboxSummary, inbox_summary, publish_changed, publish_expiring
from app.inbox.refresh import purge_expired
from app.inbox.service import bump_revision, claim_is_live, delete_lines
from app.inbox.settlements import settle
from app.models.inbox import InboxImage, InboxItem
from app.repositories.write_lock import write_transaction
from app.seed.sheet_seed import append_notice
from app.services.event_bus import EventBus
from app.settings_store import SettingsStore

logger = logging.getLogger(__name__)


def as_utc(value: datetime) -> datetime:
    """``value`` as an aware UTC time; a naive one (SQLite hands those back) is read as UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@dataclass
class ExpiryResult:
    """What one run did (counts only)."""

    warned: int = 0
    removed: int = 0
    idempotency_purged: int = 0
    refreshes_purged: int = 0
    images_purged: int = 0
    steps_failed: int = 0


async def _step[T](name: str, result: ExpiryResult, run: Callable[[], Awaitable[T]]) -> T | None:
    """Run one step; a failure is logged without its message and counted, never raised."""
    try:
        return await run()
    except Exception as exc:
        result.steps_failed += 1
        logger.error("inbox expiry step %s failed (%s)", name, type(exc).__name__)
        return None


async def _warn(
    factory: async_sessionmaker[AsyncSession], bus: EventBus | None, now: datetime, days: int
) -> int:
    async with factory() as session:
        async with write_transaction(session):
            rows = list(
                (
                    await session.execute(
                        select(InboxItem).where(
                            col(InboxItem.expires_at) <= now + timedelta(days=days),
                            col(InboxItem.expires_at) > now,
                            col(InboxItem.expiry_warned_at).is_(None),
                        )
                    )
                ).scalars()
            )
            for row in rows:
                row.expiry_warned_at = now
                session.add(row)
            await session.flush()
            labels = sum(row.copies for row in rows)
            earliest = min((as_utc(row.expires_at) for row in rows), default=None)
        await session.commit()
    if rows and earliest is not None:
        publish_expiring(bus, lines=len(rows), labels=labels, earliest_expires_at=earliest)
    return len(rows)


async def _remove(
    factory: async_sessionmaker[AsyncSession], bus: EventBus | None, now: datetime
) -> int:
    async with factory() as session:
        async with write_transaction(session):
            due = list(
                (
                    await session.execute(select(InboxItem).where(col(InboxItem.expires_at) <= now))
                ).scalars()
            )
            # A line a print holds stays until the claim is released or has lapsed.
            gone = [row for row in due if not claim_is_live(row, now)]
            ids = [row.id for row in gone]
            if not ids:
                return 0
            # The notice counts labels (copies included), like every number the inbox shows.
            labels = sum(row.copies for row in gone)
            await delete_lines(session, ids)
            await settle(session, ids, "expired", now=now)
            revision = await bump_revision(session)
            await append_notice(
                session,
                kind="inbox_expired",
                notice_id=f"inbox-expired:{now.isoformat()}",
                now=now,
                count=labels,
            )
        await session.commit()
    summary = await _summary_after(factory, now)
    publish_changed(
        bus,
        revision=revision if summary is None else summary.revision,
        reason="expired",
        item_ids=ids,
        lines=0 if summary is None else summary.lines,
        labels=0 if summary is None else summary.labels,
        waiting=0 if summary is None else summary.waiting,
    )
    return len(ids)


async def _summary_after(
    factory: async_sessionmaker[AsyncSession], now: datetime
) -> InboxSummary | None:
    """The inbox counts after a removal: read twice (a fresh session each), else ``None``.

    The removal is committed, so the event must go out even without counts: clients treat
    ``inbox.changed`` as the signal to refetch and the counts are only a convenience.
    """
    for attempt in (1, 2):
        try:
            async with factory() as session:
                return await inbox_summary(session, now=now)
        except Exception as exc:
            logger.error(
                "inbox summary after expiry could not be read (%s, try %d)",
                type(exc).__name__,
                attempt,
            )
    return None


async def _purge_idempotency(
    factory: async_sessionmaker[AsyncSession], now: datetime, days: int
) -> int:
    async with factory() as session:
        async with write_transaction(session):
            purged = await idempotency.purge(session, now=now, days=days)
        await session.commit()
    return purged


async def _purge_refreshes(factory: async_sessionmaker[AsyncSession], now: datetime) -> int:
    async with factory() as session:
        async with write_transaction(session):
            purged = await purge_expired(session, now=now)
        await session.commit()
    return purged


async def _delete_orphan_images(factory: async_sessionmaker[AsyncSession]) -> int:
    """Delete the image rows whose line is gone (the FK cascade does it where it is enforced)."""
    async with factory() as session:
        async with write_transaction(session):
            result = await session.execute(
                delete(InboxImage).where(col(InboxImage.item_id).not_in(select(col(InboxItem.id))))
            )
            purged = int(result.rowcount or 0)  # type: ignore[attr-defined]
        await session.commit()
    return purged


async def _prune_call_log(factory: async_sessionmaker[AsyncSession], now: datetime) -> None:
    async with factory() as session:
        async with write_transaction(session):
            await prune_calls(session, now)
        await session.commit()


async def expire_once(
    factory: async_sessionmaker[AsyncSession],
    *,
    store: SettingsStore,
    bus: EventBus | None,
    now: datetime,
) -> ExpiryResult:
    """Run the scheduled inbox purge once at ``now``; see the module docstring.

    The settings are read on every run, so a change applies without a restart.
    """
    result = ExpiryResult()
    warning_days = int(store.get("inbox.expiry_warning_days"))
    idempotency_days = int(store.get("inbox.idempotency_days"))
    warned = await _step("warn", result, lambda: _warn(factory, bus, now, warning_days))
    removed = await _step("remove", result, lambda: _remove(factory, bus, now))
    purged = await _step(
        "idempotency", result, lambda: _purge_idempotency(factory, now, idempotency_days)
    )
    refreshes = await _step("refreshes", result, lambda: _purge_refreshes(factory, now))
    images = await _step("images", result, lambda: _delete_orphan_images(factory))
    await _step("call_log", result, lambda: _prune_call_log(factory, now))
    result.warned = warned or 0
    result.removed = removed or 0
    result.idempotency_purged = purged or 0
    result.refreshes_purged = refreshes or 0
    result.images_purged = images or 0
    counts = (
        result.warned,
        result.removed,
        result.idempotency_purged,
        result.refreshes_purged,
        result.images_purged,
    )
    if any(counts):
        logger.info(
            "inbox expiry: %d warned, %d removed, %d idempotency, %d refreshes, %d images purged",
            result.warned,
            result.removed,
            result.idempotency_purged,
            result.refreshes_purged,
            result.images_purged,
        )
    return result
