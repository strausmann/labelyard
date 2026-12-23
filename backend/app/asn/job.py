# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN label job: a preview of the numbers and a print of exactly that list (1.9.0 P4, #151,
Task 28, spec 10.1, 10.2, 10.5; ADR 0082 and 0084).

**The one rule.** Two labels never carry one number, and a label never carries a number the hub
does not hold. The numbers are fixed when the job is created: the request carries the list the
person saw (``previewed``), and the job **checks that list, it never recomputes it** (a recompute
needs the whole set under the lock, or a second read of up to a minute).

**The order, and why each step is where it is** (no lock is held across a read of Paperless):

0. ``validate_previewed``: the pure part, before **any** request to Paperless. A forged list costs
   nothing. A bad list is the fixed 422 ``asn_previewed_invalid``, never a 500.
1. The cheap refusals that need only the database: the series, the sheet (``asn_sheet_not_usable``),
   the count, the label size (``asn_label_*``, a type without QR codes), all before a request.
2. ``service.require_prefix_confirmed`` (a read of Paperless, commits the session: **before** the
   job adds or flushes anything to its own session).
3. **Outside every lock**: ``taken_among(previewed)`` (never cached; too wide to check one by one:
   the series range is read anew, ``fresh``) and, for ``continue``, the highest number.
4. ``print_service.print_sheets(..., allow_asn=True, on_reserved=...)``. ``reserve`` opens the
   write transaction (``SheetWriteLock``), flushes the cells and runs the callback **inside that
   transaction before it commits**. The callback checks the list against the hub's own records
   (``held_for_job``: only the previewed numbers and one ``max``, never a range under the lock),
   against the taken set of step 3, the count and, for ``continue``, the first number; it then
   inserts the ``pending`` reservations. Cells and reservations land together or not at all.
5. If any check fails the callback raises ``StalePreviewError``: the transaction rolls back with its
   cells and the new sheet, nothing is reserved, and the job answers 409 ``asn_preview_stale``
   with a **fresh** preview made after the lock is gone. Never a silent renumbering.

**What a crash, a cancel, a timeout, a second request and a restart do at each step** is the table
of the task report; the short form: before step 4 nothing was written (steps 0 to 3 only read, and
the prefix check deletes a stale confirmation, idempotently); step 4 is one transaction, so a crash
or a cancel inside it leaves neither cells nor reservations; after it the page job's own outcome
settles the numbers (``app.asn.settle``) and the sweep repairs a ``pending`` row that has no cell.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select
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
from app.models.printer import Printer
from app.models.sheet import Sheet, SheetCell, SheetType, SheetTypeVersion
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
from app.sheets import print_service
from app.sheets.cell_render import box_px
from app.sheets.errors import ItemContentMismatchError
from app.sheets.geometry import cell_count
from app.sheets.reservation import OnReserved, ReservedPage
from app.sheets.sheet_page import AsnPageRef
from app.sheets.type_service import version_geometry

logger = logging.getLogger(__name__)

#: The most numbers one job names (and the most ``taken_among`` and ``held_for_job`` take).
MAX_PREVIEWED: Final = PREVIEWED_MAX
#: The refusals only the job and its preview give, each with its place in the user pages (en and de)
#: and in the frontend table (``features/sheets/errors.ts``), which ``test_label_docs`` checks.
#: (``asn_number_taken`` is the retry's, built with it.)
JOB_ERROR_CODES: Final = (
    "asn_preview_stale",
    "asn_previewed_invalid",
    "asn_reading",
    "asn_series_exhausted",
    "asn_series_short",
    "asn_sheet_not_usable",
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
def validate_previewed(raw: object, rng: tuple[int, int], *, cells: int) -> list[int]:
    """The numbers the person saw, checked without a request or a query.

    Every item an integer (no bool, no float) from 1 to 4294967295 and inside the series range, no
    duplicate, at least one and at most :data:`MAX_PREVIEWED` and at most ``cells`` (the cells to
    fill). Anything else is the fixed 422 ``asn_previewed_invalid`` naming the field; no value the
    caller sent is repeated.
    """
    refused = AsnApiError("asn_previewed_invalid", field="previewed")
    if not isinstance(raw, list) or not 1 <= len(raw) <= min(MAX_PREVIEWED, cells):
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
        self,
        placement: dict[str, Any],
        room: print_service.SheetRoom,
        wanted: int,
        fill: bool,
        count: int | None,
    ) -> None:
        self.placement = placement
        self.room = room
        self.wanted = wanted  # the numbers (and labels) of this job
        self.fill = fill  # the sheet is full afterwards: ``complete`` and ``use_up``
        self.count = count  # the request's count (``new`` partly), else ``None``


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
    room = await print_service.sheet_room(
        session_factory,
        printer=printer,
        placement=PlacementInModel.model_validate(placement),
        allow_asn=True,
    )
    if body.mode == "new" and not body.complete:
        assert body.count is not None  # the request model says so
        if body.count > room.room:
            raise AsnApiError("asn_invalid_value", field="count")
        return _Target(placement, room, body.count, False, body.count)
    return _Target(placement, room, room.room, True, None)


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


def _exhausted(short: SeriesExhaustedError) -> AsnApiError:
    """``exhausted`` is decided per mode from the error that says what was left: nothing at all
    (a series with no free number, or in ``continue`` nothing above the highest) is exhausted, a
    list that is only too short for this job is ``asn_series_short``."""
    nothing = short.available == 0
    return AsnApiError(
        "asn_series_exhausted" if nothing else "asn_series_short",
        extra={
            "exhausted": nothing,
            "available": short.available,
            "requested": short.requested,
            "mode": short.mode,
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
        raise _exhausted(short) from None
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


async def _free_cells_after(session: AsyncSession, page: ReservedPage) -> int:
    """What is left of the sheet after the page: its cells minus the rows it has (a free cell has
    no row), two small statements."""
    version = await session.get(SheetTypeVersion, page.type_version_id)
    if version is None:  # the sheet's version cannot be gone
        raise StalePreviewError("the sheet's type version is gone")
    used = await session.execute(
        select(func.count()).select_from(SheetCell).where(col(SheetCell.sheet_id) == page.sheet_id)
    )
    return cell_count(version_geometry(version)) - int(used.scalar_one())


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
        if target.fill:
            for page in pages:
                if await _free_cells_after(session, page) != 0:
                    raise StalePreviewError("the sheet has free cells the list does not fill")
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
    ``continue`` the highest number. Too wide to check one by one: the series range is read anew
    (``fresh``: never the cache; ``asn_reading`` while it runs) and the previewed numbers are
    looked up in it. That fallback is weaker (the set is as old as the read took) and says so in
    the user page."""
    # Extension point, spec 10.8 (an OPEN operator decision, neither option is built): a document
    # in the Paperless trash keeps its ASN, but neither ``taken_among`` nor the highest row sees
    # it, so a previewed number that only a trashed document holds passes this check and the label
    # fails when it is scanned (a failed scan, never a silent duplicate). When the operator picks
    # option A (read the trash too), its numbers join ``taken`` here and the floor below; until
    # then the user page warns (``using/asn-labels.md``) and nothing is hidden in the code.
    try:
        taken = await client.taken_among(previewed)
    except TooWideToCheckError:
        assigned = await service.read_range(client, rng, fresh=True)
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
    series = await service.series_of(session, connections, body.connection, body.series)
    rng = (series.range_from, series.range_to)
    target = await _target(session, session_factory, printer, body)
    previewed = validate_previewed(body.previewed, rng, cells=target.wanted)  # step 0 ...
    _check_label(connections.prefix(body.connection), series, target.room)  # ... and 1
    if len(previewed) != target.wanted:  # a list that cannot fill the sheet: look again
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
    except labels.AsnLabelDoesNotFitError as error:  # the check above makes this unreachable
        raise labels.refusal(error) from None
    return AsnJobOut(batch_id=response.batch_id, pages=response.pages, numbers=previewed)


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
    big range still runs). When the fresh preview itself says the series is used up, that is the
    answer: nothing is left to look at."""
    logger.info("ASN preview stale: %s", reason)
    fresh: dict[str, Any] | None
    try:
        again = await preview(
            session, session_factory, connections, printer=printer, body=body, fresh=True
        )
        fresh = again.model_dump(mode="json")
    except AsnApiError as error:
        if error.code in {"asn_series_exhausted", "asn_series_short"}:
            return error
        fresh = None  # Paperless did not answer, or is busy: the stale answer stands alone
    return AsnApiError("asn_preview_stale", extra={"preview": fresh})
