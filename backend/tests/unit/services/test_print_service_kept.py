# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Every print path resolves the Kept variant and its direction (1.9.0 P5b, plan Task 10).

A Kept label's direction comes from its facts and the tape (``kept_label_direction``), never from
``resolve_layout`` (which refuses ``across`` on P-touch tape and QL 29). The job stores the final
direction, so a restart, a retry and "Print again" re-render the same label.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from app.printer_backends.exceptions import ContentTypeDataMismatchError
from app.printer_backends.mock_backend import MockPrinterBackend
from app.printer_backends.snmp_helper import PreflightStatus
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.schemas.print_request import PrintOptions, PrintRequest, RawLabelData
from app.services.job_store import MemoryJobStore
from app.services.kept_label import kept_label_direction
from app.services.layout_engine import LayoutEngine
from app.services.print_queue import PrintQueue
from app.services.print_service import PrintService
from PIL import Image, ImageChops

from tests.unit.services.kept_label.conftest import ADDRESS, facts
from tests.unit.services.test_print_service_layout import _PRINTER_ID, _printed, _QueuePrinter

ALONG = LabelOrientation.ALONG
ACROSS = LabelOrientation.ACROSS


def raw(**changes: Any) -> RawLabelData:
    return RawLabelData(kept=facts(**changes), qr_payload=ADDRESS)


def request(**changes: Any) -> PrintRequest:
    return PrintRequest(
        content_type=ContentType.KEPT_LABEL, data=raw(**changes), options=PrintOptions()
    )


def label(**changes: Any) -> LabelData:
    return LabelData(source_app="kept", kept=facts(**changes), qr_payload=ADDRESS)


async def live(
    tape_mm: int,
) -> tuple[PrintService, MockPrinterBackend, MemoryJobStore, PrintQueue]:
    backend = MockPrinterBackend(loaded_tape_mm=tape_mm)
    store = MemoryJobStore()
    queue = PrintQueue([_QueuePrinter(backend)], store=store, engine=LayoutEngine())  # type: ignore[list-item]
    await queue.start()
    svc = PrintService(
        printer_id=_PRINTER_ID,
        backend=backend,
        queue=queue,
        store=store,
        engine=LayoutEngine(),
    )
    return svc, backend, store, queue


async def stored(store: MemoryJobStore, job_id: UUID) -> dict[str, Any]:
    row = await store.get(job_id)
    assert row is not None
    return row.payload


def same(a: Image.Image, b: Image.Image) -> bool:
    return (
        a.size == b.size and ImageChops.difference(a.convert("L"), b.convert("L")).getbbox() is None
    )


@pytest.mark.parametrize(
    ("tape_mm", "changes", "expected"),
    [
        (62, {"style": KeptStyle.KEPT, "orientation": ACROSS}, ACROSS),  # stacked
        (62, {"style": KeptStyle.KEPT, "orientation": ALONG}, ACROSS),  # 62 mm: across only
        (62, {"style": KeptStyle.KEPT, "orientation": None}, ACROSS),
        (29, {"style": KeptStyle.TOWER, "orientation": None}, ACROSS),  # QL 29 across, no refusal
        (29, {"style": KeptStyle.KEPT, "orientation": ACROSS}, ALONG),  # cannot: prints along
        (24, {"style": KeptStyle.TOWER, "orientation": None}, ACROSS),  # PT across, no refusal
        (24, {"style": KeptStyle.KEPT, "orientation": None}, ALONG),
    ],
)
async def test_submit_label_resolves_the_direction_after_the_label_data(
    tape_mm: int, changes: dict[str, Any], expected: LabelOrientation
) -> None:
    svc, backend, store, queue = await live(tape_mm)
    try:
        job_id = await svc.submit_print_job(request(**changes))
        await _printed(backend, 1)
        payload = await stored(store, job_id)
        options = payload["options"]
        assert options["orientation"] == str(expected)
        assert options["layout_preset"] is None
        assert backend.printed_orientations[0] is expected
        assert expected is kept_label_direction(tape_mm, label(**changes))
        # a restart re-renders the same label from the stored payload
        again = queue._rerender_from_db_payload(payload)
        assert same(again, backend.printed_images[0])
    finally:
        await queue.stop()


async def test_a_kept_label_prints_on_ql_29_and_is_not_refused_as_spool_only() -> None:
    svc, backend, store, queue = await live(29)
    try:
        await svc.submit_print_job(request())
        ids = await svc.submit_batch_job([request(), request(name="Hammer")], half_cut=False)
        await _printed(backend, 3)
        assert len(ids) == 2
        assert (await stored(store, ids[0]))["content_type"] == "kept_label"
    finally:
        await queue.stop()


async def test_a_job_that_stores_its_direction_stores_none_for_the_preset() -> None:
    """A Kept label has no QL layout preset: the stored preset is ``None`` on every medium."""
    svc, backend, store, queue = await live(62)
    try:
        job_id = await svc.submit_print_job(
            PrintRequest(
                content_type=ContentType.KEPT_LABEL,
                data=raw(),
                options=PrintOptions(layout_preset=QlLayoutPreset.STANDARD),
            )
        )
        await _printed(backend, 1)
        assert (await stored(store, job_id))["options"]["layout_preset"] is None
    finally:
        await queue.stop()


async def test_a_kept_label_without_facts_is_refused_as_a_mismatch_not_an_attribute_error() -> None:
    svc, _backend, _store, queue = await live(62)
    try:
        bad = PrintRequest(
            content_type=ContentType.KEPT_LABEL,
            data=RawLabelData(qr_payload=ADDRESS, title="x"),
            options=PrintOptions(),
        )
        with pytest.raises(ContentTypeDataMismatchError):
            await svc.submit_print_job(bad)
    finally:
        await queue.stop()


def test_pt_across_is_resolved_without_resolve_layout_refusing_it() -> None:
    """``resolve_layout`` raises for ``across`` on P-touch tape; the Kept direction never asks."""
    from app.printer_backends.exceptions import UnsupportedTapeError
    from app.services.ql_layout import resolve_layout

    with pytest.raises(UnsupportedTapeError):
        resolve_layout(24, ACROSS, None, None)
    assert kept_label_direction(24, label(style=KeptStyle.TOWER)) is ACROSS
    assert kept_label_direction(29, label(style=KeptStyle.TOWER)) is ACROSS


def test_a_stored_direction_the_medium_cannot_print_prints_the_other_and_never_fails() -> None:
    assert kept_label_direction(29, label(orientation=ACROSS)) is ALONG
    assert kept_label_direction(9, label(style=KeptStyle.KEPT, orientation=ACROSS)) is ALONG


# ---------------------------------------------------------------- webhook (deferred)

_DEFERRED_PRINTER = UUID("bbbbbbbb-0000-0000-0000-000000000551")


def deferred_service(tape_mm: int) -> tuple[PrintService, MagicMock, MagicMock, MagicMock]:
    backend = AsyncMock()
    backend.half_cut_supported = False
    backend.preflight_check = AsyncMock(
        return_value=PreflightStatus(
            hr_printer_status="idle", loaded_tape_mm=tape_mm, error_flags=[]
        )
    )
    queue = MagicMock()
    queue.submit_with_id = AsyncMock()
    store = MagicMock()
    store.save_queued = AsyncMock()
    store.set_queued_payload = AsyncMock(return_value=True)
    store.mark_failed_code = AsyncMock(return_value=True)
    svc = PrintService(
        printer_id=_DEFERRED_PRINTER,
        backend=backend,
        queue=queue,
        store=store,
        engine=LayoutEngine(),
    )
    return svc, queue, store, backend


@pytest.mark.parametrize(
    ("tape_mm", "changes", "expected"),
    [
        (29, {"style": KeptStyle.TOWER}, ACROSS),
        (24, {"style": KeptStyle.TOWER}, ACROSS),
        (24, {"style": KeptStyle.KEPT}, ALONG),
        (62, {"style": KeptStyle.KEPT, "orientation": ALONG}, ACROSS),
        (62, {"style": KeptStyle.KEPT}, ACROSS),
        (29, {"style": KeptStyle.KEPT, "orientation": ACROSS}, ALONG),
    ],
)
async def test_complete_deferred_resolves_a_kept_label_on_ql_29_pt_and_ql_62(
    tape_mm: int, changes: dict[str, Any], expected: LabelOrientation
) -> None:
    svc, queue, store, _ = deferred_service(tape_mm)
    await svc.accept_deferred_job(
        raw(**changes),
        content_type=ContentType.KEPT_LABEL,
        source_app="kept",
        api_key_id=None,
        source_ip=None,
    )
    for task in list(svc._deferred):
        await task
    store.mark_failed_code.assert_not_awaited()
    payload = store.set_queued_payload.await_args.args[1]
    assert payload["options"]["orientation"] == str(expected)
    assert payload["options"]["layout_preset"] is None
    assert queue.submit_with_id.await_args.kwargs["orientation"] == str(expected)


async def test_a_deferred_kept_label_ignores_a_stored_layout_wish_for_its_direction() -> None:
    """The facts decide: a wish of ``across`` on a PT tape is not an error and not applied."""
    svc, queue, store, _ = deferred_service(24)
    await svc.accept_deferred_job(
        raw(style=KeptStyle.KEPT),
        content_type=ContentType.KEPT_LABEL,
        source_app="kept",
        api_key_id=None,
        source_ip=None,
        options=PrintOptions(orientation=ACROSS),
    )
    for task in list(svc._deferred):
        await task
    store.mark_failed_code.assert_not_awaited()
    assert queue.submit_with_id.await_args.kwargs["orientation"] == "along"


# ---------------------------------------------------------------- retry, print again


async def test_retry_and_print_again_rerender_a_kept_job_from_the_stored_payload() -> None:
    svc, backend, store, queue = await live(62)
    try:
        job_id = await svc.submit_print_job(request(orientation=ALONG, name="Drill"))
        await _printed(backend, 1)
        payload = await stored(store, job_id)
        assert payload["label_data"]["kept"]["name"] == "Drill"
        assert payload["options"]["orientation"] == "across"  # 62 mm: across only
        assert payload["label_data"]["kept"]["orientation"] == "along"  # the wish is kept
        # retry and "Print again" re-render from the payload alone: the facts and the final
        # direction are in it, so the label is the one that printed
        again = queue._rerender_from_db_payload(payload)
        assert same(again, backend.printed_images[0])
    finally:
        await queue.stop()


async def test_print_again_of_a_job_stored_along_on_ql_62_prints_across() -> None:
    """A job of an earlier rc has ``along`` in its options: the backend turns that batch by
    ``ROTATE_270``, so the across image must be handed over turned the other way."""
    svc, backend, store, queue = await live(62)
    try:
        job_id = await svc.submit_print_job(request(orientation=ALONG, name="Drill"))
        await _printed(backend, 1)
        payload = await stored(store, job_id)
        old = {**payload, "options": {**payload["options"], "orientation": "along"}}
        again = queue._rerender_from_db_payload(old)
        assert same(again.transpose(Image.Transpose.ROTATE_270), backend.printed_images[0])
    finally:
        await queue.stop()
