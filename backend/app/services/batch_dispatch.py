# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Batch-Dispatcher: orchestriert POST /api/v1/print/{slug}/batch.

Phase 1k.1a Task 17: tape-consistency-Check entfernt, weil tape-unabhängige
ContentTypes gemischte ContentTypes pro Batch erlauben — alle Items rendern
auf der gleichen loaded_tape_mm (wird 1x via Preflight von PrintService gelesen).
MixedTapeSizesError + _validate_item_get_tape_mm vollständig entfernt.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from app.config import get_settings
from app.schemas.print_request import PrintRequest
from app.services.print_queue import MAX_LABELS_PER_TAPE_JOB

if TYPE_CHECKING:
    from app.services.print_queue import PrintQueue
    from app.services.print_service import PrintService


ItemDataSource = Literal["fresh", "stored", "snapshot", "snapshot_fallback"]
"""Where the data of a label came from (``JOB_DATA_SOURCES`` of the jobs table)."""


@dataclass(frozen=True)
class BatchItemMeta:
    """Source facts of one batch item, for a batch the print inbox submits (P3, B42).

    Internal: the public ``/batch`` schema has no such field. ``source_app`` and ``item_ref`` go
    into the job payload (``label_data.source_app`` and ``payload.item_ref``) instead of
    ``manual``; ``data_source`` is stored on every job row of the item.
    """

    source_app: str
    item_ref: str | None
    data_source: ItemDataSource
    from_lookup: bool = False
    """The data comes from a lookup source (also when this print used its snapshot): a spool
    layout without spool data then falls back to ``spool_basic`` as on ``/batch`` (#503)."""


async def dispatch_batch(
    *,
    service: PrintService,
    items: list[PrintRequest],
    half_cut: bool = False,
    run_id: UUID | None = None,
    label_ids: list[UUID] | None = None,
    queue: PrintQueue | None = None,
    printer_id: UUID | None = None,
    api_key_id: UUID | None = None,
    source_ip: str | None = None,
    item_meta: Sequence[BatchItemMeta] | None = None,
) -> list[UUID]:
    """Submit a batch of mixed-ContentType print requests.

    Phase 1k.1a: tape consistency check entfernt — alle Items rendern auf der
    gleichen loaded_tape_mm. PrintService.submit_batch_job erledigt Preflight,
    Render und Job-Persistenz.

    Args:
        service: PrintService-Instanz für den Ziel-Drucker.
        items: Liste von PrintRequest-Objekten (mindestens einer).
        half_cut: Half-Cut zwischen Labels aktivieren (Standard: False).
        queue, printer_id, api_key_id: with a queue, the batch first claims a place under the
            queued-run caps (263-76, ``LABELYARD_MAX_QUEUED_RUNS_PER_PRINTER`` / ``…_PER_KEY``)
            before anything is looked up, drawn or stored; a submit that fails gives it back.
            ``api_key_id`` and ``source_ip`` are stored on every job row (#294).
        item_meta: one entry per item (internal, keyword only): the source app, reference and
            data source of an inbox line; ``None`` for a public batch.

    Returns:
        list[UUID]: Job-IDs aller eingereihten Print-Jobs.

    Raises:
        ValueError: items ist leer.
            Or ``item_meta`` has another length than ``items``.
        TooManyQueuedRunsError: the printer or the key has no queued-run place left.
    """
    if not items:
        msg = "Batch must contain at least one item."
        raise ValueError(msg)
    if item_meta is not None and len(item_meta) != len(items):
        msg = "item_meta must have one entry per item."
        raise ValueError(msg)
    # A public batch names no item_meta at all, so its call is the one it always was.
    extra: dict[str, Any] = {} if item_meta is None else {"item_meta": item_meta}
    if queue is None or printer_id is None:
        return await service.submit_batch_job(
            items,
            half_cut=half_cut,
            run_id=run_id,
            label_ids=label_ids,
            api_key_id=api_key_id,
            source_ip=source_ip,
            **extra,
        )
    settings = get_settings()
    labels = sum(max(1, int(item.options.copies)) for item in items)
    slot = queue.claim_run_slot(
        printer_id,
        api_key_id,
        per_printer=settings.max_queued_runs_per_printer,
        per_key=settings.max_queued_runs_per_key,
        # Only a run of more than one sub-job waits for a confirmation (#277).
        may_hold=labels > MAX_LABELS_PER_TAPE_JOB,
    )
    try:
        return await service.submit_batch_job(
            items,
            half_cut=half_cut,
            run_id=run_id,
            label_ids=label_ids,
            slot=slot,
            api_key_id=api_key_id,
            source_ip=source_ip,
            **extra,
        )
    finally:
        queue.release_run_slot(slot)  # a no-op once the run took the claim over
