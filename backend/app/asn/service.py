# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN numbers: counts, free lists, the stale list, mark lost and release (1.9.0 P4, #151).

Spec 10.2 (the sets), 10.3 (stale reservations), 10.5 (reading Paperless), ADR 0082. One module for
what the numbers routes of Task 27 and the preview and job of Task 28 share, so allocation and the
typed list exist once: :func:`compute_numbers`.

**Reading Paperless, the rules that bind every caller.**

1. Paperless is read **before** any lock or transaction and never under one: a route ends the
   read transaction of its session (:func:`end_read`) first, and the writes here take the write
   lock only after the answer is in. An 80 s read must not block every sheet write.
2. The shared read (``assigned_asns``) is never wrapped in a batch deadline: it is not owned by
   the request. The request waits at most :data:`ASN_READ_WAIT_S` for it (:func:`read_range`) and
   then answers ``reading``; the read goes on and the repeat joins it or takes its cache.
3. A summary reads one range after the other, and one summary after the other (``turn``).

**What lost and release answer for each state** (the one table; ``using/asn-labels.md`` repeats it
for people and ``test_asn_numbers.STATE_TABLE`` pins it):

=========  ================================================  ====================================
state      mark lost                                         release (needs the confirmation)
=========  ================================================  ====================================
pending    409: a job is still printing it                   409: the job's settlement decides
printed    lost, after Paperless was asked about the number  released, after the same question
seen       409: Paperless has it, it is assigned for good    409, the same
lost       200, nothing changes (the repeat is safe)         409: a lost number is never reused
released   409: it is free, there is nothing to lose         200, nothing changes (safe)
=========  ================================================  ====================================

Only ``printed`` changes, by a conditional update under the write lock (``WHERE state =
'printed'``): of two requests at once on one number exactly one wins, and a number that a new job
took after a release is ``pending`` and refuses a repeated release. A ``printed`` number that
Paperless already holds is closed as ``seen`` and refused, so a label that was scanned is never
freed. The same action twice answers ``changed: false`` and audits nothing the second time. A
wrong state is the fixed 409 ``asn_number_state_conflict`` (the state is its ``error_detail``).
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, Literal, NamedTuple
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    and_,
    delete,
    distinct,
    func,
    literal,
    not_,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.asn import ranges
from app.asn.audit import audit
from app.asn.errors import AsnApiError
from app.asn.numbers import (
    PickMode,
    SeriesExhaustedError,
    pick_continue,
    pick_fill_gaps,
    top_taken,
)
from app.asn.text import head as label_head
from app.integrations.paperless.client import (
    ASSIGNED_CAP,
    UNWRITABLE_PREFIX,
    LookupGateBusyError,
    PaperlessClient,
    PaperlessUnavailableError,
    PrefixReading,
    TooManyDocumentsError,
    TooManyRangesError,
    prefix_is_usable,
)
from app.models.asn import ASN_HELD_STATES, AsnPrefixConfirmation, AsnReservation, AsnSeries
from app.models.sheet import Sheet, SheetCell
from app.repositories.write_lock import write_transaction
from app.schemas.asn import (
    AsnLastKnown,
    AsnNumbers,
    AsnReading,
    FreeNumbers,
    MismatchKind,
    NumberChange,
    NumberCounts,
    NumberRun,
    PrefixCheck,
    PrefixState,
    SeriesSummary,
    StaleNumber,
)

if TYPE_CHECKING:
    from app.asn.connections import PaperlessConnections

#: The longest a request waits for the shared read of a range before it answers ``reading``. One
#: named constant: below the time a proxy waits, far below the time a big archive takes (80 s).
ASN_READ_WAIT_S: Final = 20.0
#: The most stale numbers one answer lists (the reported ones, then the oldest); the total is
#: always given.
STALE_LIST_MAX: Final = 1000
#: The most lost numbers one answer lists (the lowest first); ``counts.lost`` is the total.
LOST_LIST_MAX: Final = 1000
#: Numbers per ``IN`` list of the bookkeeping write (SQLite allows 32766 variables).
_CHUNK: Final = 500
#: The most numbers the job's callback checks: the most a preview lists (``count`` is at most 1000).
HELD_READ_MAX: Final = 1000
#: The longest the prefix check waits for Paperless once it holds a lookup-gate slot: below the
#: time a proxy waits and below the timeout a connection may be given (up to 300 s). A Paperless
#: that hangs answers the fixed text.
PREFIX_READ_DEADLINE_S: Final = 20.0
#: The longest the prefix check waits for a lookup-gate slot, apart from the read deadline: the
#: hub being busy is not "Paperless did not answer" (``asn_busy``, Paperless was not asked). With
#: :data:`PREFIX_READ_DEADLINE_S` the whole answer takes 30 s at most, half of a usual proxy
#: timeout (60 s).
PREFIX_GATE_WAIT_S: Final = 10.0

Action = Literal["lost", "release"]
_TARGET: Final[Mapping[Action, Literal["lost", "released"]]] = {
    "lost": "lost",
    "release": "released",
}
_AUDIT_WORDS: Final[Mapping[Action, str]] = {
    "lost": "number marked lost",
    "release": "number released",
}


# ------------------------------------------------------------------------------ the numbers
@dataclass(frozen=True, slots=True)
class ComputedNumbers:
    """The numbers a job or a preview would take, and how to show them.

    ``runs`` holds the numbers that lie in gaps below the highest taken number as runs, and the
    open tail (``open_from``) when the list reaches the part above it. ``head`` and ``padding``
    let the frontend write the numbers in the user's language; no sentence is built here.
    """

    numbers: list[int]
    runs: ranges.NumberRuns
    head: str
    padding: int
    ends_at: int | None
    highest: int | None = None  # the highest number held or assigned in the range; None: none


def highest_taken(rng: tuple[int, int], taken: Iterable[int]) -> int | None:
    """The highest number of ``taken`` inside the range, or ``None`` when none lies in it."""
    top = top_taken(taken, rng)
    return top if top >= rng[0] else None


def compute_numbers(
    *,
    mode: PickMode,
    series: AsnSeries,
    prefix: str,
    count: int,
    held: frozenset[int],
    assigned: frozenset[int] | None = None,
    highest_assigned: int | None = None,
) -> ComputedNumbers:
    """The ``count`` numbers of ``mode`` for ``series``, exactly, or ``SeriesExhaustedError``.

    ``fill_gaps`` needs the assigned set of the series' range (``assigned``), ``continue`` needs
    only the highest assigned number inside it (``highest_assigned``, ``None`` when there is
    none): the caller read exactly that from Paperless, **outside every lock**, and passes it in.
    Nothing here reads Paperless or the database. It needs ``held``, the held numbers of the
    **whole range** (``held_by_state``), so it is the **preview's** function. The job never calls
    it, least of all under the write lock: the job checks the list the person saw with
    :func:`held_for_job`, which reads only the previewed numbers and the highest held one
    (review 28a, M8 and G6; re-review, M6).
    """
    rng = (series.range_from, series.range_to)
    if mode == "fill_gaps":
        if assigned is None:
            raise TypeError("fill_gaps needs the assigned set of the series' range")
        numbers = pick_fill_gaps(assigned, held, rng, count)
        top = top_taken(assigned | held, rng)
    elif mode == "continue":
        if assigned is not None:
            raise TypeError("continue needs only the highest assigned number, not the whole set")
        numbers = pick_continue(highest_assigned, held, rng, count)
        top = top_taken(held | ({highest_assigned} if highest_assigned is not None else set()), rng)
    else:
        raise ValueError(f"unknown mode {mode!r}")
    tail = top + 1  # everything from here to the end of the range is free
    reaches_tail = any(n >= tail for n in numbers)
    runs = ranges.number_runs(
        (n for n in numbers if n < tail), open_from=tail if reaches_tail else None
    )
    return ComputedNumbers(
        numbers=numbers,
        runs=runs,
        head=label_head(prefix, series.marker),
        padding=series.padding,
        ends_at=numbers[-1] if numbers else None,
        highest=top if top >= rng[0] else None,
    )


@dataclass(frozen=True, slots=True)
class SetCounts:
    """How many numbers of a range are in each set; ``None`` where the set was not read."""

    assigned: int | None
    printed: int
    lost: int
    free: int | None
    gaps: int | None = None  # the free numbers below the highest taken one; None with ``free``


@dataclass(frozen=True, slots=True)
class SetMembers:
    """The numbers of the disjoint sets of :func:`count_sets`; ``taken`` is ``None`` when the
    assigned set was not read."""

    taken: frozenset[int] | None
    lost: frozenset[int]
    printed: frozenset[int]


def set_members(
    rng: tuple[int, int],
    assigned: frozenset[int] | None,
    by_state: Mapping[str, frozenset[int]],
) -> SetMembers:
    """Which numbers are in which set: the precedence of :func:`count_sets`, as sets."""
    low, high = rng
    seen = by_state.get("seen", frozenset())
    lost = by_state.get("lost", frozenset())
    printed = by_state.get("pending", frozenset()) | by_state.get("printed", frozenset())
    if assigned is None:
        return SetMembers(None, lost, printed - lost)
    taken = frozenset(n for n in assigned if low <= n <= high) | seen
    return SetMembers(taken, lost - taken, printed - taken - lost)


def count_sets(
    rng: tuple[int, int],
    assigned: frozenset[int] | None,
    by_state: Mapping[str, frozenset[int]],
) -> SetCounts:
    """The four sets of a range, disjoint, in this order of precedence.

    1. assigned: what Paperless holds in the range, and the ``seen`` numbers (their documents may
       be deleted later, the number stays taken);
    2. lost: a lost number, unless Paperless has it (then it is assigned);
    3. printed: ``pending`` and ``printed`` rows, held and never free, unless assigned or lost;
    4. free: the rest.

    Without ``assigned`` (``continue`` reads only the highest number) the assigned and free
    counts are not known and stay ``None``.
    """
    low, high = rng
    members = set_members(rng, assigned, by_state)
    if members.taken is None:
        return SetCounts(None, len(members.printed), len(members.lost), None)
    free = (high - low + 1) - len(members.taken) - len(members.lost) - len(members.printed)
    top = top_taken(members.taken | members.lost | members.printed, rng)
    return SetCounts(
        len(members.taken),
        len(members.printed),
        len(members.lost),
        free,
        gaps=free - (high - top),  # what is free above the highest taken number is the open tail
    )


# --------------------------------------------------------------------------- the database
async def end_read(session: AsyncSession) -> None:
    """End the read transaction a route's authentication and lookups left on its session.

    Called before every Paperless read: a pooled connection must not wait while Paperless
    answers, and a read snapshot that later asks for the write lock can fail (ADR 0069).
    """
    if session.in_transaction():
        await session.commit()


async def held_by_state(
    session: AsyncSession, connection_id: str, rng: tuple[int, int]
) -> dict[str, frozenset[int]]:
    """The held numbers of a connection inside a range, by state (``released`` is not held)."""
    low, high = rng
    result = await session.execute(
        select(col(AsnReservation.number), col(AsnReservation.state)).where(
            col(AsnReservation.connection_id) == connection_id,
            col(AsnReservation.state).in_(ASN_HELD_STATES),
            col(AsnReservation.number).between(low, high),
        )
    )
    grouped: dict[str, set[int]] = {state: set() for state in ASN_HELD_STATES}
    for number, state in result.all():
        grouped[state].add(number)
    return {state: frozenset(numbers) for state, numbers in grouped.items()}


@dataclass(frozen=True, slots=True)
class HeldForJob:
    """What the job's callback needs of the hub's held numbers: which of the previewed numbers are
    held now, and the highest held number of the range (``None``: none is held)."""

    among: frozenset[int]
    highest: int | None


async def held_for_job(
    session: AsyncSession,
    connection_id: str,
    rng: tuple[int, int],
    previewed: Collection[int],
) -> HeldForJob:
    """The held numbers the job's callback checks, read in a bounded way (review 28a, M8, G6).

    The callback runs under the global sheet write lock, so it never reads the held numbers of a
    range (up to 100,000 rows) as :func:`held_by_state` does. It asks which of the ``previewed``
    numbers (at most :data:`HELD_READ_MAX`, in ``IN`` lists of :data:`_CHUNK`) are held, and for the
    highest held number of the range, one ``max`` (``continue`` needs only that: everything above
    it and above the highest assigned number is free). The statements are
    ``ceil(len(previewed) / 500) + 1``, whatever the size of the range or of what is held.

    Held is ``pending``, ``printed``, ``seen`` and ``lost`` (``ASN_HELD_STATES``); ``released``
    is not.
    """
    ordered = sorted(set(previewed))
    if len(ordered) > HELD_READ_MAX:
        raise ValueError(f"a job checks at most {HELD_READ_MAX} previewed numbers")
    held_here = (
        col(AsnReservation.connection_id) == connection_id,
        col(AsnReservation.state).in_(ASN_HELD_STATES),
    )
    among: set[int] = set()
    for start in range(0, len(ordered), _CHUNK):
        found = await session.execute(
            select(col(AsnReservation.number)).where(
                *held_here, col(AsnReservation.number).in_(ordered[start : start + _CHUNK])
            )
        )
        among.update(found.scalars().all())
    top = await session.execute(
        select(func.max(col(AsnReservation.number))).where(
            *held_here, col(AsnReservation.number).between(*rng)
        )
    )
    return HeldForJob(frozenset(among), top.scalar_one())


async def printed_sheet_count(
    session: AsyncSession, connection_id: str, rng: tuple[int, int]
) -> int:
    """On how many sheets the ``pending`` and ``printed`` numbers are: the distinct sheet codes.

    Counted in SQL (``COUNT(DISTINCT sheet_code)``), so it costs one number and not one row per
    printed number, also in ``continue`` mode where it runs on every request. It equals the count
    of the numbers in ``counts.printed`` once ``reconcile_seen`` ran (a ``printed`` row that
    Paperless holds is ``seen`` by then); it differs only for a ``pending`` row of a number that
    Paperless already holds, which is a job still printing.

    A purged sheet still counts, because its code stays on the number and its labels may still
    exist; a number whose row names no sheet counts for none (it is in ``counts.printed`` all the
    same). One sheet is one code, so a sheet that was printed twice under the same code is one.
    """
    result = await session.execute(
        select(func.count(distinct(col(AsnReservation.sheet_code)))).where(
            col(AsnReservation.connection_id) == connection_id,
            col(AsnReservation.state).in_(("pending", "printed")),
            col(AsnReservation.number).between(*rng),
        )
    )
    return int(result.scalar_one())


async def reconcile_seen(
    session: AsyncSession, connection_id: str, assigned: frozenset[int]
) -> int:
    """Close the ``printed`` numbers that Paperless now holds as ``seen``; how many were closed.

    The one place of the transition ``printed`` -> ``seen``: every read of the assigned set (the
    numbers route, the series summary, and Task 28's preview and job) calls it with the set it
    read. An idempotent bookkeeping write: only a ``printed`` row of this connection changes, a
    ``seen`` row is never touched again, nothing else ever moves (a ``pending`` number is a
    running job's, a ``lost`` one stays lost). It writes only when there is something to close,
    so the usual read takes no write lock. ``seen`` counts as assigned and held: it is never
    free, also when its document is deleted in Paperless later.
    """
    if not assigned:
        return 0
    result = await session.execute(
        select(col(AsnReservation.number)).where(
            col(AsnReservation.connection_id) == connection_id,
            col(AsnReservation.state) == "printed",
            col(AsnReservation.number).between(min(assigned), max(assigned)),
        )
    )
    hits = sorted(set(result.scalars().all()) & assigned)
    if not hits:
        return 0
    now = datetime.now(UTC)
    closed = 0
    async with write_transaction(session):
        for start in range(0, len(hits), _CHUNK):
            done = await session.execute(
                update(AsnReservation)
                .where(
                    col(AsnReservation.connection_id) == connection_id,
                    col(AsnReservation.state) == "printed",  # a row that moved on is left alone
                    col(AsnReservation.number).in_(hits[start : start + _CHUNK]),
                )
                .values(state="seen", state_changed_at=now)
                .returning(col(AsnReservation.number))
            )
            closed += len(done.all())
        await session.commit()
    return closed


async def stale_numbers(
    session: AsyncSession,
    connection_id: str,
    rng: tuple[int, int],
    days: int,
    *,
    now: datetime | None = None,
) -> tuple[list[StaleNumber], int]:
    """The printed numbers the person should look at, and how many there are: the reported ones
    first, then the oldest first.

    Two kinds, told apart by the typed ``reason``:

    * ``not_scanned``: recorded as printed ``days`` days ago and not seen in Paperless since;
    * ``reported_not_printed``: listed at once, without waiting for ``days``, because the cell of
      the number is no longer held by the job that printed it (a person resolved the page's cells
      as "not printed", which frees the cell and, by design, never the number: their word is no
      proof). Without this the person who just had a printer jam would wait weeks, or call the
      release route directly. It is derived from the cell rows, nothing is stored: the sheet
      exists, and no cell of the sheet's address belongs to the reservation's job. A purged sheet
      (its cells went with it) and a number without a sheet are ``not_scanned``; a discarded sheet
      keeps its cells, so it follows them.

    A row of the number says where its label is (``sheet_code`` and ``cell_no``), also after the
    sheet was purged. At most :data:`STALE_LIST_MAX` are listed; the total counts all of them.
    """
    low, high = rng
    now = now or datetime.now(UTC)
    reported = _reported_not_printed()
    where = (
        col(AsnReservation.connection_id) == connection_id,
        col(AsnReservation.state) == "printed",
        col(AsnReservation.number).between(low, high),
        or_(col(AsnReservation.state_changed_at) <= now - timedelta(days=days), reported),
    )
    total = (
        await session.execute(select(func.count()).select_from(AsnReservation).where(*where))
    ).scalar_one()
    found = (
        await session.execute(
            select(AsnReservation, reported.label("reported"))
            .where(*where)
            # the reported ones first: they are recent, and the oldest-first cap would cut them off
            .order_by(
                reported.desc(), col(AsnReservation.state_changed_at), col(AsnReservation.number)
            )
            .limit(STALE_LIST_MAX)
        )
    ).all()
    return [
        StaleNumber(
            number=row.number,
            sheet_code=row.sheet_code,
            cell=row.cell_no,
            days=(now - _utc(row.state_changed_at)).days,
            printed_at=_utc(row.state_changed_at),
            reason="reported_not_printed" if is_reported else "not_scanned",
        )
        for row, is_reported in found
    ], int(total)


def _reported_not_printed() -> ColumnElement[bool]:
    """The SQL test of ``reported_not_printed`` (see :func:`stale_numbers`): the reservation names
    a sheet that still exists, a cell and a job, and no cell at that address is the job's."""
    cell_of_job = (
        select(literal(1))
        .select_from(SheetCell)
        .where(
            col(SheetCell.sheet_id) == col(AsnReservation.sheet_id),
            col(SheetCell.cell_no) == col(AsnReservation.cell_no),
            col(SheetCell.job_id) == col(AsnReservation.job_id),
        )
        .exists()
    )
    sheet_there = (
        select(literal(1))
        .select_from(Sheet)
        .where(col(Sheet.id) == col(AsnReservation.sheet_id))
        .exists()
    )
    return and_(
        col(AsnReservation.sheet_id).is_not(None),
        col(AsnReservation.cell_no).is_not(None),
        col(AsnReservation.job_id).is_not(None),
        sheet_there,
        not_(cell_of_job),
    )


def _utc(moment: datetime) -> datetime:
    """SQLite returns the stored UTC time without its zone."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


async def series_of(
    session: AsyncSession, connections: PaperlessConnections, connection_id: str, series_id: UUID
) -> AsnSeries:
    """The series of a connection; a refusal names the connection or the series as not found."""
    connections.require(connection_id)
    row = await session.get(AsnSeries, series_id)
    if row is None or row.connection_id != connection_id:
        raise AsnApiError("asn_series_not_found")
    return row


# ------------------------------------------------------------------------ reading Paperless
@contextmanager
def paperless_errors() -> Iterator[None]:
    """Answer what a read of Paperless can raise with the fixed codes of the ASN API.

    A Paperless that did not answer is ``integration_lookup_failed`` (502, a fixed text: nothing
    of the upstream, no address, no token), a range over the cap is ``asn_too_many_documents``
    (422), and a hub that is busy reading other ranges is ``asn_busy`` (409, not "did not answer").
    A connection that is not configured never gets this far: ``connections.client`` refuses it as
    ``integration_not_configured`` (503) before anything is read.
    """
    try:
        yield
    except PaperlessUnavailableError:
        raise AsnApiError("integration_lookup_failed") from None
    except TooManyDocumentsError:
        raise AsnApiError("asn_too_many_documents") from None
    except (TooManyRangesError, LookupGateBusyError):
        raise AsnApiError("asn_busy") from None


async def read_range(
    client: PaperlessClient,
    rng: tuple[int, int],
    *,
    wait: float | None = None,
    turn: asyncio.Lock | None = None,
    fresh: bool = False,
    fallback: bool = False,
) -> frozenset[int] | None:
    """The assigned numbers of a range, or ``None`` when the shared read still runs after ``wait``.

    ``fresh`` is the preview of a stale answer: never the cache, only a read that began after the
    call (``PaperlessClient.assigned_asns``). ``fallback`` is the job's way when its numbers are
    too wide to check one by one: it joins a running read, or uses a finished one that ended at
    most ``FALLBACK_ENDED_MAX_AGE_S`` and began at most ``FALLBACK_STARTED_MAX_AGE_S`` ago, so that
    a repeated request finds the read its first request started and leads forward when the read
    takes longer than ``wait``.

    ``wait`` defaults to :data:`ASN_READ_WAIT_S`. The wait is the request's, not the read's: a
    request that gives up (the wait ran out, the browser tab was closed) does not stop the read,
    which fills the cache for the repeat. Never inside a batch deadline. With a ``turn`` the call
    first waits for its turn (one read at a time across callers), and that wait counts as well.

    The ``turn`` is held only while this call awaits its read. When the wait runs out the lock is
    let go although the shared read goes on in the client, so a later caller may start another
    range read while it still runs: "one at a time" holds per request chain, and the overlap is
    bounded by the client's 16-range cap and the gate (review M3 of Task 27; keeping the turn
    until the shared read ends would need a done callback in the client).
    """
    limit = ASN_READ_WAIT_S if wait is None else wait
    timer = asyncio.timeout(max(0.0, limit))
    try:
        async with timer:
            if turn is None:
                return await _assigned(client, rng, fresh=fresh, fallback=fallback)
            async with turn:
                return await _assigned(client, rng, fresh=fresh, fallback=fallback)
    except TimeoutError:
        if timer.expired():
            return None
        raise


async def continue_highest(client: PaperlessClient, rng: tuple[int, int]) -> int | None:
    """The highest assigned number ``continue`` goes on from, for the preview and the job alike.

    The highest row inside the range (one descending row, so it works over the cap), and, when
    the instance's own next number lies inside the range, the number below it: ``next_asn`` is
    the cross-check (it ignores trashed documents, so it is never the first word: 10.8, open).
    Never below the highest row; ``None`` when no document of the range has a number and the
    next number says nothing.
    """
    highest = await client.highest_asn(within=rng)
    following = await client.next_asn()
    if rng[0] < following <= rng[1] and (highest is None or following - 1 > highest):
        return following - 1
    return highest


async def _assigned(
    client: PaperlessClient,
    rng: tuple[int, int],
    *,
    fresh: bool = False,
    fallback: bool = False,
) -> frozenset[int]:
    """The one place the hub reads the assigned numbers of a range."""
    # Extension point, spec 10.8 (an open operator decision): a document in the Paperless trash
    # keeps its ASN, but neither this read nor ``highest_asn`` (in ``numbers_of_series``) returns
    # it. When the operator picks option A (read the trash too), its numbers join the set here and
    # the highest there, and a follow-up task adds the trash read and its tests. Nothing is built
    # until then, not even a switch.
    return await client.assigned_asns(within=rng, cap=ASSIGNED_CAP, fresh=fresh, fallback=fallback)


# ------------------------------------------------------------------------------ the numbers
async def numbers_of_series(
    session: AsyncSession,
    connections: PaperlessConnections,
    connection_id: str,
    series_id: UUID,
    *,
    mode: PickMode,
    count: int,
) -> AsnNumbers | AsnReading:
    """The counts, the free list of ``mode`` and the stale list of one series.

    ``fill_gaps`` reads the assigned set of the series' range, closes the printed numbers found
    there as ``seen`` and counts everything. ``continue`` reads only the highest row, so it works
    over the cap and at any archive size; it compares nothing, and says so (``reconciled``): its
    ``stale`` list and ``stale_total`` are ``None``, never a list that may be out of date (read
    the list with ``fill_gaps``). While the shared read of a big archive still runs the answer is
    ``AsnReading``.
    """
    series = await series_of(session, connections, connection_id, series_id)
    rng = (series.range_from, series.range_to)
    prefix = connections.prefix(connection_id)
    days = connections.stale_days(connection_id)
    client = connections.client(connection_id)
    await end_read(session)
    assigned: frozenset[int] | None = None
    highest: int | None = None
    started = datetime.now(UTC)  # when the read of the assigned numbers begins (`checked_at`)
    with paperless_errors():
        try:
            if mode == "fill_gaps":
                assigned = await read_range(client, rng)
                if assigned is None:
                    return AsnReading()
            else:
                highest = await continue_highest(client, rng)  # as the preview and the job
        except PaperlessUnavailableError:
            # The one place the memory of the last complete read is asked (display only, see
            # ``app.asn.last_known``): the page shows what it saw last, marked with its time.
            # `continue` reads one row and compares nothing, so it has no memory to show.
            known = (
                connections.last_known.recall(connection_id, series.id, client=client, rng=rng)
                if mode == "fill_gaps"
                else None
            )
            if known is None:
                raise AsnApiError("integration_lookup_failed", extra={"last_known": None}) from None
            shown = await _numbers_answer(
                session,
                series=series,
                connection_id=connection_id,
                prefix=prefix,
                days=days,
                mode=mode,
                count=count,
                assigned=known.assigned,
                highest=None,
                reconcile=False,  # the page writes nothing on the word of a memory
                checked_at=known.read_at,
            )
            last_known = AsnLastKnown(read_at=known.read_at, numbers=shown)
            raise AsnApiError(
                "integration_lookup_failed",
                extra={"last_known": last_known.model_dump(mode="json")},
            ) from None
    if assigned is not None:
        connections.last_known.remember(
            connection_id,
            series.id,
            client=client,
            rng=rng,
            assigned=assigned,
            read_at=started,
        )
    # Paperless was read; from here on only the hub's own database.
    return await _numbers_answer(
        session,
        series=series,
        connection_id=connection_id,
        prefix=prefix,
        days=days,
        mode=mode,
        count=count,
        assigned=assigned,
        highest=highest,
        reconcile=True,
        checked_at=started if assigned is not None else None,
    )


async def _numbers_answer(
    session: AsyncSession,
    *,
    series: AsnSeries,
    connection_id: str,
    prefix: str,
    days: int,
    mode: PickMode,
    count: int,
    assigned: frozenset[int] | None,
    highest: int | None,
    reconcile: bool,
    checked_at: datetime | None,
) -> AsnNumbers:
    """The answer of :func:`numbers_of_series` from the assigned numbers of Paperless (what was
    just read, or what was last read) and from the hub's own database, which is read **now**
    either way: what the hub holds changes in the hub (a job reserves, a person marks a number
    lost), and a number it holds is never shown as free. ``reconcile`` closes the printed numbers
    found in ``assigned`` as ``seen``: only a live read may write.
    """
    rng = (series.range_from, series.range_to)
    if assigned is not None and reconcile:
        await reconcile_seen(session, connection_id, assigned)
    by_state = await held_by_state(session, connection_id, rng)
    held = frozenset().union(*by_state.values())
    exhausted = False
    try:
        picked = compute_numbers(
            mode=mode,
            series=series,
            prefix=prefix,
            count=count,
            held=held,
            assigned=assigned,
            highest_assigned=highest,
        )
    except SeriesExhaustedError as short:
        # The overview lists what there is; only "nothing at all" is exhausted.
        exhausted = short.available == 0
        picked = compute_numbers(
            mode=mode,
            series=series,
            prefix=prefix,
            count=short.available,
            held=held,
            assigned=assigned,
            highest_assigned=highest,
        )
    # Only a reconciled read has a list that can be trusted: `continue` closes nothing, so a stale
    # row may be a number that was scanned long ago. It gets no list instead of a wrong one.
    stale: list[StaleNumber] | None = None
    stale_total: int | None = None
    if assigned is not None:
        stale, stale_total = await stale_numbers(session, connection_id, rng, days)
    counts = count_sets(rng, assigned, by_state)
    members = set_members(rng, assigned, by_state)
    return AsnNumbers(
        mode=mode,
        reconciled=assigned is not None,
        exhausted=exhausted,
        counts=NumberCounts(
            assigned=counts.assigned,
            printed=counts.printed,
            lost=counts.lost,
            free=counts.free,
            gaps=counts.gaps,
            printed_sheets=await printed_sheet_count(session, connection_id, rng),
        ),
        highest=picked.highest,
        lost_numbers=sorted(members.lost)[:LOST_LIST_MAX],
        free=FreeNumbers(
            runs=[NumberRun(first=r.first, last=r.last) for r in picked.runs.runs],
            open_from=picked.runs.open_from,
        ),
        head=picked.head,
        padding=picked.padding,
        stale=stale,
        stale_total=stale_total,
        stale_days=days,
        checked_at=checked_at,
    )


def _reading(series_id: UUID) -> SeriesSummary:
    return SeriesSummary(
        series_id=series_id,
        state="reading",
        next_free=None,
        exhausted=None,  # a series nobody has read says nothing: never "not exhausted"
        continue_exhausted=None,
        free_count=None,
        gaps=None,
        highest=None,
    )


async def summary_of_connection(
    session: AsyncSession,
    connections: PaperlessConnections,
    connection_id: str,
    turn: asyncio.Lock,
) -> list[SeriesSummary]:
    """One typed row per series of a connection, by range start, for the series picker.

    One range read per series, **one after the other** (``turn`` is shared by the whole app, so
    two summaries of two connections do not read at once either: every read takes a gate slot per
    request, and parallel reads would keep all of them busy). The whole summary waits at most
    :data:`ASN_READ_WAIT_S`; the series it did not reach are ``reading`` and the repeat goes on
    (the ranges already read are cached). Each read closes the printed numbers found there.

    Once the wait ran out (or a read is refused for waiting too long) the series after it are
    ``reading`` without a read having been started for them: with several big series the repeat
    advances one range at a time. The ``turn`` lock is held only while this request awaits its
    read; when the wait runs out the lock is let go and the shared read goes on in the client, so
    the next summary may start another range read while that one still runs. "One range after
    the other" therefore holds per request chain, not for reads that outlive their request; the
    16-range cap of the client and the gate bound the overlap.

    Every pass of the loop ends the read transaction first: the bookkeeping of the pass before
    (``held_by_state``) began one, and no Paperless read may wait inside a transaction.
    """
    connections.require(connection_id)
    found = await session.execute(
        select(AsnSeries)
        .where(col(AsnSeries.connection_id) == connection_id)
        .order_by(col(AsnSeries.range_from), col(AsnSeries.id))
    )
    all_series = list(found.scalars().all())
    if not all_series:
        return []
    client = connections.client(connection_id)
    await end_read(session)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + ASN_READ_WAIT_S
    rows: list[SeriesSummary] = []
    waiting = False
    with paperless_errors():
        for series in all_series:
            rng = (series.range_from, series.range_to)
            assigned: frozenset[int] | None = None
            await end_read(session)  # the pass before left a read transaction (and a connection)
            started = datetime.now(UTC)  # when this range's read begins
            if not waiting:
                assigned = await read_range(client, rng, wait=deadline - loop.time(), turn=turn)
            if assigned is None:
                waiting = True  # the series after it are not started: the repeat goes on
                rows.append(_reading(series.id))
                continue
            connections.last_known.remember(  # a read of the range the numbers page may show later
                connection_id,
                series.id,
                client=client,
                rng=rng,
                assigned=assigned,
                read_at=started,
            )
            await reconcile_seen(session, connection_id, assigned)
            by_state = await held_by_state(session, connection_id, rng)
            held = frozenset().union(*by_state.values())
            counts = count_sets(rng, assigned, by_state)
            rows.append(
                SeriesSummary(
                    series_id=series.id,
                    state="ready",
                    next_free=_first(series, "fill_gaps", held, assigned),
                    exhausted=counts.free == 0,
                    continue_exhausted=_first(series, "continue", held, assigned) is None,
                    free_count=counts.free,
                    gaps=counts.gaps,
                    highest=highest_taken(rng, assigned | held),
                )
            )
    return rows


def _first(
    series: AsnSeries, mode: PickMode, held: frozenset[int], assigned: frozenset[int]
) -> int | None:
    """The first number ``mode`` would take, or ``None`` when that mode has none."""
    try:
        got = compute_numbers(
            mode=mode,
            series=series,
            prefix="X",  # the text is not used here
            count=1,
            held=held,
            assigned=assigned if mode == "fill_gaps" else None,
            highest_assigned=max(assigned, default=None) if mode == "continue" else None,
        )
    except SeriesExhaustedError:
        return None
    return got.numbers[0]


# ----------------------------------------------------------------------- lost and release
class _Stored(NamedTuple):
    """What the table holds of a number: its state and where its label is."""

    state: str
    sheet_code: str | None
    cell: int | None


async def _row_of(session: AsyncSession, connection_id: str, number: int) -> _Stored | None:
    """The stored row of a number, read from the table (not from an object of the session)."""
    result = await session.execute(
        select(
            col(AsnReservation.state),
            col(AsnReservation.sheet_code),
            col(AsnReservation.cell_no),
        ).where(
            col(AsnReservation.connection_id) == connection_id,
            col(AsnReservation.number) == number,
        )
    )
    row = result.one_or_none()
    return None if row is None else _Stored(row[0], row[1], row[2])


def _conflict(state: str) -> AsnApiError:
    return AsnApiError("asn_number_state_conflict", extra={"state": state})


async def change_number(
    session: AsyncSession,
    connections: PaperlessConnections,
    connection_id: str,
    number: int,
    action: Action,
    *,
    confirmed: bool,
    actor: str,
) -> NumberChange:
    """Mark a printed number lost, or release it after the confirmation (the table above).

    Order: the confirmation is checked first, before anything is read or written. A ``printed``
    number is then checked against Paperless (exactly that number, never cached) **outside the
    write lock and every transaction**: when Paperless holds it, it is closed as ``seen`` and the
    action is refused; when Paperless cannot be asked, nothing changes (502). Only then the write
    lock is taken and the one conditional update runs; a number that moved in the meantime is
    answered from its new state (the same action: safe, anything else: the fixed 409).

    **The answer of Paperless is not a guard that outlives this call.** Between the question and
    the conditional update lies the wait for the write lock (up to the SQLite busy timeout behind
    sheet writes), and the update does not ask Paperless a second time. A document scanned in
    that window leaves a number ``lost`` (harmless: lost counts as assigned) or ``released`` that
    Paperless now holds: free in the hub, taken there. The window is milliseconds in practice,
    and the one guard that matters is outside it: the job of Task 28 asks ``taken_among`` for its
    own numbers before anything is printed and must never rely on a release having asked
    Paperless. So the rule "a number that may be on a label is freed only by the confirmed
    release" holds, and a number Paperless holds is never printed again.

    The answer names the sheet and the cell of the number (kept when the sheet was purged), so
    that a page can say where the label is without asking again.
    """
    if action == "release" and not confirmed:
        raise AsnApiError("asn_release_needs_confirmation")
    connections.require(connection_id)
    target = _TARGET[action]
    stored = await _row_of(session, connection_id, number)
    if stored is None:
        raise AsnApiError("asn_number_not_found")
    if stored.state == target:
        return NumberChange(
            number=number,
            state=target,
            changed=False,
            sheet_code=stored.sheet_code,
            cell=stored.cell,
        )
    if stored.state != "printed":
        raise _conflict(stored.state)
    client = connections.client(connection_id)
    await end_read(session)
    with paperless_errors():
        # Spec 10.8 (open operator decision): `taken_among` does not see a document in the
        # Paperless trash either, though it still holds its ASN. A number whose document is
        # trashed looks free here, and release is the action where that bites hardest: the number
        # is freed and the next scan of its old label fails. When the operator picks option A, the
        # trash read joins here, in `_assigned` and in `highest_asn`. Nothing is built until then.
        taken = await client.taken_among([number])
    if number in taken:
        await reconcile_seen(session, connection_id, frozenset({number}))
        after = await _row_of(session, connection_id, number)
        raise _conflict(after.state if after is not None else "seen")
    values: dict[str, object] = {"state": target, "state_changed_at": datetime.now(UTC)}
    if action == "release":
        values["released_confirmed"] = True
    async with write_transaction(session):
        done = await session.execute(
            update(AsnReservation)
            .where(
                col(AsnReservation.connection_id) == connection_id,
                col(AsnReservation.number) == number,
                col(AsnReservation.state) == "printed",
            )
            .values(**values)
            .returning(
                col(AsnReservation.series_id),
                col(AsnReservation.sheet_code),
                col(AsnReservation.cell_no),
            )
        )
        changed = done.one_or_none()
        if changed is not None:
            await session.commit()
        else:  # it moved since it was read: look, then end the transaction without a write
            stored = await _row_of(session, connection_id, number)
            await session.rollback()
    if changed is None:
        if stored is None:
            raise AsnApiError("asn_number_not_found")
        if stored.state != target:
            raise _conflict(stored.state)
        return NumberChange(
            number=number,
            state=target,
            changed=False,
            sheet_code=stored.sheet_code,
            cell=stored.cell,
        )
    series_id, sheet_code, cell = changed
    audit(
        _AUDIT_WORDS[action], actor=actor, connection=connection_id, series=series_id, number=number
    )
    return NumberChange(number=number, state=target, changed=True, sheet_code=sheet_code, cell=cell)


# ------------------------------------------------------------------------------ the prefix check
async def _expected_prefix(client: PaperlessClient) -> str | PrefixReading | None:
    """What Paperless expects: a text, :data:`UNWRITABLE_PREFIX`, or ``None`` (not readable).

    The wait for a lookup-gate slot (:data:`PREFIX_GATE_WAIT_S`, then ``asn_busy``) and the read
    (:data:`PREFIX_READ_DEADLINE_S`, then the fixed 502 text) are bounded apart, by the client.
    The client bounds the text already (printable ASCII, at most 32 characters); it is foreign
    text, so the bound is applied again here, whatever the client returns: a text that fails it
    is :data:`UNWRITABLE_PREFIX`, not "not readable". The text is data: it is never logged and
    never put in an error.
    """
    with paperless_errors():
        value = await client.barcode_prefix(
            gate_wait=PREFIX_GATE_WAIT_S, read_within=PREFIX_READ_DEADLINE_S
        )
    if isinstance(value, str):
        return value if prefix_is_usable(value) else UNWRITABLE_PREFIX
    return UNWRITABLE_PREFIX if value is UNWRITABLE_PREFIX else None


async def _stored_confirmation(session: AsyncSession, connection_id: str) -> tuple[str, str] | None:
    """The (prefix, address key) of the confirmation recorded for the connection, if any."""
    row = (
        await session.execute(
            select(col(AsnPrefixConfirmation.prefix), col(AsnPrefixConfirmation.address_key)).where(
                col(AsnPrefixConfirmation.connection_id) == connection_id
            )
        )
    ).first()
    return None if row is None else (row[0], row[1])


async def _forget_confirmation(
    session: AsyncSession, connection_id: str, *, keep: tuple[str, str] | None
) -> None:
    """Delete the connection's confirmation, except one of exactly the pair ``keep``.

    A short write transaction after the Paperless read, outside it (the read holds no lock).
    Idempotent: a row that is gone already is no error. A failed write is not swallowed: a
    confirmation that could not be deleted must not be honoured later.
    """
    async with write_transaction(session):
        statement = delete(AsnPrefixConfirmation).where(
            col(AsnPrefixConfirmation.connection_id) == connection_id
        )
        if keep is not None:
            statement = statement.where(
                or_(
                    col(AsnPrefixConfirmation.prefix) != keep[0],
                    col(AsnPrefixConfirmation.address_key) != keep[1],
                )
            )
        await session.execute(statement)
        await session.commit()


def _state_of(
    prefix: str, expected: str | PrefixReading | None
) -> tuple[PrefixState, MismatchKind | None]:
    if expected is None:
        return "cannot_be_checked", None
    if expected is UNWRITABLE_PREFIX:
        return "mismatch", "not_writable"
    return ("match", None) if expected == prefix else ("mismatch", "different")


async def _check_with_key(
    session: AsyncSession, connections: PaperlessConnections, connection_id: str
) -> tuple[PrefixCheck, str]:
    """The check and the key of the address it was made for (what a confirmation must record).

    The prefix, the address key and the client are taken in one step with no ``await`` between
    them, so the answer of Paperless is the answer of that address. Paperless is read after the
    session's transaction ended and under no lock (:func:`_expected_prefix`). A prefix or an
    address that changed while Paperless was read, or a client that was swapped, makes the answer
    stale: ``asn_prefix_changed``.

    **Bookkeeping, idempotent:** a check that sees ``match`` or ``mismatch`` deletes the stored
    confirmation (it was given for an unreadable prefix; it must not come back when the prefix
    cannot be read again), and a check that sees ``cannot_be_checked`` deletes a confirmation of
    another prefix or another address (moving away and back does not revive it). Only a
    confirmation of exactly this prefix at exactly this address, seen while the prefix cannot be
    read, makes ``confirmed`` true. This ends the read transaction of ``session`` (it commits).
    """
    connections.require(connection_id)
    prefix, key = connections.prefix_snapshot(connection_id)
    client = connections.client(connection_id)
    await end_read(session)
    expected = await _expected_prefix(client)
    checked_at = datetime.now(UTC)
    if (
        connections.prefix_snapshot(connection_id) != (prefix, key)
        or connections.client(connection_id) is not client
    ):
        raise AsnApiError("asn_prefix_changed")
    state, kind = _state_of(prefix, expected)
    stored = await _stored_confirmation(session, connection_id)
    counts = state == "cannot_be_checked" and stored == (prefix, key)
    if stored is not None and not counts:
        # Any state but an unreadable prefix, or a row for another prefix or address.
        await _forget_confirmation(
            session, connection_id, keep=(prefix, key) if state == "cannot_be_checked" else None
        )
    await end_read(session)
    check = PrefixCheck(
        configured=prefix,
        expected=expected if isinstance(expected, str) else None,
        state=state,
        mismatch_kind=kind,
        confirmed=counts,
        checked_at=checked_at,
    )
    return check, key


async def prefix_check(
    session: AsyncSession, connections: PaperlessConnections, connection_id: str
) -> PrefixCheck:
    """The prefix check of a connection: the one answer the badge shows and the job asks.

    ``configured`` is the prefix of the labels, ``expected`` the one Paperless reports (``None``
    when it cannot be read, and for a prefix the hub cannot write), ``state`` is ``match``,
    ``mismatch`` or ``cannot_be_checked``, and ``confirmed`` says that a person confirmed exactly
    this prefix at this address while it cannot be read. A mismatch is never confirmed. Every call
    reads Paperless live; nothing is cached.

    **It ends the read transaction of ``session`` with a commit** (:func:`end_read`, before and
    after the read): a caller that has added or flushed something to its own session commits it
    with this call. Call it before the first write.

    Raises:
        AsnApiError: ``paperless_connection_not_found``; ``integration_lookup_failed`` (Paperless
            did not answer, also within :data:`PREFIX_READ_DEADLINE_S`); ``asn_busy`` (no gate
            slot within :data:`PREFIX_GATE_WAIT_S`, Paperless was not asked);
            ``asn_prefix_changed``.
            and ``integration_not_configured`` (the connection has no address or token).
    """
    return (await _check_with_key(session, connections, connection_id))[0]


@dataclass(frozen=True, slots=True)
class ConfirmedPrefix:
    """What :func:`require_prefix_confirmed` hands the job: the check and what it was made for.

    ``configured`` is the prefix the label text must be built from, ``address_key`` the key of
    the address that was asked, ``state`` is ``match`` or ``cannot_be_checked`` (confirmed). The
    pair ``(configured, address_key)`` is what the job asserts again where it reserves
    (:func:`ensure_prefix_unchanged`).
    """

    configured: str
    address_key: str
    state: PrefixState
    check: PrefixCheck


async def require_prefix_confirmed(
    session: AsyncSession, connections: PaperlessConnections, connection_id: str
) -> ConfirmedPrefix:
    """The check, refused the way the ASN job refuses it (spec 10.1): the one function the job
    calls, so that the route and the job cannot differ.

    ``mismatch`` (also a prefix Paperless reports and the hub cannot write) is 422
    ``asn_prefix_mismatch``; ``cannot_be_checked`` without a confirmation is 409
    ``asn_prefix_unconfirmed``; ``match``, and ``cannot_be_checked`` once confirmed, pass.

    **What the job must do with the result** (Task 28, review I3; the window between this call
    and the reservation is the read of Paperless, ``taken_among`` and the wait for the write
    lock, up to a minute): (a) build the label text from ``configured`` of the result, never from
    a second read of the prefix; (b) inside ``on_reserved``, synchronously (no ``await``, under
    the write lock) call :func:`ensure_prefix_unchanged`; a difference is 409
    ``asn_prefix_changed`` and nothing is reserved. **Call it before the job adds or flushes
    anything to its own session**: like :func:`prefix_check` it commits the session.
    """
    check, key = await _check_with_key(session, connections, connection_id)
    if check.state == "mismatch":
        raise AsnApiError("asn_prefix_mismatch")
    if check.state == "cannot_be_checked" and not check.confirmed:
        raise AsnApiError("asn_prefix_unconfirmed")
    return ConfirmedPrefix(
        configured=check.configured, address_key=key, state=check.state, check=check
    )


def ensure_prefix_unchanged(
    connections: PaperlessConnections, connection_id: str, confirmed: ConfirmedPrefix
) -> None:
    """Assert that the prefix and the address are still the ones :func:`require_prefix_confirmed`
    answered for; else 409 ``asn_prefix_changed``.

    Synchronous on purpose: called inside ``on_reserved``, under the write lock, so that no edit
    can land between the assertion and the commit of the reservation.
    """
    if connections.prefix_snapshot(connection_id) != (confirmed.configured, confirmed.address_key):
        raise AsnApiError("asn_prefix_changed")


async def confirm_prefix(
    session: AsyncSession,
    connections: PaperlessConnections,
    connection_id: str,
    prefix: str,
    *,
    actor: str,
) -> PrefixCheck:
    """Record that a person confirmed ``prefix`` (the one they saw) for the connection.

    Paperless is read first, outside every transaction (:func:`_check_with_key`). Then: a prefix
    that is not the connection's current one is 409 ``asn_prefix_changed`` (nothing is
    confirmed that the person did not see); a ``mismatch`` is 422 ``asn_prefix_mismatch`` and
    stores nothing; a ``match`` stores nothing either and answers ``confirmed: false`` (the
    person was not asked a question, and a row of that moment would count again the day the
    prefix cannot be read); only a ``cannot_be_checked`` is written, with the prefix and the key
    of the address it was given for, in one write transaction that asserts the pair once more
    after it has the lock (an edit that landed in the wait is ``asn_prefix_changed``). The row
    counts only while both are still current, so a later change of either needs a new
    confirmation. A failed write leaves the earlier row as it was. Audited, without a value.
    """
    check, key = await _check_with_key(session, connections, connection_id)
    if prefix != check.configured:
        raise AsnApiError("asn_prefix_changed")
    if check.state == "mismatch":
        raise AsnApiError("asn_prefix_mismatch")
    if check.state == "match":
        return check
    async with write_transaction(session):
        await connections.ensure_row_locked(session, connection_id)
        if connections.prefix_snapshot(connection_id) != (check.configured, key):
            raise AsnApiError("asn_prefix_changed")
        row = (
            (
                await session.execute(
                    select(AsnPrefixConfirmation).where(
                        col(AsnPrefixConfirmation.connection_id) == connection_id
                    )
                )
            )
            .scalars()
            .first()
        )
        if row is None:
            row = AsnPrefixConfirmation(
                connection_id=connection_id,
                prefix=check.configured,
                address_key=key,
                confirmed_at=datetime.now(UTC),
            )
        else:
            row.prefix, row.address_key = check.configured, key
            row.confirmed_at = datetime.now(UTC)
        session.add(row)
        await session.commit()
    audit("prefix confirmed", actor=actor, connection=connection_id)
    return check.model_copy(update={"confirmed": True})
