# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN label job: a preview of the numbers, a print of exactly that list, and the retry of a
failed page (``retry_asn_page``, at the end of this module) (1.9.0 P4, #151, Task 28, spec 10.1,
10.2, 10.5; ADR 0082 and 0084).

**The one rule.** Two labels never carry one number, and a label never carries a number the hub
does not hold. The numbers are fixed when the job is created: the request carries the list the
person saw (``previewed``), and the job **checks that list, it never recomputes it** (a recompute
needs the whole set under the lock, or a second read of up to a minute).

**The order, and why each step is where it is** (no lock is held across a read of Paperless):

Before step 0 the stop gate (``print_service.require_accepting``): from the stop signal on the
job is refused with 503 ``hub_stopping`` before it asks Paperless or makes anything, and it is
asked again after the reads and at the sheet print (right before the reservation). Whatever a
refusal meets after the reservation is undone: cells and numbers are freed, and a sheet the job
made itself, with nothing ever on it, is deleted again (its running number is burned, like that
of a purged sheet).

0. ``validate_previewed``: the pure part, before **any** request to Paperless and before the sheet
   is planned. A forged list costs nothing. A malformed list is the fixed 422
   ``asn_previewed_invalid``, never a 500; a list that is well formed but does not fit the sheet
   as it is now is stale (step 1).
1. The cheap refusals that need only the database: the series, the sheet (``asn_sheet_not_usable``,
   ``asn_sheet_full``), the count (``asn_count_above_room``), the label size (``asn_label_*``, a
   type without QR codes), all before a request of the job itself to Paperless. The list is
   compared with the cells of the sheet here: any other length is ``asn_preview_stale``, and that
   answer carries a fresh preview, which does read Paperless (the one request this step may
   cause, up to the wait of the preview).
2. ``service.require_prefix_confirmed`` (a read of Paperless, commits the session: **before** the
   job adds or flushes anything to its own session).
3. **Outside every lock**: ``taken_among(previewed)`` (never cached; too wide to check one by one:
   the shared read of the series range: one that runs, or one that ended at most a minute ago
   and began at most five minutes ago, see :func:`_live_reads`) and, for ``continue``, the highest
   number.
4. ``print_service.print_sheets(..., allow_asn=True, on_reserved=...)``. ``reserve`` opens the
   write transaction (``SheetWriteLock``), flushes the cells and runs the callback **inside that
   transaction before it commits**. The callback checks the list against the hub's own records
   (``held_for_job``: only the previewed numbers and one ``max``, never a range under the lock),
   against the taken set of step 3, the count and, for ``continue``, the first number; it then
   inserts the ``pending`` reservations. Cells and reservations land together or not at all.
5. If any check fails the callback raises ``StalePreviewError``: the transaction rolls back with its
   cells and the new sheet, nothing is reserved, and the job answers 409 ``asn_preview_stale``
   with a **fresh** preview made after the lock is gone. Never a silent renumbering.

**What a crash, a cancel, a timeout, a second request and a restart do** (corrected after the
review of Task 28b1; the first table of the task report was wrong in two places):

* Before step 4 (crash, restart, cancel, timeout) nothing is written: steps 0 to 3 only read, the
  prefix check deletes a stale confirmation (idempotent). A cancelled caller does not stop the
  shared read of the range; the repeat of its request joins it (the fallback of step 3).
* Inside step 4 (a crash, a cancel, a failing callback, ``StalePreviewError``, a cell conflict)
  ``write_transaction`` rolls back: neither cells nor reservations nor the new sheet remain.
* A cancel after the commit, before the queue has the job, or a queue that raises: the cells are
  released through ``release`` and the ``pending`` rows deleted in one transaction
  (``_undo_partial_print``); a job row that was written keeps its cells, and the page job's outcome
  settles them (``app.asn.settle``). A ``release`` that itself fails is logged and left to the
  sweep, which **holds** the numbers.
* **A process kill after the commit and before a ``jobs`` row exists does not free the numbers**:
  the sweep turns a cell without a job row, older than ``SWEEP_GRACE``, into ``unconfirmed`` and the
  ``pending`` row into ``printed``. The number is held and shows in the stale list; resolving it as
  "not printed" frees the cell and keeps the number ``printed`` (safe, never freed too early).
* A restart between the commit and the outcome: ``queued`` rows are enqueued again, outcomes settle
  the numbers, and ``pending`` rows with no cell are held as ``printed``, never freed.
* A second identical request (a double click, a retry after a lost answer): for ``new`` it is
  ``asn_preview_stale`` with a fresh list, for ``use_up`` ``asn_sheet_full`` (the plan under the
  lock fails before the callback runs; mapped, never the planner's probe numbers). Two sheets
  with different numbers are possible when the person asks again; never one number twice.
* A client that gives up while the job runs: the job finishes and prints; the retry of the client
  is the case above.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

from app.asn import labels, service
from app.asn.connections import PaperlessConnections
from app.asn.errors import AsnApiError
from app.asn.numbers import MAX_RANGE_END, PickMode, SeriesExhaustedError
from app.asn.settle import ASN_CELL_SOURCE
from app.asn.text import head as label_head
from app.integrations.paperless.client import PaperlessClient, TooWideToCheckError
from app.models.asn import AsnReservation, AsnSeries
from app.models.job import Job
from app.models.printer import Printer
from app.models.sheet import Sheet, SheetType
from app.schemas.asn import (
    PREVIEWED_MAX,
    AsnJobIn,
    AsnJobOut,
    AsnPreview,
    AsnPreviewIn,
    AsnReading,
    FreeNumbers,
    NumberRun,
)
from app.schemas.sheet_print import ASN_JOB_CONTEXT, PlacementInModel, SheetPrintRequest
from app.services.lookup_service import AppLookupService
from app.settings_store import SettingsStore
from app.sheets import cell_dispatch, print_service
from app.sheets.cell_render import box_px
from app.sheets.errors import (
    InsufficientCellsError,
    ItemContentMismatchError,
    PageJobNotRetryableError,
    PlanChangedError,
    SheetNotFoundError,
)
from app.sheets.reservation import OnReserved, ReservedPage
from app.sheets.sheet_page import AsnPageRef, SheetCellPayload

logger = logging.getLogger(__name__)

#: The most numbers one job names (and the most ``taken_among`` and ``held_for_job`` take).
MAX_PREVIEWED: Final = PREVIEWED_MAX
#: The refusals only the job and its preview give, each with its place in the user pages (en and de)
#: and in the frontend table (``features/sheets/errors.ts``), which ``test_label_docs`` checks.
#: ``asn_number_taken`` and ``asn_series_changed`` are the retry's.
JOB_ERROR_CODES: Final = (
    "asn_count_above_room",
    "asn_number_taken",
    "asn_preview_stale",
    "asn_previewed_invalid",
    "asn_reading",
    "asn_series_changed",
    "asn_series_exhausted",
    "asn_series_short",
    "asn_sheet_full",
    "asn_sheet_not_usable",
)
#: The answers of a fresh preview that replace ``asn_preview_stale``: nothing is left to look at.
NOTHING_LEFT: Final = frozenset(
    {"asn_series_exhausted", "asn_series_short", "asn_sheet_full", "asn_sheet_not_usable"}
)
#: The numbers of one ``IN`` list when the rows of the previewed numbers are read.
_RESERVATION_CHUNK: Final = 500


class StalePreviewError(Exception):
    """The list the person saw is not what may be printed any more (raised inside the callback,
    under the lock, so the transaction rolls back). ``reason`` is for the log only: the answer is
    the fixed ``asn_preview_stale``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ------------------------------------------------------------------------------ step 0
def validate_previewed(raw: object, rng: tuple[int, int]) -> list[int]:
    """The numbers the person saw, checked without a request or a query.

    Every item an integer (no bool, no float) from 1 to 4294967295 and inside the series range, no
    duplicate, at least one and at most :data:`MAX_PREVIEWED`. Anything else is the fixed 422
    ``asn_previewed_invalid`` naming the field; no value the caller sent is repeated.

    Only a **malformed** list is invalid. A list that is well formed but longer or shorter than the
    cells to fill is the list of a sheet that changed since the preview (a cell marked by hand, a
    cell lost, another job): that is ``asn_preview_stale`` with a fresh list, decided by the job
    once it knows the sheet (review of 28b1, M1). So the shape is checked first, before the sheet
    is planned (N3), and the length against the cells after.
    """
    refused = AsnApiError("asn_previewed_invalid", field="previewed")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PREVIEWED:
        raise refused
    low, high = rng
    seen: set[int] = set()
    for item in raw:
        if type(item) is not int or not 1 <= item <= MAX_RANGE_END or not low <= item <= high:
            raise refused
        if item in seen:
            raise refused
        seen.add(item)
    return list(raw)


# ------------------------------------------------------------------------------ the sheet
class _Target:
    """Where the labels go and how many: resolved from the database alone."""

    def __init__(
        self, placement: dict[str, Any], room: print_service.SheetRoom, wanted: int, fill: str
    ) -> None:
        self.placement = placement
        self.room = room
        self.wanted = wanted  # the numbers (and labels) of this job
        #: What the job asked for, as the refusals name it: ``count`` (a new sheet, partly),
        #: ``complete`` (a new sheet, whole) or ``use_up`` (a started sheet).
        self.fill = fill


async def _usable_sheet(session: AsyncSession, body: AsnPreviewIn) -> str:
    """The code of the sheet to use up: it exists, is active, is tagged ASN and is of the chosen
    type; else the registered ``asn_sheet_not_usable`` (never the internal ``sheet_not_asn``)."""
    unusable = AsnApiError("asn_sheet_not_usable")
    sheet = await session.get(Sheet, body.sheet_id)
    if sheet is None or sheet.state != "active" or not sheet.asn:
        raise unusable
    sheet_type = await session.get(SheetType, sheet.type_id)
    if sheet_type is None or sheet_type.key != body.sheet_type:
        raise unusable
    return sheet.code


async def _target(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    printer: Printer,
    body: AsnPreviewIn,
) -> _Target:
    placement: dict[str, Any]
    if body.mode == "use_up":
        placement = {"sheet": await _usable_sheet(session, body)}
    else:
        # An ASN sheet always carries its code in a cell: a 25.4 x 10 mm sheet has no margin band.
        placement = {"new_sheet": {"type": body.sheet_type, "id_placement": "cell"}}
    await service.end_read(session)  # no connection is held while the planner reads
    try:
        room = await print_service.sheet_room(
            session_factory,
            printer=printer,
            placement=PlacementInModel.model_validate(placement),
            allow_asn=True,
        )
    except InsufficientCellsError:
        # The planner is asked for the most items one print takes, and its refusal carries that
        # probe ("needed 500"): a sheet without a free cell is its own answer, never the probe.
        # A started sheet is full; a new sheet of a type with no cell for a label (all taken by
        # its own code) has room 0.
        if body.mode == "use_up":
            raise AsnApiError("asn_sheet_full") from None
        raise AsnApiError("asn_count_above_room", extra={"room": 0}) from None
    if body.mode == "new" and not body.complete:
        assert body.count is not None  # the request model says so
        if body.count > room.room:
            raise AsnApiError("asn_count_above_room", field="count", extra={"room": room.room})
        return _Target(placement, room, body.count, "count")
    return _Target(placement, room, room.room, "use_up" if body.mode == "use_up" else "complete")


def _check_label(prefix: str, series: AsnSeries, room: print_service.SheetRoom) -> None:
    """Whether every label of the series can be drawn on this sheet type at the printer's
    resolution, asked before anything is reserved (``cell_dispatch`` decides the same at every
    place that draws): a type without QR codes and round cells are refused for an ASN label, and
    a text the design cannot set is ``asn_label_qr_too_small`` or ``asn_label_text_too_long``.

    Asks with the widest digit of the active font (``asn_series_fits``), so a number never fails
    after its cells were reserved.
    """
    if not room.allow_qr or room.geometry.shape == "round":
        raise ItemContentMismatchError(0, ("qr_payload",))
    width, height = box_px(
        room.geometry.label_w / 100, room.geometry.label_h / 100, room.render_dpi
    )
    try:
        labels.plan_cell(
            label_head(prefix, series.marker),
            labels.widest_digit() * labels.longest_number_digits(series),
            width,
            height,
            room.render_dpi,
        )
    except labels.AsnLabelDoesNotFitError as error:
        raise labels.refusal(error) from None


def _exhausted(short: SeriesExhaustedError, fill: str) -> AsnApiError:
    """``exhausted`` is decided per mode from the error that says what was left: nothing at all
    (a series with no free number, or in ``continue`` nothing above the highest) is exhausted, a
    list that is only too short for this job is ``asn_series_short``.

    ``mode`` is the way of numbering and ``fill`` what the job asked for (``count``,
    ``complete``, ``use_up``): the advice differs (a job with a count can ask for fewer labels,
    a started sheet has no count to lower), so the client words it by both.
    """
    nothing = short.available == 0
    return AsnApiError(
        "asn_series_exhausted" if nothing else "asn_series_short",
        extra={
            "exhausted": nothing,
            "available": short.available,
            "requested": short.requested,
            "mode": short.mode,
            "fill": fill,
        },
    )


# ------------------------------------------------------------------------------ the preview
async def preview(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    connections: PaperlessConnections,
    *,
    printer: Printer,
    body: AsnPreviewIn,
    fresh: bool = False,
) -> AsnPreview | AsnReading:
    """The numbers a job with this request would take, typed.

    Advisory: the job checks the list again. ``fill_gaps`` reads the series range (the shared read,
    the bounded wait of :data:`app.asn.service.ASN_READ_WAIT_S`; ``AsnReading`` while it runs),
    ``continue`` reads only the highest row. Neither reads ``last_known``.

    ``fresh`` is the preview that answers a stale job: never the 30 second cache, because that set
    is the one the person already saw, and a list made from it would be stale again.
    """
    series = await service.series_of(session, connections, body.connection, body.series)
    rng = (series.range_from, series.range_to)
    target = await _target(session, session_factory, printer, body)
    prefix = connections.prefix(body.connection)
    _check_label(prefix, series, target.room)
    client = connections.client(body.connection)
    await service.end_read(session)
    assigned: frozenset[int] | None = None
    highest: int | None = None
    with service.paperless_errors():
        if body.number_mode == "fill_gaps":
            assigned = await service.read_range(client, rng, fresh=fresh)
            if assigned is None:
                return AsnReading()
        else:
            highest = await service.continue_highest(client, rng)
    if assigned is not None:
        await service.reconcile_seen(session, body.connection, assigned)
    held = frozenset().union(*(await service.held_by_state(session, body.connection, rng)).values())
    await service.end_read(session)
    try:
        picked = service.compute_numbers(
            mode=body.number_mode,
            series=series,
            prefix=prefix,
            count=target.wanted,
            held=held,
            assigned=assigned,
            highest_assigned=highest,
        )
    except SeriesExhaustedError as short:
        raise _exhausted(short, target.fill) from None
    return AsnPreview(
        numbers=picked.numbers,
        count=len(picked.numbers),
        free=FreeNumbers(
            runs=[NumberRun(first=r.first, last=r.last) for r in picked.runs.runs],
            open_from=picked.runs.open_from,
        ),
        head=picked.head,
        padding=picked.padding,
        ends_at=picked.ends_at,
        highest=picked.highest,
    )


# ------------------------------------------------------------------------------ the reservation
async def _existing(
    session: AsyncSession, connection_id: str, numbers: Sequence[int]
) -> dict[int, AsnReservation]:
    """The rows of these numbers, in statements of at most :data:`_RESERVATION_CHUNK` numbers."""
    found: dict[int, AsnReservation] = {}
    for start in range(0, len(numbers), _RESERVATION_CHUNK):
        rows = await session.execute(
            select(AsnReservation).where(
                col(AsnReservation.connection_id) == connection_id,
                col(AsnReservation.number).in_(list(numbers[start : start + _RESERVATION_CHUNK])),
            )
        )
        found.update({row.number: row for row in rows.scalars()})
    return found


async def insert_or_reuse(
    session: AsyncSession,
    *,
    connection_id: str,
    series_id: UUID,
    page: ReservedPage,
    cells: Sequence[tuple[int, int]],
    conflict: Exception,
) -> None:
    """Hold ``(number, cell)`` of ``page`` as ``pending``: an insert-or-reuse per (connection,
    number), in the session of the transaction that reserves the cells.

    No row: insert. A ``released`` row: reuse it and **rewrite** ``series_id`` (a released row
    keeps the series it was released from, which a range edit may have left), ``sheet_id``,
    ``sheet_code``, ``cell_no``, ``job_id``, ``created_at``, ``state_changed_at`` and
    ``released_confirmed``. **Every other row** (``pending``, ``printed``, ``seen``, ``lost``)
    raises ``conflict`` (the job: ``StalePreviewError``; the retry: ``asn_number_taken``) and is
    never moved to ``pending``: a ``printed`` row reused as ``pending`` and then freed by a clean
    failure would free a number that may have been printed.

    The session is the guarded one of ``on_reserved`` (no savepoint): rows are read, then written.
    """
    now = datetime.now(UTC)
    existing = await _existing(session, connection_id, [number for number, _cell in cells])
    for number, cell in cells:
        row = existing.get(number)
        if row is None:
            session.add(
                AsnReservation(
                    connection_id=connection_id,
                    number=number,
                    series_id=series_id,
                    state="pending",
                    sheet_id=page.sheet_id,
                    sheet_code=page.sheet_code,
                    cell_no=cell,
                    job_id=page.job_id,
                    created_at=now,
                    state_changed_at=now,
                    released_confirmed=False,
                )
            )
        elif row.state == "released":
            row.series_id = series_id
            row.state = "pending"
            row.sheet_id = page.sheet_id
            row.sheet_code = page.sheet_code
            row.cell_no = cell
            row.job_id = page.job_id
            row.created_at = now
            row.state_changed_at = now
            row.released_confirmed = False
            session.add(row)
        else:
            raise conflict
    await session.flush()


def _asn_cells(pages: Sequence[ReservedPage]) -> list[tuple[ReservedPage, int, int]]:
    """``(page, number, cell)`` of the ASN cells just reserved, in the order of the items (the hub's
    own ID cell has another source and is not in it)."""
    found = [
        (page, int(a.ref), a.cell)
        for page in pages
        for a in sorted(
            page.assignments, key=lambda a: -1 if a.item_index is None else a.item_index
        )
        if a.source == ASN_CELL_SOURCE and a.ref is not None
    ]
    return found


def _callback(
    *,
    connections: PaperlessConnections,
    connection_id: str,
    series: AsnSeries,
    confirmed: service.ConfirmedPrefix,
    previewed: list[int],
    taken: frozenset[int],
    floor: int | None,
    number_mode: PickMode,
    target: _Target,
) -> OnReserved:
    """The ``on_reserved`` callback of the job: under the write lock, inside the transaction that
    reserves the cells, after the cell flush and before the commit.

    It reads **nothing** from Paperless: ``taken`` and ``floor`` were read in step 3, outside the
    lock. It runs twice when ``reserve`` re-plans after a cell conflict: it has no effect outside
    its session.
    """
    rng = (series.range_from, series.range_to)
    shape = (series.range_from, series.range_to, series.marker, series.padding)

    async def on_reserved(session: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        # Synchronous, first: a prefix edit or a moved address is `asn_prefix_changed`.
        service.ensure_prefix_unchanged(connections, connection_id, confirmed)
        await connections.ensure_row_locked(session, connection_id)
        row = await session.get(AsnSeries, series.id)
        if row is None or row.connection_id != connection_id:
            raise AsnApiError("asn_series_not_found")
        if (row.range_from, row.range_to, row.marker, row.padding) != shape:
            raise StalePreviewError("the series was edited since the labels were built")
        cells = _asn_cells(pages)
        if [number for _page, number, _cell in cells] != previewed:
            raise StalePreviewError("the sheet takes other cells than the list has numbers")
        if len(previewed) != target.wanted:
            raise StalePreviewError("the count differs from the cells to fill")
        if taken.intersection(previewed):
            raise StalePreviewError("Paperless holds a previewed number")
        held = await service.held_for_job(session, connection_id, rng, previewed)
        if held.among:
            raise StalePreviewError("the hub holds a previewed number")
        if number_mode == "continue":
            top = max(rng[0] - 1, floor if floor is not None else 0, held.highest or 0)
            if previewed != list(range(top + 1, top + 1 + len(previewed))):
                raise StalePreviewError("continue does not start above the highest number")
        # No "the sheet is full afterwards" check for ``complete`` and ``use_up``: the print takes
        # the sheet's free cells for exactly the items it was given, the count was compared above,
        # and no sheet has more cells than one print takes (``MAX_CELLS`` < ``MAX_ITEMS``, pinned
        # by a test). A cell freed in the milliseconds between the plan and the print leaves one
        # free cell, which is the person's own hand on the sheet, not a number at risk.
        for page in pages:
            mine = [(number, cell) for p, number, cell in cells if p is page]
            await insert_or_reuse(
                session,
                connection_id=connection_id,
                series_id=series.id,
                page=page,
                cells=mine,
                conflict=StalePreviewError("the hub holds a previewed number"),
            )

    return on_reserved


def _items(prefix: str, series: AsnSeries, numbers: Sequence[int]) -> list[dict[str, Any]]:
    """The items of the request, exactly the stored label: the head in ``title``, the text in
    ``primary_id`` and ``qr_payload``, source ``paperless-asn``, ``ref`` the number."""
    out: list[dict[str, Any]] = []
    for number in numbers:
        label = labels.asn_label(prefix, series, number)
        out.append(
            {
                "content_type": labels.ASN_CONTENT_TYPE,
                "data": {
                    "title": label.title,
                    "primary_id": label.primary_id,
                    "qr_payload": label.qr_payload,
                },
                "source": ASN_CELL_SOURCE,
                "purpose": label.primary_id,
                "ref": str(number),
            }
        )
    return out


async def _live_reads(
    client: PaperlessClient,
    rng: tuple[int, int],
    previewed: list[int],
    number_mode: PickMode,
) -> tuple[frozenset[int], int | None]:
    """Step 3, outside every lock: which of the previewed numbers Paperless holds **now**, and for
    ``continue`` the highest number. Too wide to check one by one: the previewed numbers are
    looked up in the series range, read as a whole. That read is the shared one: the fallback joins
    a read of the range that is running, or uses one that **ended** at most
    ``FALLBACK_ENDED_MAX_AGE_S`` and **began** at most ``FALLBACK_STARTED_MAX_AGE_S`` ago
    (:mod:`app.integrations.paperless.client` holds both numbers and the reason), and starts one
    when there is none. A read longer than the wait then still leads forward: the first request
    answers ``asn_reading``, the repeat finds the read the first one started. The price is a weaker
    check (the set may be a minute past the end of its read), which the user page says; Paperless
    itself stays the last guard. Never ``fresh``: a read that began before the call would be
    waited for and a second one started, which the same wait could never outlast."""
    # Extension point, spec 10.8 (an OPEN operator decision, neither option is built): a document
    # in the Paperless trash keeps its ASN, but neither ``taken_among`` nor the highest row sees
    # it, so a previewed number that only a trashed document holds passes this check and the label
    # fails when it is scanned (a failed scan, never a silent duplicate). When the operator picks
    # option A (read the trash too), its numbers join ``taken`` here and the floor below; until
    # then the user page warns (``using/asn-labels.md``) and nothing is hidden in the code.
    try:
        taken = await client.taken_among(previewed)
    except TooWideToCheckError:
        assigned = await service.read_range(client, rng, fallback=True)
        if assigned is None:
            raise AsnApiError("asn_reading") from None
        taken = assigned & frozenset(previewed)
    floor = await service.continue_highest(client, rng) if number_mode == "continue" else None
    return taken, floor


# ------------------------------------------------------------------------------ the job
async def run(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    connections: PaperlessConnections,
    *,
    printer: Printer,
    body: AsnJobIn,
    lookup: AppLookupService,
    queue: print_service.PageQueue,
    actor: str,
    api_key_id: UUID | None,
    source_ip: str | None,
    language: str | None,
    bus: Any = None,
) -> AsnJobOut:
    """Print the list the person saw. See the module text for the order and its reasons."""
    # Before any request to Paperless, any plan and any sheet: from the stop signal on the job is
    # refused with 503 ``hub_stopping`` and has asked and made nothing. Asked again after the
    # reads of Paperless (they take seconds, up to minutes) and, in ``print_sheets``, at the
    # sheet and right before the reservation.
    print_service.require_accepting(queue)
    series = await service.series_of(session, connections, body.connection, body.series)
    rng = (series.range_from, series.range_to)
    previewed = validate_previewed(body.previewed, rng)  # step 0: the shape, before the planner
    target = await _target(session, session_factory, printer, body)
    _check_label(connections.prefix(body.connection), series, target.room)  # step 1
    if len(previewed) != target.wanted:  # the sheet is not the one the person saw: look again
        raise await _stale(session, session_factory, connections, printer, body, "count")
    confirmed = await service.require_prefix_confirmed(session, connections, body.connection)
    _check_label(confirmed.configured, series, target.room)  # the text of the checked prefix
    client = connections.client(body.connection)
    await service.end_read(session)
    with service.paperless_errors():
        taken, floor = await _live_reads(client, rng, previewed, body.number_mode)
    if taken:
        await service.reconcile_seen(session, body.connection, taken)
        await service.end_read(session)
    # What step 3 already shows is stale is answered now: the planner, the calibration snapshot,
    # a new sheet and its counter step are not run to be rolled back. The callback decides again
    # under the lock for what happens in between.
    if taken.intersection(previewed):
        raise await _stale(session, session_factory, connections, printer, body, "taken")
    if body.number_mode == "continue" and _starts_below(previewed, floor, rng):
        raise await _stale(session, session_factory, connections, printer, body, "continue")
    print_service.require_accepting(queue)  # the reads of Paperless took their time
    request = SheetPrintRequest.model_validate(
        {
            "items": _items(confirmed.configured, series, previewed),
            "placements": [target.placement],
        },
        context=ASN_JOB_CONTEXT,
    )
    callback = _callback(
        connections=connections,
        connection_id=body.connection,
        series=series,
        confirmed=confirmed,
        previewed=previewed,
        taken=taken,
        floor=floor,
        number_mode=body.number_mode,
        target=target,
    )
    try:
        response = await print_service.print_sheets(
            session_factory,
            printer=printer,
            request=request,
            lookup=lookup,
            queue=queue,
            actor=actor,
            api_key_id=api_key_id,
            source_ip=source_ip,
            language=language,
            bus=bus,
            source_app=ASN_CELL_SOURCE,
            allow_asn=True,
            on_reserved=callback,
            asn_page=AsnPageRef(connection=body.connection, series=series.id),
        )
    except StalePreviewError as stale:
        raise await _stale(
            session, session_factory, connections, printer, body, stale.reason
        ) from None
    except (InsufficientCellsError, PlanChangedError):
        # The sheet changed between the check of the room and the plan under the lock: a hand
        # mark, another job, the same request twice (a double click). The planner refuses before
        # the callback runs, with its probe numbers: the person gets the fresh list, or "full".
        raise await _stale(
            session, session_factory, connections, printer, body, "the plan changed"
        ) from None
    except labels.AsnLabelDoesNotFitError as error:  # the check above makes this unreachable
        raise labels.refusal(error) from None
    except SheetNotFoundError:
        # A started sheet that was there at the check and is gone at the plan: the undo of another
        # request took it away (it was empty). The job's own answer, not the sheet machinery's 404.
        raise AsnApiError("asn_sheet_not_usable") from None
    return AsnJobOut(batch_id=response.batch_id, pages=response.pages, numbers=previewed)


def _starts_below(previewed: list[int], floor: int | None, rng: tuple[int, int]) -> bool:
    """Whether a ``continue`` list is certainly not what ``continue`` gives now, from what is
    known outside the lock: it is not consecutive, or it starts at or below the highest number
    Paperless holds (or below the range). A list that starts higher may still be right (the hub's
    own held numbers raise the start), so the callback decides that under the lock."""
    consecutive = previewed == list(range(previewed[0], previewed[0] + len(previewed)))
    top = max(rng[0] - 1, floor if floor is not None else 0)
    return not consecutive or previewed[0] <= top


async def _stale(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    connections: PaperlessConnections,
    printer: Printer,
    body: AsnJobIn,
    reason: str,
) -> AsnApiError:
    """The 409 for a list that is not free any more, with a fresh preview made **after** the lock
    is released (the bounded wait of the preview; ``{"state": "reading"}`` while the read of a
    big range still runs). When the fresh preview itself says that nothing is left to look at (the
    series is used up, the sheet is full or cannot take labels any more), that is the answer."""
    logger.info("ASN preview stale: %s", reason)
    fresh: dict[str, Any] | None
    try:
        again = await preview(
            session, session_factory, connections, printer=printer, body=body, fresh=True
        )
        fresh = again.model_dump(mode="json")
    except AsnApiError as error:
        if error.code in NOTHING_LEFT:
            return error
        fresh = None  # Paperless did not answer, or is busy: the stale answer stands alone
    return AsnApiError("asn_preview_stale", extra={"preview": fresh})


# ------------------------------------------------------------------------------ the retry
def is_asn_page(payload: object) -> bool:
    """Whether a stored page job is an ASN page: **by the source of its cells**, never by a name
    in a label (an inbox line that merely names the source is an ordinary label, and a request
    cannot mint the source: ``SheetItem`` refuses it outside the job's context).

    Reads the raw payload without validating it, so a payload that cannot be read is simply "no":
    the ordinary retry then gives its own refusal for it.
    """
    if not isinstance(payload, Mapping):
        return False
    detail = payload.get("detail")
    cells = detail.get("cells") if isinstance(detail, Mapping) else None
    return isinstance(cells, list) and any(
        isinstance(cell, Mapping) and cell_dispatch.is_asn_cell(cell.get("source"))
        for cell in cells
    )


def _number_of(ref: str | None) -> int | None:
    """The number a cell's ``ref`` holds: its canonical text (``str(number)``) and nothing else."""
    if ref is None or not ref.isascii() or not ref.isdigit():
        return None
    number = int(ref)
    return number if str(number) == ref and 1 <= number <= MAX_RANGE_END else None


def stored_numbers(cells: Sequence[SheetCellPayload]) -> list[tuple[int, SheetCellPayload]]:
    """``(number, cell)`` of every cell of an ASN page, in the order of the page.

    A page that holds a cell of another source, a cell whose ``ref`` is no number, or a number
    twice is not the page the job printed: ``job_not_retryable``.
    """
    unusable = PageJobNotRetryableError(detail={"reason": "asn_numbers_unusable"})
    if not cells or not all(cell_dispatch.is_asn_cell(cell.source) for cell in cells):
        raise unusable
    found: list[tuple[int, SheetCellPayload]] = []
    for cell in cells:
        number = _number_of(cell.ref)
        if number is None or any(number == other for other, _c in found):
            raise unusable
        found.append((number, cell))
    return found


def label_is_current(
    prefix: str, series: AsnSeries, number: int, label_data: Mapping[str, Any]
) -> bool:
    """Whether the stored text of a cell is what ``number`` has as its label **now**: the head, the
    text beside the code and the QR payload, each equal to the label of the current prefix, marker
    and padding.

    The text and the number belong together. A retry prints the stored text as it is, so it may do
    so only while that text is the number's own: a prefix that changed leaves a text Paperless would
    not read at all (or, when the old prefix ends in a digit, as another number); a changed marker
    or padding still reads as the same integer but is not the label the series makes now, and a
    page that mixes the two kinds would be a puzzle on the shelf.
    """
    try:
        expected = labels.asn_label(prefix, series, number)
    except ValueError:  # a prefix the hub cannot write: no text is current
        return False
    return all(
        label_data.get(key) == getattr(expected, key)
        for key in ("title", "primary_id", "qr_payload")
    )


def _changed() -> AsnApiError:
    return AsnApiError("asn_series_changed")


async def _series_of_page(
    session: AsyncSession,
    connections: PaperlessConnections,
    ref: AsnPageRef,
    numbers: Sequence[int],
) -> AsnSeries:
    """The series the page was printed for, and it still holds every number of the page.

    A connection or a series that is gone, or a range that left a number outside, is the page's
    own ``asn_series_changed`` (409), not a 404: the job exists, its source does not.
    """
    try:
        series = await service.series_of(session, connections, ref.connection, ref.series)
    except AsnApiError as error:
        if error.code in {"paperless_connection_not_found", "asn_series_not_found"}:
            raise _changed() from None
        raise
    if not all(series.range_from <= number <= series.range_to for number in numbers):
        raise _changed()
    return series


def _ensure_text_current(
    prefix: str, series: AsnSeries, stored: Sequence[tuple[int, SheetCellPayload]]
) -> None:
    if not all(label_is_current(prefix, series, n, c.label_data) for n, c in stored):
        raise _changed()


def _retry_callback(
    *,
    connections: PaperlessConnections,
    connection_id: str,
    series: AsnSeries,
    confirmed: service.ConfirmedPrefix,
    stored: Sequence[tuple[int, SheetCellPayload]],
) -> OnReserved:
    """The ``on_reserved`` callback of the retry: under the write lock, inside the transaction of
    ``reserve_exact`` (after the cell flush, before the commit), it holds the page's numbers as
    ``pending`` again. It reads nothing from Paperless and has no effect outside its session.

    ``reserve_exact`` makes the new job's id itself, so the id comes from ``page.job_id``, never
    from the caller. A retry always has a new job id: the re-insert is an insert-or-reuse per
    (connection, number), and every row that is not ``released`` is ``asn_number_taken``.
    """
    shape = (series.range_from, series.range_to, series.marker, series.padding)
    wanted = sorted((number, cell.cell) for number, cell in stored)

    async def on_reserved(session: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        service.ensure_prefix_unchanged(connections, connection_id, confirmed)  # synchronous
        try:
            await connections.ensure_row_locked(session, connection_id)
        except AsnApiError:
            raise _changed() from None
        row = await session.get(AsnSeries, series.id)
        if row is None or row.connection_id != connection_id:
            raise _changed()
        if (row.range_from, row.range_to, row.marker, row.padding) != shape:
            raise _changed()  # the text was checked against another series
        cells = _asn_cells(pages)
        if sorted((number, cell) for _page, number, cell in cells) != wanted:
            raise PageJobNotRetryableError(detail={"reason": "asn_cells_differ"})
        for page in pages:
            mine = [(number, cell) for p, number, cell in cells if p is page]
            await insert_or_reuse(
                session,
                connection_id=connection_id,
                series_id=series.id,
                page=page,
                cells=mine,
                conflict=AsnApiError("asn_number_taken"),
            )

    return on_reserved


async def retry_asn_page(
    session_factory: async_sessionmaker[AsyncSession],
    connections: PaperlessConnections,
    queue: print_service.PageQueue,
    job: Job,
    *,
    actor: str,
    settings_store: SettingsStore,
    api_key_id: UUID | None = None,
    source_ip: str | None = None,
    bus: Any = None,
) -> UUID:
    """Retry a failed or cancelled ASN page: the same cells, the same numbers, a new job.

    It **never calls** ``retry_sheet_page``: that has no place to ask Paperless between its two
    parts. The order, and why:

    1. ``check_retry_page``: the cheap refusals (an unusable payload, nothing left to print,
       cells that wait for confirmation, a purged or discarded sheet). Nothing is asked of
       Paperless for them, so a retry refused for its own reason never says "Paperless did not
       answer" instead. It writes nothing.
    2. The page's reference (``detail.asn``; a page without it is ``job_not_retryable``), its
       numbers, the series (it exists, still holds every number) and the stored text (it is the
       text the number has now). All from the database, before any request.
    3. The prefix rules of the job (``require_prefix_confirmed``: ``asn_prefix_mismatch``,
       ``asn_prefix_unconfirmed``), then the text again with the prefix that was checked.
    4. **Outside every lock**: Paperless about exactly the page's numbers (``taken_among``, never
       cached; too wide to check: the same shared read of the series range as the job's, see
       :func:`_live_reads`, which may be a minute past its end). A number it holds is
       ``asn_number_taken``.
    5. ``execute_retry_page(..., allow_asn=True, on_reserved=...)``: it runs the check part
       again (the world moved while Paperless answered), reserves the cells and, in the callback,
       under the write lock, holds the numbers as ``pending`` with them. Cells and reservations
       land together or not at all.

    A crash, a cancel or a restart at step 1 to 4 left nothing written (the prefix check deletes a
    stale confirmation, idempotently); step 5 is one transaction. After it the new page job's own
    outcome settles the numbers like any ASN page.
    """
    checked = await print_service.check_retry_page(
        session_factory, job, settings_store=settings_store
    )
    # The fit at the printer's dpi now is a cheap refusal too (no request): before Paperless.
    await print_service.check_retry_fits_now(session_factory, job, checked)
    ref = checked.detail.asn
    if ref is None:
        raise PageJobNotRetryableError(detail={"reason": "asn_page_reference_missing"})
    stored = stored_numbers(checked.detail.cells)
    numbers = [number for number, _cell in stored]
    async with session_factory() as session:
        series = await _series_of_page(session, connections, ref, numbers)
        _ensure_text_current(connections.prefix(ref.connection), series, stored)
        confirmed = await service.require_prefix_confirmed(session, connections, ref.connection)
        _ensure_text_current(confirmed.configured, series, stored)  # the prefix that was checked
        client = connections.client(ref.connection)
        await service.end_read(session)
    rng = (series.range_from, series.range_to)
    with service.paperless_errors():
        taken, _floor = await _live_reads(client, rng, numbers, "fill_gaps")
    if taken:
        async with session_factory() as session:
            await service.reconcile_seen(session, ref.connection, taken)
        raise AsnApiError("asn_number_taken")
    # The route asked the queue before the waits above (the prefix check and up to 16 reads of
    # Paperless): once more now, before a cell or a number is reserved. A stop that lands after
    # this is undone by the hand-off, which frees both; one that lands inside the wait never
    # reserves anything that a process dying in an undo could leave held.
    print_service.require_accepting(queue)
    return await print_service.execute_retry_page(
        session_factory,
        queue,
        job,
        actor=actor,
        settings_store=settings_store,
        api_key_id=api_key_id,
        source_ip=source_ip,
        bus=bus,
        allow_asn=True,
        on_reserved=_retry_callback(
            connections=connections,
            connection_id=ref.connection,
            series=series,
            confirmed=confirmed,
            stored=stored,
        ),
    )
