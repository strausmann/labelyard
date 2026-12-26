# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Writers of inbox lines (P3 spec 6.2, 6.3, 6.4): add, change, remove and clear.

Claims (``app.inbox.claims``), the accept step and unparking also write lines; they share the
rules below.

The caller holds ``write_transaction`` (the sheet write lock), so the merge and limit checks
here cannot interleave with another writer. Nothing is committed here; the caller commits.
Every write that changes a line bumps ``inbox_state.revision`` in the same transaction.

One API key below admin scope holds at most ``key_share`` (80 %) of ``inbox.max_items`` and of
the picture byte budget. Every line has one holder, the key that parked it or none
(``created_by_key_id``; lines without a key count for nobody), and its copies count for the holder.
So an add only merges into a line of the same holder, and whoever raises the copies of another
holder's line takes the whole line over.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.auth.dependencies import AuthContext
from app.inbox.images import CheckedImage
from app.inbox.layouts import InboxApiError, validate_layout
from app.inbox.settlements import settle
from app.inbox.snapshot import snapshot_hash
from app.models.inbox import INBOX_ORIGINS, InboxImage, InboxItem, InboxState
from app.schemas.print_request import RawLabelData
from app.settings_store import SettingsStore
from app.sheets.limits import key_share

MAX_COPIES = 10
_SOURCE_APP = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_MIB = 1024 * 1024


class InboxFullError(InboxApiError):
    status = 409
    error_code = "inbox_full"
    message = "The print inbox is full."

    def __init__(self, labels: int, max_labels: int) -> None:
        super().__init__()
        self.labels = labels
        self.max = max_labels
        self.detail = {"labels": labels, "max": max_labels}


class InboxKeyLimitError(InboxFullError):
    """The line would take one API key over its share of the inbox: of the labels (``labels``)
    or of the picture bytes (``image_bytes``). ``held`` is what the key holds now, ``cap`` what
    it may hold. The inbox may still have room for others."""

    error_code = "inbox_key_limit_reached"

    def __init__(self, held: int, cap: int, scope: Literal["labels", "image_bytes"]) -> None:
        if scope == "labels":
            holds = f"holds {held} {'label' if held == 1 else 'labels'} in the print inbox"
            limit = f"at most {cap}"
        else:
            holds = f"holds {held} bytes of pictures in the print inbox"
            limit = f"at most {cap} bytes"
        InboxApiError.__init__(
            self,
            f"This API key {holds} and may hold {limit}. Print or remove some of them, or let "
            "an admin raise the limit.",
        )
        self.detail = {"held": held, "cap": cap, "scope": scope}


class InboxImageBudgetError(InboxApiError):
    status = 409
    error_code = "inbox_image_budget"
    message = "The images in the print inbox would exceed the allowed total size."


class InboxLineError(InboxApiError):
    status = 422
    error_code = "invalid_request"
    message = "The inbox line is not valid."


class InboxItemNotFoundError(InboxApiError):
    status = 404
    error_code = "inbox_item_not_found"
    message = "The inbox line does not exist."


class InboxItemChangedError(InboxApiError):
    """The line changed since the caller read it.

    It carries the id only: the failed transaction is rolled back, which expires the instance, so
    the route reads the line again and serialises it through ``item_read`` (never the model raw:
    the snapshot holds the QR payload).
    """

    status = 409
    error_code = "inbox_item_changed"
    message = "The inbox line was changed by someone else."

    def __init__(self, item_id: UUID) -> None:
        super().__init__()
        self.item_id = item_id


class InboxChangedError(InboxApiError):
    status = 409
    error_code = "inbox_changed"
    message = "The print inbox changed since it was read."

    def __init__(self, revision: int) -> None:
        super().__init__()
        self.detail = {"revision": revision}


@dataclass(frozen=True)
class InboxLimits:
    max_items: int
    expiry_days: int
    max_image_bytes: int

    @classmethod
    def from_store(cls, store: SettingsStore) -> InboxLimits:
        return cls(
            max_items=int(store.get("inbox.max_items")),
            expiry_days=int(store.get("inbox.expiry_days")),
            max_image_bytes=int(store.get("inbox.max_image_mib")) * _MIB,
        )


@dataclass(frozen=True)
class LineAuthor:
    """Who adds to the inbox, as far as the inbox cares. The default is "no key"."""

    key_id: UUID | None = None
    held_to_share: bool = False
    """A key below admin scope: it holds only a share of the inbox."""
    inbox_only: bool = False
    """A key with only the ``inbox`` scope: a refusal tells it nothing the app knows (ADR 0076: it
    reads nothing)."""

    @classmethod
    def of(cls, auth: AuthContext) -> LineAuthor:
        """A request's author. A browser session counts as the key it was signed in with; SSO,
        the Pangolin bypass and a signed Kept delivery have no key (their ``scope`` is only the
        one the route asked for, so it says nothing)."""
        if auth.api_key_id is None:
            return cls()
        return cls(auth.api_key_id, auth.scope != "admin", auth.scope == "inbox")


NO_KEY = LineAuthor()


@dataclass(frozen=True)
class NewLabelLine:
    source_app: str
    item_ref: str | None
    layout: dict[str, Any]
    snapshot: RawLabelData
    copies: int
    refreshable: bool
    origin: str
    origin_detail: str | None
    origin_rule_id: UUID | None = None
    intended_printer_id: UUID | None = None
    snapshot_complete: bool = True
    author: LineAuthor = NO_KEY


@dataclass(frozen=True)
class NewImageLine:
    source_app: str
    origin: str
    origin_detail: str | None
    image: CheckedImage
    data: bytes
    medium_key: str
    copies: int = 1
    author: LineAuthor = NO_KEY


@dataclass(frozen=True)
class AddResult:
    item_id: UUID
    outcome: Literal["parked", "merged"]
    revision: int
    added_copies: int
    """Copies this call put on the line (a capped merge adds less than was requested)."""


def _check_common(source_app: str, origin: str, copies: int) -> None:
    if not _SOURCE_APP.fullmatch(source_app):
        raise InboxLineError("source_app is not valid")
    if origin not in INBOX_ORIGINS:
        raise InboxLineError("origin is not valid")
    if not 1 <= copies <= MAX_COPIES:
        raise InboxLineError(f"copies must be between 1 and {MAX_COPIES}")


async def labels_in_inbox(session: AsyncSession) -> int:
    """The number of labels, copies included (limit M14)."""
    total = (
        await session.execute(select(func.coalesce(func.sum(InboxItem.copies), 0)))
    ).scalar_one()
    return int(total)


async def _image_bytes_in_inbox(session: AsyncSession) -> int:
    total = (
        await session.execute(select(func.coalesce(func.sum(InboxImage.size_bytes), 0)))
    ).scalar_one()
    return int(total)


async def _held_by(session: AsyncSession, key_id: UUID) -> tuple[int, int]:
    """The labels and the picture bytes of the lines ``key_id`` parked."""
    mine = col(InboxItem.created_by_key_id) == key_id
    labels = select(func.coalesce(func.sum(InboxItem.copies), 0)).where(mine)
    pictures = (
        select(func.coalesce(func.sum(InboxImage.size_bytes), 0))
        .join(InboxItem, col(InboxImage.item_id) == col(InboxItem.id))
        .where(mine)
    )
    return (
        int((await session.execute(labels)).scalar_one()),
        int((await session.execute(pictures)).scalar_one()),
    )


async def _current_revision(session: AsyncSession) -> int:
    state = await session.get(InboxState, 1)
    return state.revision if state is not None else 0


def _same_holder(row: InboxItem, author: LineAuthor) -> bool:
    return row.created_by_key_id == author.key_id  # no key equals no key


async def bump_revision(session: AsyncSession) -> int:
    state = await session.get(InboxState, 1)
    if state is None:  # the migration seeds the row; a schema from create_all does not
        state = InboxState(id=1, revision=0)
        session.add(state)
    state.revision += 1
    return state.revision


def claim_is_live(item: InboxItem, now: datetime) -> bool:
    """A print holds the line: a claim whose ``claimed_until`` has not passed yet."""
    until = item.claimed_until
    if item.claim_id is None or until is None:
        return False
    return (until if until.tzinfo is not None else until.replace(tzinfo=UTC)) > now


async def _find_label(
    session: AsyncSession, line: NewLabelLine, digest: str, now: datetime
) -> InboxItem | None:
    ref = (
        col(InboxItem.item_ref).is_(None)
        if line.item_ref is None
        else col(InboxItem.item_ref) == line.item_ref
    )
    rows = (
        await session.execute(
            select(InboxItem)
            .where(
                col(InboxItem.kind) == "label",
                col(InboxItem.source_app) == line.source_app,
                ref,
                col(InboxItem.snapshot_hash) == digest,
            )
            .order_by(col(InboxItem.created_at))
        )
    ).scalars()
    # A claimed line is being printed: merging into it would add copies the print never sees
    # and then loses (it removes or reduces the line by its own count). Park a new line instead.
    return next(
        (
            row
            for row in rows
            if row.layout == line.layout
            and not claim_is_live(row, now)
            and _same_holder(row, line.author)
        ),
        None,
    )


async def _merge(
    session: AsyncSession,
    item: InboxItem,
    copies: int,
    author: LineAuthor,
    limits: InboxLimits,
    now: datetime,
) -> AddResult:
    """Add ``copies`` to ``item``, capped. A merge that adds nothing changes nothing."""
    added = min(MAX_COPIES, item.copies + copies) - item.copies
    if added <= 0:
        return AddResult(item.id, "merged", await _current_revision(session), 0)
    await _check_room(session, limits, added, author)
    item.copies += added
    item.version += 1
    item.updated_at = now
    return AddResult(item.id, "merged", await bump_revision(session), added)


async def _check_room(
    session: AsyncSession,
    limits: InboxLimits,
    extra: int,
    author: LineAuthor,
    *,
    taken_over: int | None = None,
) -> None:
    """``extra`` more labels must fit the author's share and then the inbox. With ``taken_over``
    (the whole line the author becomes the holder of) the share must take all of it."""
    if extra <= 0:
        return
    if author.held_to_share and author.key_id is not None:
        held, _bytes = await _held_by(session, author.key_id)
        share = key_share(limits.max_items)
        if held + (extra if taken_over is None else taken_over) > share:
            raise InboxKeyLimitError(held, share, "labels")
    current = await labels_in_inbox(session)
    if current + extra > limits.max_items:
        raise InboxFullError(current, limits.max_items)


async def _check_image_room(
    session: AsyncSession, limits: InboxLimits, size: int, author: LineAuthor
) -> None:
    await _check_image_share(session, limits, size, author)
    if await _image_bytes_in_inbox(session) + size > limits.max_image_bytes:
        raise InboxImageBudgetError


async def _check_image_share(
    session: AsyncSession, limits: InboxLimits, size: int, author: LineAuthor
) -> None:
    if author.held_to_share and author.key_id is not None:
        _labels, held = await _held_by(session, author.key_id)
        share = key_share(limits.max_image_bytes)
        if held + size > share:
            raise InboxKeyLimitError(held, share, "image_bytes")


async def add_label_line(
    session: AsyncSession,
    line: NewLabelLine,
    *,
    limits: InboxLimits,
    now: datetime | None = None,
) -> AddResult:
    _check_common(line.source_app, line.origin, line.copies)
    layout = validate_layout(line.layout)
    when = now or datetime.now(UTC)
    digest = snapshot_hash(line.snapshot)
    stored_line = replace(line, layout=layout)
    existing = await _find_label(session, stored_line, digest, when)
    if existing is not None:
        return await _merge(session, existing, line.copies, line.author, limits, when)
    await _check_room(session, limits, line.copies, line.author)
    item = InboxItem(
        kind="label",
        created_by_key_id=line.author.key_id,
        source_app=line.source_app,
        item_ref=line.item_ref,
        refreshable=line.refreshable,
        layout=layout,
        snapshot=line.snapshot.model_dump(mode="json", exclude_none=True),
        snapshot_at=when,
        snapshot_complete=line.snapshot_complete,
        snapshot_hash=digest,
        copies=line.copies,
        origin=line.origin,
        origin_detail=line.origin_detail,
        origin_rule_id=line.origin_rule_id,
        intended_printer_id=line.intended_printer_id,
        created_at=when,
        updated_at=when,
        expires_at=when + timedelta(days=limits.expiry_days),
    )
    session.add(item)
    await session.flush()
    return AddResult(item.id, "parked", await bump_revision(session), line.copies)


async def add_image_line(
    session: AsyncSession,
    line: NewImageLine,
    *,
    limits: InboxLimits,
    now: datetime | None = None,
) -> AddResult:
    _check_common(line.source_app, line.origin, line.copies)
    if line.data != line.image.data:
        raise ValueError("an image line stores the checked bytes, CheckedImage.data")
    when = now or datetime.now(UTC)
    sha = line.image.sha256
    candidates = (
        await session.execute(
            select(InboxItem)
            .where(
                col(InboxItem.kind) == "image",
                col(InboxItem.source_app) == line.source_app,
                col(InboxItem.medium_key) == line.medium_key,
                col(InboxItem.snapshot_hash) == sha,
            )
            .order_by(col(InboxItem.created_at))
        )
    ).scalars()
    existing = next(
        (
            row
            for row in candidates
            if not claim_is_live(row, when) and _same_holder(row, line.author)
        ),
        None,
    )
    if existing is not None:
        return await _merge(session, existing, line.copies, line.author, limits, when)
    await _check_room(session, limits, line.copies, line.author)
    await _check_image_room(session, limits, line.image.size_bytes, line.author)
    # The item first, then its image, then the link back; one transaction (the caller commits).
    item = InboxItem(
        kind="image",
        created_by_key_id=line.author.key_id,
        source_app=line.source_app,
        snapshot_hash=sha,
        medium_key=line.medium_key,
        copies=line.copies,
        origin=line.origin,
        origin_detail=line.origin_detail,
        created_at=when,
        updated_at=when,
        snapshot_at=when,
        expires_at=when + timedelta(days=limits.expiry_days),
    )
    session.add(item)
    await session.flush()
    image = InboxImage(
        item_id=item.id,
        data=line.data,
        mime=line.image.mime,
        width_px=line.image.width_px,
        height_px=line.image.height_px,
        sha256=sha,
        size_bytes=line.image.size_bytes,
    )
    session.add(image)
    await session.flush()
    item.image_id = image.id
    await session.flush()
    return AddResult(item.id, "parked", await bump_revision(session), line.copies)


async def lines_by_id(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, InboxItem]:
    rows = (
        (await session.execute(select(InboxItem).where(col(InboxItem.id).in_(list(ids)))))
        .scalars()
        .all()
    )
    return {row.id: row for row in rows}


async def update_item(
    session: AsyncSession,
    item_id: UUID,
    version: int,
    *,
    copies: int | None = None,
    layout: dict[str, Any] | None = None,
    limits: InboxLimits | None = None,
    now: datetime | None = None,
    author: LineAuthor = NO_KEY,
) -> InboxItem:
    """Change a line's copies and/or layout if ``version`` is still current (optimistic lock).

    The caller holds the write lock. A change bumps ``version`` and the hub revision; a request
    that leaves the line as it is changes nothing and bumps neither. With
    ``limits`` an increase of ``copies`` must still fit the inbox (limit M14) and ``author``'s
    share of it. An increase on another holder's line makes ``author`` its holder, once the whole
    line fits the author's share; no other change moves the holder.
    """
    if copies is None and layout is None:
        raise InboxLineError("nothing to change")
    item = (await lines_by_id(session, [item_id])).get(item_id)
    if item is None:
        raise InboxItemNotFoundError
    if item.version != version:
        raise InboxItemChangedError(item.id)
    changed = False
    if copies is not None:
        if not 1 <= copies <= MAX_COPIES:
            raise InboxLineError(f"copies must be between 1 and {MAX_COPIES}")
        if copies != item.copies:
            takes_over = copies > item.copies and not _same_holder(item, author)
            if limits is not None:
                await _check_room(
                    session,
                    limits,
                    copies - item.copies,
                    author,
                    taken_over=copies if takes_over else None,
                )
                if takes_over and item.kind == "image":
                    size = select(col(InboxImage.size_bytes)).where(
                        col(InboxImage.item_id) == item.id
                    )
                    picture = (await session.execute(size)).scalar_one_or_none() or 0
                    await _check_image_share(session, limits, picture, author)
            if takes_over:
                item.created_by_key_id = author.key_id
            item.copies = copies
            changed = True
    if layout is not None:
        if item.kind != "label":
            raise InboxLineError("only a label line has a layout")
        checked = validate_layout(layout)
        if checked != item.layout:
            item.layout = checked
            changed = True
    if not changed:
        return item  # the request asked for what the line already is: no new version, no revision
    item.version += 1
    item.updated_at = now or datetime.now(UTC)
    session.add(item)
    await bump_revision(session)
    await session.flush()
    return item


async def delete_lines(session: AsyncSession, ids: Sequence[UUID]) -> None:
    """Delete lines and their ``inbox_images`` rows in the caller's transaction.

    The one deleter: the API (remove, clear), a finished print and expiry all use it, so an
    image line's bytes never outlive it. It does not settle or bump the revision.
    """
    if not ids:
        return
    await session.execute(delete(InboxImage).where(col(InboxImage.item_id).in_(list(ids))))
    await session.execute(delete(InboxItem).where(col(InboxItem.id).in_(list(ids))))
    await session.flush()
    session.expire_all()


async def remove_lines(session: AsyncSession, refs: Sequence[tuple[UUID, int]]) -> list[UUID]:
    """Remove lines by ``(id, version)``: all or nothing, settled as ``removed``.

    An unknown id raises ``InboxItemNotFoundError``, a stale version ``InboxItemChangedError``;
    in both cases nothing was removed. The caller holds the write lock and commits.
    """
    ids = list(dict.fromkeys(ref[0] for ref in refs))
    found = await lines_by_id(session, ids)
    for item_id, version in refs:
        item = found.get(item_id)
        if item is None:
            raise InboxItemNotFoundError
        if item.version != version:
            raise InboxItemChangedError(item.id)
    await delete_lines(session, ids)
    await settle(session, ids, "removed")
    await bump_revision(session)
    await session.flush()
    return ids


async def clear(session: AsyncSession, revision: int) -> list[UUID]:
    """Remove every line if ``revision`` is the current one; return the removed ids."""
    state = await session.get(InboxState, 1)
    current = state.revision if state is not None else 0
    if revision != current:
        raise InboxChangedError(current)
    ids = list((await session.execute(select(col(InboxItem.id)))).scalars())
    if not ids:
        return []
    await delete_lines(session, ids)
    await settle(session, ids, "removed")
    await bump_revision(session)
    await session.flush()
    return ids
