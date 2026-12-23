# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""PrintQueue muss store.mark_* bei jeder State-Transition aufrufen.

Tests verwenden die echte PrintQueue-Signatur:
    PrintQueue(printers=[...], on_state_change=None, store=store)

Der Worker bridget dataclass-Job.id (str) via UUID(job.id) an den Store.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from app.services.job_store import MemoryJobStore
from app.services.print_queue import PrintQueue
from PIL import Image

# Stabile Printer-UUID für alle Tests in diesem Modul
_PRINTER_ID = UUID("cccccccc-0000-0000-0000-000000000001")


def _make_printer(printer_id: UUID = _PRINTER_ID) -> MagicMock:
    """Erstellt einen schnellen Fake-Printer der print_image sofort beendet."""
    printer = MagicMock()
    printer.id = printer_id
    printer.print_image = AsyncMock(return_value=None)
    return printer


def _sample_image() -> Image.Image:
    return Image.new("1", (300, 76))


@pytest.mark.asyncio
async def test_printqueue_constructor_accepts_store() -> None:
    """PrintQueue.__init__ muss store=JobStore annehmen und in _store ablegen."""
    store = MemoryJobStore()
    queue = PrintQueue(
        printers=[_make_printer()],
        store=store,
    )
    assert queue._store is store


@pytest.mark.asyncio
async def test_printqueue_calls_mark_printing_then_mark_done() -> None:
    """Worker muss store.mark_printing dann store.mark_done bei Erfolg aufrufen."""
    store = AsyncMock(spec=MemoryJobStore)
    # Recovery in start() ruft mark_interrupted + list_pending auf — konfigurieren
    # damit start() sauber durchläuft ohne TypeError bei > 0-Vergleich.
    store.mark_interrupted.return_value = 0
    store.list_pending.return_value = []
    printer = _make_printer()
    queue = PrintQueue(
        printers=[printer],
        store=store,
    )
    await queue.start()
    try:
        job_id = await queue.submit(_PRINTER_ID, _sample_image(), tape_mm=12)
        await queue.wait_for_job(job_id, timeout_s=5)
    finally:
        await queue.stop()

    # job.id ist str — Store-Calls bekommen UUID(job_id)
    expected_uuid = UUID(job_id)
    store.mark_printing.assert_awaited_once_with(expected_uuid)
    store.mark_done.assert_awaited_once_with(expected_uuid)
    store.mark_failed.assert_not_awaited()


@pytest.mark.asyncio
async def test_printqueue_calls_mark_failed_on_printer_error() -> None:
    """Worker muss store.mark_failed aufrufen wenn printer.print_image wirft."""
    from app.printer_backends.exceptions import PrinterError

    store = AsyncMock(spec=MemoryJobStore)
    # Recovery in start() konfigurieren — kein Absturz bei > 0-Vergleich
    store.mark_interrupted.return_value = 0
    store.list_pending.return_value = []
    printer = _make_printer()
    printer.print_image = AsyncMock(side_effect=PrinterError("tape_empty"))
    queue = PrintQueue(
        printers=[printer],
        store=store,
    )
    await queue.start()
    try:
        job_id = await queue.submit(_PRINTER_ID, _sample_image(), tape_mm=12)
        await queue.wait_for_job(job_id, timeout_s=5)
    finally:
        await queue.stop()

    expected_uuid = UUID(job_id)
    store.mark_printing.assert_awaited_once_with(expected_uuid)
    store.mark_failed.assert_awaited_once()
    # erstes Argument des einzigen Calls muss die richtige UUID sein
    actual_uuid = store.mark_failed.call_args.args[0]
    assert actual_uuid == expected_uuid
    store.mark_done.assert_not_awaited()


@pytest.mark.asyncio
async def test_stop_records_a_cut_off_print_as_outcome_unknown_in_db() -> None:
    """stop() persists a job that was still PRINTING as ``failed_restart``, not as ``failed``.

    The hub cut the job off while it was sent: the printer may have printed it. ``failed`` would
    say "nothing was printed" (and a user would print it again); ``failed_restart`` is what the
    restart recovery writes for the same job after a crash (``mark_printing_as_failed_restart``),
    so the record does not depend on whether the hub ended cleanly or was killed. The in-memory
    job still ends FAILED with ``error_code='shutdown'``: its waiters get an answer at once.
    """
    import asyncio

    store = AsyncMock(spec=MemoryJobStore)
    # Recovery in start() konfigurieren — kein Absturz bei > 0-Vergleich
    store.mark_interrupted.return_value = 0
    store.list_pending.return_value = []

    # Printer der nie fertig wird — blockiert den Worker im print_image-Aufruf
    # bis der Test stop() aufruft und der Task gecancelled wird.
    printer = _make_printer()

    async def _blocking_print(*_args: object, **_kwargs: object) -> None:
        await asyncio.sleep(60)  # blockiert bis CancelledError via stop()

    printer.print_image = _blocking_print

    queue = PrintQueue(printers=[printer], store=store)
    await queue.start()

    job_id = await queue.submit(_PRINTER_ID, _sample_image(), tape_mm=12)

    # Kurz warten bis der Worker den Job in PRINTING übernommen hat.
    from app.services.job_lifecycle import JobState as InMemState

    for _ in range(50):
        job = await queue.get(job_id)
        if job.state == InMemState.PRINTING:
            break
        await asyncio.sleep(0.05)
    else:
        pytest.fail("Job erreichte PRINTING-State nicht innerhalb der Wartezeit")

    # stop() cancels the worker; the job that was being sent is recorded as outcome unknown.
    await queue.stop(timeout_s=0.1)

    expected_uuid = UUID(job_id)
    # The code the job page already words as "it may or may not have printed" (``outcome_unknown``).
    store.mark_failed_restart.assert_awaited_once_with(expected_uuid, "outcome_unknown: shutdown")
    failed = [c for c in store.mark_failed.call_args_list if c.args[0] == expected_uuid]
    assert not failed, f"a cut-off print was recorded as definitely failed: {failed}"
