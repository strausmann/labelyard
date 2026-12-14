# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Claims on inbox lines: two devices cannot print the same line twice (P3 spec 6.1, 8.4, B16).

A print claims its lines in one short ``write_transaction`` (version check, ``claim_id``,
``claimed_until``, ``version`` bump) and commits. Resolving, rendering and queueing run after
that, outside any write transaction, so no network call or render holds the sheet write lock. A
second short transaction settles the lines (``finish_print``) guarded by version and claim; the
claim is released on every other exit path (``release_claim``) and expires after five minutes
(a crash).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.inbox.events import ChangeReason, inbox_summary, publish_changed
from app.inbox.layouts import InboxApiError
from app.inbox.service import (
    InboxItemChangedError,
    InboxItemNotFoundError,
    bump_revision,
    claim_is_live,
    delete_lines,
    lines_by_id,
)
from app.inbox.settlements import note_jobs, settle
from app.models.inbox import InboxItem
from app.repositories.write_lock import write_transaction
from app.services.event_bus import EventBus

logger = logging.getLogger(__name__)

CLAIM_TTL = timedelta(minutes=5)


class InboxItemPrintingError(InboxApiError):
    """Another print holds the line (its claim has not expired)."""

    status = 409
    error_code = "inbox_item_printing"
    message = "Another device is printing this line."


@dataclass(frozen=True)
class LineRef:
    """A line as the client read it: its id and the version it saw."""

    id: UUID
    version: int


@dataclass(frozen=True)
class PrintedLine:
    """How many copies of a claimed line were printed; ``version`` is the post-claim version."""

    item_id: UUID
    copies: int
    version: int


@dataclass(frozen=True)
class ClaimedLine:
    """A frozen copy of a claimed line's fields; it stays valid after the session is gone."""

    id: UUID
    version: int
    kind: str
    source_app: str
    item_ref: str | None
    layout: dict[str, Any] | None
    copies: int
    snapshot: dict[str, Any] | None
    refreshable: bool
    snapshot_complete: bool
    image_id: UUID | None
    medium_key: str | None


@dataclass
class FinishResult:
    """What a finished print did to the inbox."""

    kept_changed: list[UUID] = field(default_factory=list)
    """Lines changed or removed while the print ran: not removed, not reduced."""
    removed: list[UUID] = field(default_factory=list)
    reduced: list[UUID] = field(default_factory=list)
    """Partly printed lines: ``copies`` dropped to the remainder."""
    released: list[UUID] = field(default_factory=list)
    """Claimed lines that stay: their claim was given back (a version bump)."""


def _claimed(row: InboxItem) -> ClaimedLine:
    return ClaimedLine(
        id=row.id,
        version=row.version,
        kind=row.kind,
        source_app=row.source_app,
        item_ref=row.item_ref,
        layout=dict(row.layout) if row.layout is not None else None,
        copies=row.copies,
        snapshot=dict(row.snapshot) if row.snapshot is not None else None,
        refreshable=row.refreshable,
        snapshot_complete=row.snapshot_complete,
        image_id=row.image_id,
        medium_key=row.medium_key,
    )


def claimed_view(row: InboxItem) -> ClaimedLine:
    """A frozen copy of ``row`` for a read-only caller (a preview: no claim is taken)."""
    return _claimed(row)


def _release(row: InboxItem) -> None:
    row.claim_id = None
    row.claimed_until = None
    row.version += 1


async def _publish(
    session: AsyncSession, bus: EventBus | None, reason: ChangeReason, item_ids: Sequence[UUID]
) -> None:
    """``inbox.changed`` after a commit; a failing read or subscriber never fails the caller."""
    if bus is None or not item_ids:
        return
    try:
        summary = await inbox_summary(session)
    except Exception:
        logger.exception("inbox summary after a claim change could not be read")
        return
    publish_changed(
        bus,
        revision=summary.revision,
        reason=reason,
        item_ids=list(item_ids),
        lines=summary.lines,
        labels=summary.labels,
        waiting=summary.waiting,
    )


async def claim_lines(
    session: AsyncSession,
    refs: Sequence[LineRef],
    *,
    bus: EventBus | None,
    now: datetime | None = None,
) -> tuple[UUID, list[ClaimedLine]]:
    """Claim ``refs`` for one print; all or none.

    Raises ``InboxItemNotFoundError`` (404), ``InboxItemChangedError`` (a stale version) and
    ``InboxItemPrintingError`` (a live claim of another print), all 409/404 and nothing claimed.
    A live claim is reported before a stale version: a device holding the pre-claim version
    learns that another print is running. A claim is an inbox write: the revision moves and
    ``inbox.changed`` (``updated``) follows the commit. No lookup, render or network call runs
    here.
    """
    when = now or datetime.now(UTC)
    claim_id = uuid4()
    async with write_transaction(session):
        found = await lines_by_id(session, [ref.id for ref in refs])
        live: list[str] = []
        for ref in refs:
            row = found.get(ref.id)
            if row is None:
                raise InboxItemNotFoundError
            if claim_is_live(row, when) and str(ref.id) not in live:
                live.append(str(ref.id))
        if live:
            # The ids of the caller's own lines that another print holds (never caller input).
            printing = InboxItemPrintingError()
            printing.detail = {"item_ids": live}
            raise printing
        for ref in refs:
            row = found[ref.id]
            if row.version != ref.version:
                raise InboxItemChangedError(row.id)
        rows = [found[i] for i in dict.fromkeys(ref.id for ref in refs)]
        for row in rows:
            row.claim_id = claim_id
            row.claimed_until = when + CLAIM_TTL
            row.version += 1
            session.add(row)
        await bump_revision(session)
        await session.flush()
        lines = [_claimed(row) for row in rows]
    await session.commit()
    await _publish(session, bus, "updated", [line.id for line in lines])
    return claim_id, lines


async def release_claim(session: AsyncSession, claim_id: UUID, *, bus: EventBus | None) -> int:
    """Give a claim back: clear it and bump ``version``; return the lines released.

    A line that no longer exists or is claimed by another print is not touched, so releasing is
    safe on every exit path, also twice. Releasing moves the revision and publishes
    ``inbox.changed`` (``updated``) after the commit; releasing nothing writes nothing.
    """
    async with write_transaction(session):
        rows = (
            (await session.execute(select(InboxItem).where(col(InboxItem.claim_id) == claim_id)))
            .scalars()
            .all()
        )
        for row in rows:
            _release(row)
            session.add(row)
        if rows:
            await bump_revision(session)
        await session.flush()
        ids = [row.id for row in rows]
    await session.commit()
    await _publish(session, bus, "updated", ids)
    return len(ids)


async def apply_printed(
    session: AsyncSession,
    claim_id: UUID,
    printed: Sequence[PrintedLine],
    *,
    job_ids: Sequence[str],
    now: datetime | None = None,
) -> FinishResult:
    """Settle a claim's lines in the caller's transaction (it holds the write lock, B40).

    A line counts only if its row still exists, still carries ``claim_id`` and still has the
    version the claim gave it; otherwise it is listed in ``kept_changed`` and left alone (a line
    another claim holds keeps that claim). A fully printed line is deleted (with its image row)
    and settled ``printed``; a partly printed one drops to the remainder of its copies with a
    version bump; every other line of the claim is released. Settling is write-once, so a line
    already settled ``removed`` is not an error. The caller commits and publishes.
    """
    by_id: dict[UUID, PrintedLine] = {}
    for p in printed:
        if p.item_id in by_id:
            # Two entries for one line would count one of them silently; the caller builds
            # one entry per line, so this is a bug there and must not settle anything.
            raise ValueError("a line was named more than once in the printed lines")
        by_id[p.item_id] = p
    found = await lines_by_id(session, list(by_id))
    own = (
        (await session.execute(select(InboxItem).where(col(InboxItem.claim_id) == claim_id)))
        .scalars()
        .all()
    )
    result = FinishResult()
    handled: set[UUID] = set()
    for item_id, p in by_id.items():
        row = found.get(item_id)
        if row is None or row.claim_id != claim_id or row.version != p.version or p.copies < 1:
            result.kept_changed.append(item_id)
            continue
        handled.add(item_id)
        if p.copies >= row.copies:
            result.removed.append(item_id)
            continue
        row.copies -= p.copies
        _release(row)
        session.add(row)
        result.reduced.append(item_id)
    for row in own:
        if row.id not in handled:
            _release(row)
            session.add(row)
            result.released.append(row.id)
    await session.flush()
    await delete_lines(session, result.removed)
    await settle(session, result.removed, "printed", list(job_ids), now=now)
    await note_jobs(session, result.reduced, list(job_ids))
    if result.removed or result.reduced or result.released:
        await bump_revision(session)
    await session.flush()
    return result


async def finish_print(
    session: AsyncSession,
    claim_id: UUID,
    printed: Sequence[PrintedLine],
    *,
    job_ids: Sequence[str],
    bus: EventBus | None,
    now: datetime | None = None,
) -> FinishResult:
    """The second short transaction of a print (``apply_printed``), then ``inbox.changed``.

    The event (``reason=printed``) goes out after the commit and never on a rollback.
    ``bus`` is required: a forgotten bus is a type error, not a silently missing event (``None``
    only when passed explicitly, by a caller with no bus).
    """
    async with write_transaction(session):
        result = await apply_printed(session, claim_id, printed, job_ids=job_ids, now=now)
    await session.commit()
    changed = [*result.removed, *result.reduced]
    if changed:
        await _publish(session, bus, "printed", changed)
    elif result.released:
        await _publish(session, bus, "updated", result.released)
    return result
