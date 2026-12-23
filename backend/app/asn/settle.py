# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""ASN reservations follow every cell settlement (spec 10.2 "Outcomes", ADR 0082; #151).

A cell of source ``paperless-asn`` carries one number, and the ``asn_reservations`` row of that
number must say the same as the cell. Every place that settles a cell calls
``settle_asn_reservations`` **inside the transaction that changes the cell**, so the two commit or
roll back together:

* ``SheetCellsOutcome`` (a job ended), both sweeps, the admin's release of a job's cells, all
  through ``_settle_locked`` (``job_outcome``);
* ``reservation.release``, the path after a queue submission failed (``queue_rejected``);
* a person resolving unconfirmed cells (``hand_resolve``) and discarding a sheet
  (``sheet_discarded``).

The mapping, stated once (``action_for``). Only a ``pending`` reservation changes:

| cell becomes | cause | the ``pending`` reservation |
|---|---|---|
| ``used`` | any | ``printed`` |
| ``unconfirmed`` | any | ``printed`` |
| ``free`` | ``job_outcome`` (the job certainly printed nothing) | deleted: the number is free |
| ``free`` | ``queue_rejected`` (the queue never got the job) | deleted: the number is free |
| ``free`` | ``hand_resolve``, ``sheet_discarded`` | ``printed``: a person's word is not a proof |

A reservation in any other state is left as it is: ``printed`` is never freed here (only the
confirmed release of the numbers API frees a printed number), ``seen`` is never set back to
``printed``, ``lost`` stays lost. So running a settlement twice changes nothing.

The ``free`` outcomes of the job paths are the ones the rule of the outcome handler decided
(``_possibly_printed`` false, spec S4): a job that may have printed is ``unconfirmed`` and keeps
its numbers. The pages of one job are independent page jobs: a page that was sent follows its own
outcome, a page that was never sent is released (``queue_rejected``) and frees its numbers.

**Lookup.** The reservation is found by ``(sheet_id, cell_no)`` (the cell's address), never by the
cell's ``ref``: the same integer can exist in two connections. A row of the same address that
belongs to another job (an old printed number whose cell was freed by hand and used again) is not
the cell's reservation and is left alone, and a cell that names no job never settles a ``pending``
row. A reservation of a job that has no cell among the changes (its cell is gone) is settled as
the job's cells were, unless its cell is one the caller left undecided. Both oddities are logged
once per call and never raise.

**Cost.** A cell of another source is never looked at: a settlement without a
``paperless-asn`` cell issues no query here.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.models.asn import AsnReservation

logger = logging.getLogger(__name__)

#: The source of a cell that carries an ASN label (its ``ref`` is the number, presentation only).
ASN_CELL_SOURCE = "paperless-asn"

#: The most job ids the sweep step leaves out in SQL (one ``NOT IN`` list; SQLite allows 32766
#: variables). A longer list is filtered in Python after the read.
_SQL_FILTER_JOBS_MAX = 500

SettleCause = Literal["job_outcome", "queue_rejected", "hand_resolve", "sheet_discarded"]
CellOutcome = Literal["used", "unconfirmed", "free"]
Action = Literal["printed", "delete", "keep"]

#: The causes that stand for a definite "nothing was printed".
_NOTHING_PRINTED: frozenset[str] = frozenset({"job_outcome", "queue_rejected"})
#: Rows per ``IN`` list: SQLite allows 32766 variables, Postgres has no such small limit.
_CHUNK = 500


@dataclass(frozen=True)
class SettledCell:
    """One cell that was settled: its address, its job and what it became."""

    sheet_id: UUID
    cell_no: int
    job_id: UUID | None
    outcome: CellOutcome


def action_for(state: str, outcome: CellOutcome, cause: SettleCause) -> Action:
    """What a settlement does to a reservation in ``state`` (the table in the module docstring)."""
    if state != "pending":
        return "keep"
    if outcome == "free" and cause in _NOTHING_PRINTED:
        return "delete"
    return "printed"


def _belongs_to(row: AsnReservation, cell: SettledCell) -> bool:
    """The row of this cell: the same address, and the same job where both name one.

    A cell that names no job is the unsafe side: it may only meet a row that is not ``pending``
    (which is never changed). A ``pending`` row belongs to a job, and only that job's outcome
    settles it.
    """
    if row.sheet_id != cell.sheet_id or row.cell_no != cell.cell_no:
        return False
    if cell.job_id is None:
        return row.state != "pending"
    return row.job_id is None or row.job_id == cell.job_id


async def _rows_at(session: AsyncSession, changes: Sequence[SettledCell]) -> list[AsnReservation]:
    """The reservations at the addresses of ``changes``: one query per chunk of sheets."""
    sheet_ids = sorted({c.sheet_id for c in changes}, key=str)
    cell_nos = sorted({c.cell_no for c in changes})
    rows: list[AsnReservation] = []
    for start in range(0, len(sheet_ids), _CHUNK):
        result = await session.execute(
            select(AsnReservation).where(
                col(AsnReservation.sheet_id).in_(sheet_ids[start : start + _CHUNK]),
                col(AsnReservation.cell_no).in_(cell_nos),
            )
        )
        rows.extend(result.scalars().all())
    return rows


async def _pending_of_jobs(session: AsyncSession, job_ids: Iterable[UUID]) -> list[AsnReservation]:
    ids = sorted(set(job_ids), key=str)
    rows: list[AsnReservation] = []
    for start in range(0, len(ids), _CHUNK):
        result = await session.execute(
            select(AsnReservation).where(
                col(AsnReservation.job_id).in_(ids[start : start + _CHUNK]),
                col(AsnReservation.state) == "pending",
            )
        )
        rows.extend(result.scalars().all())
    return rows


async def _apply(session: AsyncSession, row: AsnReservation, action: Action, now: datetime) -> None:
    if action == "delete":
        await session.delete(row)
    elif action == "printed":
        row.state = "printed"
        row.state_changed_at = now


async def settle_pending_without_cell(
    session: AsyncSession, *, jobs_with_cell: Collection[UUID], cutoff: datetime
) -> int:
    """Hold a ``pending`` reservation that no cell stands behind as ``printed``; how many.

    The repair of the sweep for what an older version, a failed migration or a manual edit can
    leave: the job's cells and its reservations commit together (``on_reserved``), so this is not a
    state the job's own code produces. A ``pending`` row older than ``cutoff`` (by ``created_at``,
    the sweep grace before now) whose job has no ``reserved`` cell is read by no settlement, which
    iterates cells only, and would stay ``pending`` for good. It becomes ``printed``: held, never
    free, listed in the stale list. A number that may have been printed is not freed by a guess; a
    number the job never printed is released by the person from the stale list.

    Left alone: a row younger than ``cutoff`` (its job may be between the cell insert and the
    commit), a row whose job still has a ``reserved`` cell in ``jobs_with_cell`` (the job decides),
    and every row that is not ``pending``.

    **Not the rule of pass 2 of** :func:`settle_asn_reservations`, and the two must not be merged:
    pass 2 follows the outcome of a job that has a **decided** cell among the changes (it can
    delete the row, when the job certainly printed nothing); this step looks at a job that has **no
    reserved cell at all**, so there is no outcome to follow, and it never deletes. They do not
    overlap: the sweep runs this step after pass 2, which has settled the rows of every decided
    job.
    """
    query = select(AsnReservation).where(
        col(AsnReservation.state) == "pending",
        col(AsnReservation.created_at) <= cutoff,
    )
    if 0 < len(jobs_with_cell) <= _SQL_FILTER_JOBS_MAX:
        # Every sweep would read the rows of long queued jobs (printer off, hub restarted) again
        # to skip them here: leave them out in SQL while the list is short enough for one
        # statement. A long list is filtered below, the answer is the same.
        query = query.where(
            or_(
                col(AsnReservation.job_id).is_(None),
                col(AsnReservation.job_id).not_in(list(jobs_with_cell)),
            )
        )
    result = await session.execute(query)
    now = datetime.now(UTC)
    held = 0
    for row in result.scalars().all():
        if row.job_id is not None and row.job_id in jobs_with_cell:
            continue  # its job still has a reserved cell: the job decides
        row.state = "printed"
        row.state_changed_at = now
        held += 1
    if held:
        await session.flush()
        logger.warning(
            "ASN sweep: %d pending reservation(s) without a reserved cell held as printed", held
        )
    return held


async def settle_asn_reservations(
    session: AsyncSession,
    cell_changes: Sequence[SettledCell],
    cause: SettleCause,
    *,
    undecided: Collection[tuple[UUID, int]] = (),
) -> None:
    """Bring the reservations of the settled ``paperless-asn`` cells in line with the cells.

    The caller passes only cells of source ``ASN_CELL_SOURCE`` (the callers filter on the row they
    already hold, so a settlement without such a cell costs no query), holds the sheet write lock
    and commits: nothing is committed here, so cells and reservations land together or not at all.

    ``undecided`` holds the addresses ``(sheet_id, cell_no)`` of ASN cells the caller looked at and
    left as they are (a sweep spares a young cell of a job that has no row). The reservation of
    such a cell is not "a reservation without a cell" and is not settled with its job.
    """
    if not cell_changes:
        return
    now = datetime.now(UTC)
    by_address: dict[tuple[UUID, int], list[AsnReservation]] = {}
    for found in await _rows_at(session, cell_changes):
        if found.sheet_id is not None and found.cell_no is not None:
            by_address.setdefault((found.sheet_id, found.cell_no), []).append(found)
    handled: set[tuple[str, int]] = set()
    without_reservation = 0
    for cell in cell_changes:
        mine = [
            r for r in by_address.get((cell.sheet_id, cell.cell_no), ()) if _belongs_to(r, cell)
        ]
        if not mine:
            without_reservation += 1
            continue
        for row in mine:
            handled.add((row.connection_id, row.number))
            await _apply(session, row, action_for(row.state, cell.outcome, cause), now)
    outcome_of_job: dict[UUID, set[CellOutcome]] = {}
    for cell in cell_changes:
        if cell.job_id is not None:
            outcome_of_job.setdefault(cell.job_id, set()).add(cell.outcome)
    without_cell = 0
    if outcome_of_job:
        for row in await _pending_of_jobs(session, outcome_of_job):
            if (row.connection_id, row.number) in handled or row.job_id is None:
                continue
            if (row.sheet_id, row.cell_no) in undecided:
                continue  # its cell exists and was left alone: not a reservation without a cell
            without_cell += 1
            outcomes = outcome_of_job[row.job_id]
            # One outcome per job in every caller; a mixed set is read as "may have printed".
            outcome: CellOutcome = next(iter(outcomes)) if len(outcomes) == 1 else "unconfirmed"
            await _apply(session, row, action_for(row.state, outcome, cause), now)
    await session.flush()
    if without_reservation:
        logger.warning(
            "ASN settlement (%s): %d cell(s) without a reservation", cause, without_reservation
        )
    if without_cell:
        logger.warning(
            "ASN settlement (%s): %d reservation(s) of the job without a cell, "
            "settled as its cells",
            cause,
            without_cell,
        )
