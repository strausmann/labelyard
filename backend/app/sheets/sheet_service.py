# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Physical sheets: create, next code, mark, unmark, resolve, discard, list, lookups (spec 8, 10).

Every write runs in ``write_transaction`` (``app.repositories.write_lock``): the write lock is
its first statement, and every read the write decides on (free cells, sheet state, the
counter) happens after it. Two writers on the same sheet are therefore serialised and the
second one decides on what the first committed (Review Focus 3, 4). Events are published
after the commit.

A free cell has no row. Cell numbers run from 1 to the cell count of the sheet's **pinned**
version (D14), never of the type's current one.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.asn.settle import ASN_CELL_SOURCE, SettledCell, settle_asn_reservations
from app.auth.dependencies import effective_scope
from app.auth.ownership import KEY_ACTOR_PREFIX, key_actor, owner_key_of
from app.models.api_key import ApiKey
from app.models.job import Job
from app.models.sheet import Sheet, SheetCell, SheetIdCounter, SheetType, SheetTypeVersion
from app.repositories import sheet_types as types_repo
from app.repositories import sheets as repo
from app.repositories.write_lock import write_transaction
from app.services.event_bus import EventBus
from app.sheets import limits
from app.sheets.errors import (
    CellOutOfRangeError,
    CellsNotMarkedByHandError,
    CellsNotUnconfirmedError,
    CellsTakenError,
    IdPlacementMismatchError,
    InvalidFieldError,
    NoUnconfirmedCellsError,
    SheetBusyError,
    SheetDiscardedError,
    SheetKeyLimitReachedError,
    SheetLimitReachedError,
    SheetNotFoundError,
    SheetTypeArchivedError,
    SheetTypeNotFoundError,
    SheetTypeVersionNotFoundError,
    TextTooLongError,
    UnconfirmedCountChangedError,
)
from app.sheets.events import SheetTouched, publish_sheet_updated, publish_touched
from app.sheets.text import log_value, sanitise_text

logger = logging.getLogger(__name__)

PURPOSE_MAX = 120
NOTE_MAX = 500
DEFAULT_HAND_PURPOSE = "marked by hand"
HUB_SOURCE = "hub"  # the source of the cell the hub fills itself: the sheet ID label
ID_CELL_PURPOSE = "Sheet ID"
# "cell" is created by create_sheet_with_id_label; "back_side" by create_sheet_with_back_label,
# which queues the back-side job after this function committed the sheet (#350).
_ID_PLACEMENTS = ("margin", "manual", "back_side")
_STATE_FILTERS = ("active", "full", "discarded", "all")


@dataclass
class MarkedCell:
    cell: int
    purpose: str | None = None


@dataclass
class SheetDetail:
    sheet: Sheet
    type: SheetType
    version: SheetTypeVersion
    cells: list[SheetCell]
    total: int
    used: int
    reserved: int
    unconfirmed: int

    @property
    def free(self) -> int:
        return self.total - self.used - self.reserved - self.unconfirmed

    @property
    def state(self) -> str:
        return self.sheet.state


@dataclass
class SheetListRow:
    sheet: Sheet
    type: SheetType
    version: SheetTypeVersion
    total: int
    used: int
    reserved: int
    unconfirmed: int

    @property
    def free(self) -> int:
        return self.total - self.used - self.reserved - self.unconfirmed


@dataclass
class CellHit:
    code: str
    cell: int
    state: str
    purpose: str | None
    updated_at: datetime


@dataclass(frozen=True)
class Creator:
    """Who created a sheet, for an admin who looks for what fills a key's share (#473)."""

    id: str  # the stored author: what the list's ``created_by`` filter takes
    kind: Literal["key", "other"]
    name: str | None  # the key's name (``None``: deleted), else the person or part of the hub


async def creators_of(session: AsyncSession, authors: Iterable[str | None]) -> dict[str, Creator]:
    """``authors`` (stored values) as creators, by stored value; a key only ever by its name."""
    stored = sorted({a for a in authors if a is not None})
    keys: dict[str, UUID] = {}
    for author in stored:
        key_id = owner_key_of(author) if author.startswith(KEY_ACTOR_PREFIX) else None
        if key_id is not None:
            keys[author] = UUID(key_id)
    names = await repo.key_names(session, sorted(set(keys.values())))
    return {
        a: Creator(a, "key", names.get(keys[a]))
        if a in keys
        else Creator(a, "other", a.removeprefix("user:"))
        for a in stored
    }


async def list_creators(session: AsyncSession) -> list[tuple[Creator, int]]:
    """Who holds active sheets, with how many, the most first."""
    counts = await repo.active_by_creator(session)
    creators = await creators_of(session, [a for a, _ in counts])
    return [(creators[a], n) for a, n in counts]


def _now() -> datetime:
    return datetime.now(UTC)


def is_id_cell(cell: SheetCell) -> bool:
    """Whether the cell holds the sheet's ID label (267-06).

    The reservation writes that cell with the hub's own source and the fixed ID purpose and no
    reference; an item never carries the hub source (the print schema refuses it). A later
    hub-sourced cell of another kind is therefore not mistaken for the ID label.
    """
    return cell.source == HUB_SOURCE and cell.purpose == ID_CELL_PURPOSE and cell.ref is None


def _clean(field: str, value: str, max_len: int, *, multiline: bool = False) -> str:
    try:
        return sanitise_text(value, max_len=max_len, multiline=multiline)
    except ValueError:
        raise TextTooLongError(field) from None


def _clean_marks(cells: list[MarkedCell]) -> dict[int, str]:
    """Cell number → purpose; duplicates collapse onto the first, empty means the default."""
    out: dict[int, str] = {}
    for mark in cells:
        purpose = "" if mark.purpose is None else _clean("purpose", mark.purpose, PURPOSE_MAX)
        out.setdefault(mark.cell, purpose or DEFAULT_HAND_PURPOSE)
    return out


def prepare_new_sheet(
    used_cells: list[MarkedCell], note: str | None
) -> tuple[dict[int, str], str | None]:
    """The hand marks and the note of a new sheet, sanitised: what ``create_sheet_locked`` takes.

    Both ways of creating a sheet (``create_sheet`` and a reservation that creates one) clean
    their input here, so the two cannot disagree about what is stored.
    """
    marks = _clean_marks(used_cells)
    clean_note = None if note is None else _clean("note", note, NOTE_MAX, multiline=True) or None
    return marks, clean_note


def format_code(prefix: str, value: int) -> str:
    """``L4736-0002``; four digits, a counter above 9999 grows to five (spec 7.1)."""
    return f"{prefix}-{value:04d}"


def _total(version: SheetTypeVersion) -> int:
    return version.cols * version.rows


def _check_range(numbers: list[int], total: int) -> None:
    bad = sorted({n for n in numbers if n < 1 or n > total})
    if bad:
        raise CellOutOfRangeError(bad, total)


async def allocate_code(session: AsyncSession, prefix: str) -> str:
    """Read-increment the prefix counter in the caller's transaction (no lock, no commit).

    The caller holds ``acquire_sheet_write_lock``. Counters never decrease and never reset.
    """
    row = await repo.counter(session, prefix)
    if row is None:
        value = 1
        session.add(SheetIdCounter(prefix=prefix, next_value=2))
    else:
        value = row.next_value
        row.next_value = value + 1
    await session.flush()
    return format_code(prefix, value)


async def peek_next_code(session: AsyncSession, type_key: str) -> str:
    """The code the next sheet would probably get; a hint, not a reservation (spec 10.1)."""
    t = await types_repo.get_by_key(session, type_key)
    if t is None:
        raise SheetTypeNotFoundError()
    row = await repo.counter(session, t.prefix)
    return format_code(t.prefix, 1 if row is None else row.next_value)


async def _detail(session: AsyncSession, sheet: Sheet) -> SheetDetail:
    t = await session.get(SheetType, sheet.type_id)
    v = await session.get(SheetTypeVersion, sheet.type_version_id)
    if t is None or v is None:  # foreign keys make this unreachable
        raise SheetNotFoundError()
    cells = await repo.cells_of(session, sheet.id)
    counts = {"used": 0, "reserved": 0, "unconfirmed": 0}
    for c in cells:
        counts[c.state] += 1
    return SheetDetail(
        sheet=sheet,
        type=t,
        version=v,
        cells=cells,
        total=_total(v),
        used=counts["used"],
        reserved=counts["reserved"],
        unconfirmed=counts["unconfirmed"],
    )


async def _sheet(session: AsyncSession, code: str) -> Sheet:
    sheet = await repo.get_by_code(session, code)
    if sheet is None:
        raise SheetNotFoundError()
    return sheet


async def _writable(session: AsyncSession, code: str) -> SheetDetail:
    sheet = await _sheet(session, code)
    if sheet.state == "discarded":
        raise SheetDiscardedError()
    return await _detail(session, sheet)


def _publish(bus: EventBus | None, detail: SheetDetail, changed: list[int]) -> None:
    publish_sheet_updated(
        bus,
        code=detail.sheet.code,
        free=detail.free,
        total=detail.total,
        changed=changed,
        state=detail.sheet.state,
    )


async def get_sheet(session: AsyncSession, code: str) -> SheetDetail:
    """The sheet with all non-free cells; a discarded sheet is returned, not refused."""
    return await _detail(session, await _sheet(session, code))


async def get_cell(
    session: AsyncSession, code: str, n: int
) -> tuple[SheetDetail, SheetCell | None]:
    """The sheet and its cell ``n`` (``None`` while the cell is free); a number outside the
    sheet is ``cell_out_of_range`` (#248)."""
    detail = await get_sheet(session, code)
    _check_range([n], detail.total)
    return detail, next((c for c in detail.cells if c.cell_no == n), None)


class NewSheetBatch:
    """Creates sheets in the caller's write transaction, reading what they share once.

    A print can create up to 50 sheets while the global write lock is held (R10-2), so the
    type, its version and the prefix counter are read once for the batch, not once per sheet,
    and nothing is flushed until ``flush``. The caller holds the sheet write lock and commits;
    nothing here takes a lock, so the counter in memory is the only view of it. A rollback
    un-burns the codes.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._types: dict[str, SheetType] = {}
        self._versions: dict[tuple[UUID, int | None], SheetTypeVersion] = {}
        self._counters: dict[str, SheetIdCounter] = {}
        # Active sheets, read once per batch under the caller's write lock (#204): the hub's and
        # each type's, plus the sheets this batch added (nothing is flushed until ``flush``).
        self._active_hub: int | None = None
        self._active_by_type: dict[UUID, int] = {}
        # The same counts for the sheets one key created, when the author is held to a share
        # (#473); ``None`` for the type means the whole hub. ``_added_by_key`` is what this
        # batch added on top of them: a refusal rolls those back.
        self._held: dict[str, bool] = {}
        self._active_by_key: dict[tuple[str, UUID | None], int] = {}
        self._added_by_key: dict[tuple[str, UUID | None], int] = {}

    async def _type(self, type_key: str) -> SheetType:
        t = self._types.get(type_key)
        if t is None:
            t = await repo.get_type_by_key(self._session, type_key)
            if t is None:
                raise SheetTypeNotFoundError()
            self._types[type_key] = t
        if t.archived_at is not None:
            raise SheetTypeArchivedError()
        return t

    async def _version(self, t: SheetType, version: int | None) -> SheetTypeVersion:
        v = self._versions.get((t.id, version))
        if v is None:
            v = (
                await types_repo.current_version(self._session, t.id)
                if version is None
                else await types_repo.get_version(self._session, t.id, version)
            )
            if v is None:  # the type exists, so only the pinned version can be missing
                raise SheetTypeVersionNotFoundError()
            self._versions[(t.id, version)] = v
        return v

    async def _next_code(self, prefix: str) -> str:
        row = self._counters.get(prefix)
        if row is None:
            existing = await repo.counter(self._session, prefix)
            if existing is None:
                row = SheetIdCounter(prefix=prefix, next_value=1)
                self._session.add(row)
            else:
                row = existing
            self._counters[prefix] = row
        value = row.next_value
        row.next_value = value + 1
        return format_code(prefix, value)

    async def _held_to_share(self, actor: str) -> bool:
        """Whether ``actor`` is a key below admin scope, so it holds only a share of the caps.

        People signed in through SSO, the hub itself and admin keys are not. A key row that is
        gone counts as held: nothing may be widened by an unknown author.
        """
        held = self._held.get(actor)
        if held is None:
            key_id = owner_key_of(actor) if actor.startswith(KEY_ACTOR_PREFIX) else None
            held = False
            if key_id is not None:
                key = await self._session.get(ApiKey, UUID(key_id))
                held = key is None or effective_scope(key.scopes) != "admin"
            self._held[actor] = held
        return held

    async def _check_key_share(self, t: SheetType, actor: str) -> None:
        """Refuse a sheet over the share of ``actor``'s key (#473), under the same write lock."""
        if not await self._held_to_share(actor):
            return
        cap = limits.caps()
        checks = (
            (None, cap.max_active, "key"),
            (t.id, cap.max_active_per_type, "key_type"),
        )
        for type_id, total, scope in checks:
            have = self._active_by_key.get((actor, type_id))
            if have is None:
                have = await repo.count_active(self._session, type_id, created_by=actor)
                self._active_by_key[(actor, type_id)] = have
            share = limits.key_share(total)
            if have + self._added_by_key.get((actor, type_id), 0) >= share:
                raise SheetKeyLimitReachedError(have, share, scope)
        for type_id in (None, t.id):
            added = self._added_by_key.get((actor, type_id), 0)
            self._added_by_key[(actor, type_id)] = added + 1

    async def _check_caps(self, t: SheetType, actor: str) -> None:
        """Refuse a sheet over ``sheets.max_active`` or ``sheets.max_active_per_type`` (#204),
        or over the author's share of them (#473).

        Runs inside the caller's write transaction, after the write lock: two creates at the
        cap decide one after the other, on what the first committed.
        """
        await self._check_key_share(t, actor)
        cap = limits.caps()
        if self._active_hub is None:
            self._active_hub = await repo.count_active(self._session)
        if t.id not in self._active_by_type:
            self._active_by_type[t.id] = await repo.count_active(self._session, t.id)
        if self._active_hub >= cap.max_active:
            raise SheetLimitReachedError(cap.max_active, "hub")
        if self._active_by_type[t.id] >= cap.max_active_per_type:
            raise SheetLimitReachedError(cap.max_active_per_type, "type")
        self._active_hub += 1
        self._active_by_type[t.id] += 1

    async def add(
        self,
        *,
        type_key: str,
        version: int | None,
        id_placement: str,
        marks: dict[int, str],
        note: str | None,
        actor: str,
        id_cell_no: int | None = None,
        api_key_id: UUID | None = None,
        asn: bool = False,
    ) -> tuple[Sheet, SheetType, SheetTypeVersion]:
        """Add one sheet pinned to a version (C8); ``marks`` and ``note`` are already sanitised.

        ``api_key_id``: the key that authenticated the request. The sheet is that key's (its share
        of the caps, #473), also when ``actor`` names something else (``grocy``).

        ``asn`` tags the sheet as one the ASN job prints (1.9.0 P4): set at creation, by that job's
        path only (no request carries it).
        """
        t = await self._type(type_key)
        v = await self._version(t, version)
        _check_range(list(marks), _total(v))
        owner = actor if api_key_id is None else key_actor(api_key_id)
        await self._check_caps(t, owner)
        sheet = Sheet(
            code=await self._next_code(t.prefix),
            type_id=t.id,
            type_version_id=v.id,
            id_placement=id_placement,
            id_cell_no=id_cell_no,
            note=note,
            asn=asn,
            created_by=owner,
            last_used_at=_now() if marks else None,
        )
        self._session.add(sheet)
        _add_hand_marks(self._session, sheet.id, marks, actor)
        return sheet, t, v

    async def flush(self) -> None:
        await self._session.flush()


async def create_sheet_locked(
    session: AsyncSession,
    *,
    type_key: str,
    version: int | None,
    id_placement: str,
    marks: dict[int, str],
    note: str | None,
    actor: str,
    id_cell_no: int | None = None,
    api_key_id: UUID | None = None,
    asn: bool = False,
) -> tuple[Sheet, SheetType, SheetTypeVersion]:
    """Create a sheet pinned to a version in the caller's write transaction (C8).

    The caller holds the sheet write lock and commits; ``marks`` and ``note`` are already
    sanitised. The counter step happens here, so a rollback un-burns the code. ``asn`` tags the
    sheet for the ASN job (see ``NewSheetBatch.add``).
    """
    batch = NewSheetBatch(session)
    created = await batch.add(
        type_key=type_key,
        version=version,
        id_placement=id_placement,
        marks=marks,
        note=note,
        actor=actor,
        id_cell_no=id_cell_no,
        api_key_id=api_key_id,
        asn=asn,
    )
    await batch.flush()
    return created


async def create_sheet(
    session: AsyncSession,
    *,
    type_key: str,
    version: int | None,
    id_placement: Literal["margin", "manual", "back_side"] = "margin",
    used_cells: list[MarkedCell],
    note: str | None,
    actor: str,
    bus: EventBus | None = None,
    id_cell_no: int | None = None,
    api_key_id: UUID | None = None,
) -> Sheet:
    """Create a sheet pinned to a version, with the cells already used marked by hand."""
    if id_placement not in _ID_PLACEMENTS:
        raise InvalidFieldError("id_placement", "not supported")
    marks, clean_note = prepare_new_sheet(used_cells, note)
    async with write_transaction(session):
        sheet, _t, _v = await create_sheet_locked(
            session,
            type_key=type_key,
            version=version,
            id_placement=id_placement,
            marks=marks,
            note=clean_note,
            actor=actor,
            id_cell_no=id_cell_no,
            api_key_id=api_key_id,
        )
        detail = await _detail(session, sheet)
        await session.commit()
    logger.info("sheet %s created (%d cells used)", log_value(sheet.code), len(marks))
    _publish(bus, detail, sorted(marks))
    return sheet


def _add_hand_marks(
    session: AsyncSession, sheet_id: UUID, marks: dict[int, str], actor: str
) -> None:
    now = _now()
    for n, purpose in sorted(marks.items()):
        session.add(
            SheetCell(
                sheet_id=sheet_id,
                cell_no=n,
                state="used",
                source="manual",
                purpose=purpose,
                marked_by_hand=True,
                updated_at=now,
                updated_by=actor,
            )
        )


async def mark_cells(
    session: AsyncSession,
    code: str,
    cells: list[MarkedCell],
    *,
    actor: str,
    bus: EventBus | None = None,
) -> SheetDetail:
    """Mark free cells as used by hand; any non-free cell refuses the whole request."""
    marks = _clean_marks(cells)
    if not marks:  # nothing to mark: no lock, no commit, no event
        return await _writable(session, code)
    async with write_transaction(session):
        before = await _writable(session, code)
        _check_range(list(marks), before.total)
        taken = sorted(c.cell_no for c in before.cells if c.cell_no in marks)
        if taken:
            raise CellsTakenError(taken)
        _add_hand_marks(session, before.sheet.id, marks, actor)
        before.sheet.last_used_at = _now()
        await session.flush()
        detail = await _detail(session, before.sheet)
        await session.commit()
    _publish(bus, detail, sorted(marks))
    return detail


async def unmark_cells(
    session: AsyncSession,
    code: str,
    cells: list[int],
    *,
    actor: str,  # noqa: ARG001 - kept for the call contract; not logged (CodeQL treats it as sensitive)
    bus: EventBus | None = None,
) -> SheetDetail:
    """Free cells that were marked by hand; a cell a job used carries a label and stays."""
    wanted = sorted(set(cells))
    if not wanted:  # nothing to free: no lock, no commit, no event
        return await _writable(session, code)
    async with write_transaction(session):
        before = await _writable(session, code)
        _check_range(wanted, before.total)
        rows = {c.cell_no: c for c in before.cells}
        bad = [
            n
            for n in wanted
            if n not in rows or rows[n].state != "used" or not rows[n].marked_by_hand
        ]
        if bad:
            raise CellsNotMarkedByHandError(bad)
        for n in wanted:
            await session.delete(rows[n])
        await session.flush()
        detail = await _detail(session, before.sheet)
        await session.commit()
    logger.info("sheet %s: %d cells un-marked", log_value(code), len(wanted))
    _publish(bus, detail, wanted)
    return detail


async def _settle_unconfirmed(
    session: AsyncSession,
    before: SheetDetail,
    wanted: list[int],
    outcome: Literal["printed", "not_printed"],
    actor: str,
) -> SheetDetail:
    """Settle ``wanted`` (all unconfirmed) inside the caller's write transaction.

    Flushes but never commits: the caller commits once, so a failure on any cell leaves
    every cell untouched. The ASN reservations of the settled ``paperless-asn`` cells follow in
    the same transaction (``hand_resolve``): a person's "not printed" frees the cell, never the
    number, which stays ``printed`` until a confirmed release.
    """
    rows = {c.cell_no: c for c in before.cells}
    await settle_asn_reservations(
        session,
        [
            SettledCell(
                before.sheet.id,
                n,
                rows[n].job_id,
                "free" if outcome == "not_printed" else "used",
            )
            for n in wanted
            if rows[n].source == ASN_CELL_SOURCE
        ],
        "hand_resolve",
    )
    now = _now()
    margin_jobs: dict[UUID, Job] = {}
    if outcome == "printed":  # a job row already purged by retention carries no margin ID
        job_ids = sorted({jid for n in wanted if (jid := rows[n].job_id) is not None})
        margin_jobs = await repo.jobs_by_id(session, job_ids)
    for n in wanted:
        row = rows[n]
        if outcome == "not_printed":
            await session.delete(row)
            continue
        before.sheet.last_used_at = now
        row.state = "used"  # source, purpose, ref, job id and the stored label stay
        row.printed_at = now  # #248: the person says it printed
        row.updated_at = now
        row.updated_by = actor
        if row.source == "hub":  # the ID label is on the sheet now (spec 7.1)
            before.sheet.id_printed = True
        elif row.job_id is not None and repo.margin_id_sheet(margin_jobs.get(row.job_id)):
            before.sheet.id_printed = True  # the job carried the margin ID
            from app.sheets.sheet_page import printed_margin_rect  # deferred: heavy renderer

            job = margin_jobs[row.job_id]
            rect = printed_margin_rect((job.payload or {}).get("detail"))
            if rect is not None:  # where it sits, for a feed mark printed later (#246)
                before.sheet.margin_id_rect = rect
        # A separate check, not a third ``elif``: the ID-cell job of a ``cell`` sheet
        # carries the mark too, and its hub cell must set both flags.
        if row.job_id is not None and repo.feed_mark_sheet(margin_jobs.get(row.job_id)):
            before.sheet.feed_mark_printed = True
            from app.sheets.sheet_page import printed_mark_rect  # deferred: heavy renderer

            mark_rect = printed_mark_rect((margin_jobs[row.job_id].payload or {}).get("detail"))
            if mark_rect is not None:  # where it sits, for a code reprinted later (#246)
                before.sheet.feed_mark_rect = mark_rect
    await session.flush()
    return await _detail(session, before.sheet)


async def resolve_cells(
    session: AsyncSession,
    code: str,
    cells: list[int],
    outcome: Literal["printed", "not_printed"],
    *,
    actor: str,
    bus: EventBus | None = None,
) -> SheetDetail:
    """Settle unconfirmed cells (OC-9): ``printed`` keeps them as used, ``not_printed`` frees."""
    if outcome not in ("printed", "not_printed"):
        raise InvalidFieldError("outcome", "must be printed or not_printed")
    wanted = sorted(set(cells))
    if not wanted:  # nothing to settle: no lock, no commit, no event
        return await _writable(session, code)
    async with write_transaction(session):
        before = await _writable(session, code)
        _check_range(wanted, before.total)
        rows = {c.cell_no: c for c in before.cells}
        bad = [n for n in wanted if n not in rows or rows[n].state != "unconfirmed"]
        if bad:
            raise CellsNotUnconfirmedError(bad)
        detail = await _settle_unconfirmed(session, before, wanted, outcome, actor)
        await session.commit()
    logger.info(
        "sheet %s: %d cells resolved as %s", log_value(code), len(wanted), log_value(outcome)
    )
    _publish(bus, detail, wanted)
    return detail


async def resolve_all_cells(
    session: AsyncSession,
    code: str,
    outcome: Literal["printed", "not_printed"],
    *,
    expected_count: int | None,
    actor: str,
    bus: EventBus | None = None,
    expected_cells: list[int] | None = None,
) -> SheetDetail:
    """Settle every unconfirmed cell of a sheet in one transaction (#282).

    The unconfirmed set is read under the write lock. ``expected_count`` lets a caller
    that showed a number to a person refuse the call when the number has changed since;
    ``expected_cells`` (the cells shown) refuses it when the set changed, also with the same
    number.
    """
    if outcome not in ("printed", "not_printed"):
        raise InvalidFieldError("outcome", "must be printed or not_printed")
    async with write_transaction(session):
        before = await _writable(session, code)
        wanted = sorted(c.cell_no for c in before.cells if c.state == "unconfirmed")
        if not wanted:
            raise NoUnconfirmedCellsError()
        if expected_count is not None and expected_count != len(wanted):
            raise UnconfirmedCountChangedError(len(wanted))
        if expected_cells is not None and sorted(set(expected_cells)) != wanted:
            raise UnconfirmedCountChangedError(len(wanted))
        detail = await _settle_unconfirmed(session, before, wanted, outcome, actor)
        await session.commit()
    logger.info(
        "sheet %s: all %d unconfirmed cells resolved as %s",
        log_value(code),
        len(wanted),
        log_value(outcome),
    )
    _publish(bus, detail, wanted)
    return detail


async def discard_sheet(
    session: AsyncSession, code: str, *, actor: str, bus: EventBus | None = None
) -> Sheet:
    """Retire a sheet; its code is never issued again. Refused while a job holds cells."""
    async with write_transaction(session):
        sheet = await _sheet(session, code)
        if sheet.state == "discarded":  # idempotent: the first discard stays on record
            await session.commit()
            return sheet
        detail = await _detail(session, sheet)
        if detail.reserved:
            raise SheetBusyError()
        # The numbers of its ASN cells stay held: a discard retires the sheet, it proves nothing
        # about the labels on it (``sheet_discarded``: a ``pending`` leftover reads as printed).
        await settle_asn_reservations(
            session,
            [
                SettledCell(
                    sheet.id, c.cell_no, c.job_id, "used" if c.state == "used" else "unconfirmed"
                )
                for c in detail.cells
                if c.source == ASN_CELL_SOURCE
            ],
            "sheet_discarded",
        )
        sheet.state = "discarded"
        sheet.discarded_at = _now()
        sheet.discarded_by = actor
        await session.flush()
        await session.commit()
    logger.info("sheet %s discarded", log_value(code))
    _publish(bus, detail, [])
    return sheet


@dataclass
class SheetListPage:
    rows: list[SheetListRow]
    has_more: bool
    used_up_hidden: int | None  # set when ``hide_used_up`` is: how many it left out


async def list_sheets(
    session: AsyncSession,
    *,
    type_key: str | None = None,
    free_at_least: int | None = None,
    state: Literal["active", "full", "discarded", "all"] = "active",
    q: str | None = None,
    back_missing: bool = False,
    hide_used_up: bool = False,
    created_by: str | None = None,
    asn: bool | None = None,
    limit: int = limits.LIST_PAGE_MAX,
    offset: int = 0,
) -> SheetListPage:
    """One page of sheets ordered OC-34: those with ``free >= free_at_least`` first, then most
    free, then code. Filters and order run in SQL, so a page is never thinned out (#204).

    ``asn``: ``True`` only the sheets the ASN job printed, ``False`` only the others, ``None``
    all of them (an ASN sheet is listed like any other sheet and carries its flag)."""
    if state not in _STATE_FILTERS:
        raise InvalidFieldError("state", "unknown filter")
    if not 1 <= limit <= limits.LIST_PAGE_MAX or offset < 0:
        raise InvalidFieldError("limit", "out of range")
    type_id: UUID | None = None
    if type_key is not None:
        t = await types_repo.get_by_key(session, type_key)
        if t is None:
            raise SheetTypeNotFoundError()
        type_id = t.id
    sheet_state = {"active": "active", "full": "active", "discarded": "discarded"}.get(state)
    f = repo.SheetListFilter(
        type_id=type_id,
        sheet_state=sheet_state,
        full=state == "full",
        q=q or None,
        back_missing=back_missing,
        hide_used_up=hide_used_up,
        created_by=created_by,
        asn=asn,
    )
    raw, has_more = await repo.list_page(
        session, f, free_at_least=free_at_least or 0, limit=limit, offset=offset
    )
    rows = [
        SheetListRow(sheet=s, type=t, version=v, total=_total(v), used=u, reserved=r, unconfirmed=c)
        for s, t, v, u, r, c in raw
    ]
    hidden = await repo.count_used_up(session, f) if hide_used_up else None
    return SheetListPage(rows=rows, has_more=has_more, used_up_hidden=hidden)


@dataclass
class AsnSheetInfo:
    """One ASN-tagged sheet with room, for the ASN job's "use up a started sheet"."""

    code: str
    free_cells: int
    total_cells: int
    last_printed_at: datetime | None
    id: UUID


async def list_asn_sheets(session: AsyncSession, type_key: str) -> list[AsnSheetInfo]:
    """The active sheets of a type that the ASN job printed and that still have a free cell.

    Fullest first (the tightest fit, so a nearly full sheet is used up), then by code. An unknown
    type is ``sheet_type_not_found``. Bounded by the per-type cap on active sheets (#204).
    """
    t = await types_repo.get_by_key(session, type_key)
    if t is None:
        raise SheetTypeNotFoundError()
    rows = await repo.list_with_counts(session, type_id=t.id, sheet_state="active", asn=True)
    counted = [
        (sheet, _total(version) - used - reserved - unconfirmed, _total(version))
        for sheet, _t, version, used, reserved, unconfirmed in rows
    ]
    roomy = [(sheet, free, cells) for sheet, free, cells in counted if free > 0]
    printed = await repo.last_printed_at(session, [sheet.id for sheet, _free, _cells in roomy])
    out = [
        AsnSheetInfo(sheet.code, free, cells, printed.get(sheet.id), sheet.id)
        for sheet, free, cells in roomy
    ]
    return sorted(out, key=lambda r: (r.free_cells, len(r.code), r.code))


@dataclass
class PurgeOutcome:
    codes: list[str]
    more: bool
    skipped: list[tuple[str, str]] = field(default_factory=list)


async def purge_discarded(
    session: AsyncSession,
    *,
    older_than_days: int,
    limit: int,
    dry_run: bool,
    codes: Sequence[str] | None = None,
) -> PurgeOutcome:
    """Delete up to ``limit`` sheets discarded more than ``older_than_days`` ago (#204, S5).

    Oldest ``discarded_at`` first, with their cells, in one write transaction; ``more`` says
    further sheets match. A dry run lists the same codes and deletes nothing. The prefix
    counters are not touched, so a purged code is never issued again. Jobs that name a purged
    sheet keep their payload.

    ``codes`` (the confirmation of a dry run, whole-branch review 1.8.0, F10): only these
    sheets, each only while it still matches, decided inside the write transaction; the others
    come back in ``skipped`` with the reason, in the order given (a code named twice counts once).
    """
    if not 1 <= limit <= limits.PURGE_LIMIT_MAX:
        raise InvalidFieldError("limit", "out of range")
    cutoff = _now() - timedelta(days=older_than_days)
    if dry_run:
        return await _purge_selection(session, cutoff, limit, codes)
    async with write_transaction(session):
        out = await _purge_selection(session, cutoff, limit, codes)
        await repo.delete_sheets(session, out.sheet_ids)
        await session.commit()
    if out.codes:
        logger.info("%d discarded sheets purged", len(out.codes))
    return PurgeOutcome(codes=out.codes, more=out.more, skipped=out.skipped)


async def delete_unused_sheet(
    session: AsyncSession, sheet_id: UUID, *, bus: EventBus | None = None
) -> bool:
    """Delete a sheet on which nothing ever was; ``True`` when it was deleted.

    A deleted sheet is announced once (``sheet.updated``, state ``deleted``): the reservation
    announced the sheet and the release changed it, and a list that shows it reads again and drops
    it. A sheet that stays announces nothing.

    For the undo of a refused or failed print that made the sheet itself
    (``ReservedPage.new_sheet``): the cells were freed, the job never reached the queue, and an
    empty sheet is all that is left
    (the ASN picker would list it as a started sheet). Decided under the write lock, on what is
    there now: a cell of any state, an ASN reservation, a job that names the sheet, a printed code,
    a discard or a note of the back side keep it, and so does a sheet a person made (the caller
    only asks for the ones its own call created). Never an error: a sheet that is gone, or taken
    meanwhile, is simply not deleted.

    **The running number is not given back.** The prefix counter is never decremented (spec 7.1,
    as for the purge of a discarded sheet): the code of the deleted sheet is burned and the next
    sheet of the type gets the next number, so a refused attempt leaves a gap in the codes and
    never a code that was issued twice.
    """
    async with write_transaction(session):
        sheet = await session.get(Sheet, sheet_id, populate_existing=True)
        if sheet is None or not await repo.sheet_is_unused(session, sheet):
            await session.rollback()
            return False
        code = sheet.code
        await repo.delete_sheets(session, [sheet_id])
        await session.commit()
    logger.info("sheet %s deleted again: nothing was ever on it", log_value(code))
    publish_touched(bus, [SheetTouched(code=code, total=0, free=0, changed=[], state="deleted")])
    return True


@dataclass
class _Selection(PurgeOutcome):
    sheet_ids: list[UUID] = field(default_factory=list)


async def _purge_selection(
    session: AsyncSession, cutoff: datetime, limit: int, codes: Sequence[str] | None
) -> _Selection:
    """The sheets a purge takes, oldest discard first, and the named codes it leaves."""
    if codes is None:
        found, more = await repo.purge_candidates(session, discarded_before=cutoff, limit=limit)
        return _Selection(
            codes=[c for _sid, c in found], more=more, sheet_ids=[s for s, _c in found]
        )
    named = list(dict.fromkeys(codes))
    state = await repo.purge_state_of(session, named)
    taken: list[tuple[datetime, str, UUID]] = []
    skipped: list[tuple[str, str]] = []
    for code in named:
        row = state.get(code)
        if row is None:
            skipped.append((code, "not_found"))
            continue
        sid, sheet_state, discarded_at = row
        if sheet_state != "discarded" or discarded_at is None:
            skipped.append((code, "not_discarded"))
        elif _aware(discarded_at) >= cutoff:
            skipped.append((code, "discarded_recently"))
        else:
            taken.append((_aware(discarded_at), code, sid))
    taken.sort()
    chosen = {c for _at, c, _sid in taken[:limit]}
    # ``more``: some matching sheet stays after this call, named or not (Codex P2 on #469), so a
    # confirmation of one batch of a larger purge still leads to the next dry run.
    others, _ = await repo.purge_candidates(
        session, discarded_before=cutoff, limit=min(len(chosen) + 1, limits.PURGE_LIMIT_MAX + 1)
    )
    return _Selection(
        codes=[c for _at, c, _sid in taken[:limit]],
        more=any(c not in chosen for _sid, c in others),
        skipped=skipped,
        sheet_ids=[sid for _at, _c, sid in taken[:limit]],
    )


def _aware(at: datetime) -> datetime:
    """SQLite hands back naive UTC timestamps."""
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


async def find_cells(session: AsyncSession, *, source: str, ref: str) -> list[CellHit]:
    """Where an integration item was printed before (spec 10.3), newest first."""
    return [
        CellHit(
            code=code, cell=c.cell_no, state=c.state, purpose=c.purpose, updated_at=c.updated_at
        )
        for code, c in await repo.cells_by_ref(session, source=source, ref=ref)
    ]


# ---------------------------------------------------------------- the code on the back (#350)

_SWITCHABLE = ("margin",)
"""Placements whose unprinted code moves to the back (R-350-11). A ``manual`` sheet is not one of
them since 1.7.0 (fix round 1 of the sheet code panel): its code was stuck on by hand, so it
counts as present and gets an extra code on the back instead."""
_BACK_SIDE_STATES = ("pending", "confirmed")


async def confirm_back_side(
    session: AsyncSession, code: str, *, actor: str, bus: EventBus | None = None
) -> SheetDetail:
    """The person saw the code on the back and says it is printed (R-350-6).

    Only this sets ``id_printed`` of a ``back_side`` sheet: a finished job says nothing about
    smeared toner. On a sheet whose code is printed elsewhere it confirms the extra code on the
    back (``back_side_state`` ``pending`` -> ``confirmed``); such a sheet without one asked for is
    refused. A second confirmation changes nothing and is not an error.
    """
    del actor  # not logged (CodeQL treats it as sensitive); kept for the call contract
    async with write_transaction(session):
        before = await _writable(session, code)
        sheet = before.sheet
        if sheet.id_placement == "back_side":
            changed = not sheet.id_printed
            sheet.id_printed = True
        elif sheet.back_side_state in _BACK_SIDE_STATES:
            changed = sheet.back_side_state != "confirmed"
            sheet.back_side_state = "confirmed"
        else:
            raise IdPlacementMismatchError()
        await session.flush()
        detail = await _detail(session, sheet)
        await session.commit()
    if changed:
        logger.info("sheet %s: code on the back confirmed", log_value(code))
        _publish(bus, detail, [])
    return detail


@dataclass(frozen=True)
class BackSideTarget:
    """The sheet a back-side job prints onto and what the request changed on it.

    ``change``: ``switched`` (an unprinted margin sheet now has its code on the back, R-350-11),
    ``extra`` (a printed or ``manual`` sheet gets its code on the back as well;
    ``back_side_state`` is ``pending``) or ``None`` (a ``back_side`` sheet, nothing changed).
    ``previous_state`` is the ``back_side_state`` before an ``extra`` change, for
    ``undo_extra_back_side``.
    """

    sheet: Sheet
    change: Literal["switched", "extra"] | None
    previous_state: str | None = None


async def back_side_sheet_locked(
    session: AsyncSession, code: str, *, margin_in_flight: bool, actor: str
) -> BackSideTarget:
    """The sheet a back-side job prints onto, read under the caller's write lock.

    An ``active`` ``back_side`` sheet is returned as it is. An unprinted ``margin`` sheet whose
    margin ID is not in flight switches to ``back_side`` (R-350-11; the caller commits and
    publishes) and records who switched it. A ``manual`` sheet (its code was stuck on by hand)
    and a sheet whose code is printed (``margin``, ``cell``) keep their placement and get
    ``back_side_state`` ``pending``: an extra code on the back that the person confirms. Every
    other sheet (an unprinted ``cell`` sheet, an unprinted ``margin`` sheet whose margin ID is in
    flight) is refused.
    """
    sheet = await _sheet(session, code)
    if sheet.state == "discarded":
        raise SheetDiscardedError()
    if sheet.id_placement == "back_side":
        return BackSideTarget(sheet, None)
    if sheet.id_placement in _SWITCHABLE and not sheet.id_printed and not margin_in_flight:
        sheet.id_placement = "back_side"
        sheet.placement_changed_at = datetime.now(UTC)
        sheet.placement_changed_by = actor  # stored like created_by/discarded_by, never logged
        await session.flush()
        return BackSideTarget(sheet, "switched")
    if sheet.id_printed or sheet.id_placement == "manual":
        previous = sheet.back_side_state
        sheet.back_side_state = "pending"
        await session.flush()
        return BackSideTarget(sheet, "extra", previous)
    raise IdPlacementMismatchError()


async def undo_extra_back_side(
    session: AsyncSession, code: str, previous: str | None, bus: EventBus | None = None
) -> None:
    """Put ``back_side_state`` back after the extra back-side job could not be queued.

    Only a ``pending`` state is put back: a confirmation that came in meanwhile stays, and so does
    the ``pending`` of a second request whose back-side job is queued or printing (review M2).
    """
    async with write_transaction(session):
        sheet = await repo.get_by_code(session, code)
        if sheet is None or sheet.back_side_state != "pending":
            return
        if await repo.back_side_job_active(session, sheet.id):
            return
        sheet.back_side_state = previous
        await session.flush()
        detail = await _detail(session, sheet)
        await session.commit()
    _publish(bus, detail, [])


def back_side_missing(sheet: Sheet) -> bool:
    """Whether a wanted code on the back is not confirmed yet (1.7.0 acceptance, decision 2).

    A ``back_side`` sheet whose code is not confirmed, or an extra code on the back of another
    sheet that is still ``pending``. A margin sheet that never asked
    for a code on the back is complete. A discarded sheet misses nothing.
    """
    if sheet.state != "active":
        return False
    if sheet.id_placement == "back_side":
        return not sheet.id_printed
    return sheet.back_side_state == "pending"


async def publish_detail(session: AsyncSession, sheet: Sheet, bus: EventBus | None) -> None:
    """Publish ``sheet.updated`` for a committed change that touched no cell."""
    _publish(bus, await _detail(session, sheet), [])
