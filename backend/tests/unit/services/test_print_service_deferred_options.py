# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A deferred tape job carries print options (1.9.0 P5a, #489).

The per-kind Kept settings (orientation, layout preset) reach the layout the job is rendered
with; ``None`` keeps the tape default. A requested orientation the tape cannot do falls back in
the deferred path and never fails the job; an explicit API request still raises.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from app.printer_backends.exceptions import UnsupportedTapeError
from app.printer_backends.snmp_helper import PreflightStatus
from app.schemas.content_type import ContentType
from app.schemas.label_layout import LabelOrientation, LayoutDefault, QlLayoutPreset
from app.schemas.print_request import PrintOptions, PrintRequest, RawLabelData
from app.services.layout_engine import LayoutEngine
from app.services.print_service import PrintService

_PRINTER_ID = UUID("bbbbbbbb-0000-0000-0000-000000000003")
_RAW = RawLabelData(title="Oat milk", primary_id="1", qr_payload="grcy:p:1")


def _service(tape_mm: int) -> tuple[PrintService, MagicMock, MagicMock, MagicMock]:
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
    engine = MagicMock(wraps=LayoutEngine())
    svc = PrintService(
        printer_id=_PRINTER_ID,
        backend=backend,
        queue=queue,
        store=store,
        engine=engine,
    )
    return svc, queue, store, engine


async def _run(svc: PrintService, options: PrintOptions | None) -> None:
    await svc.accept_deferred_job(
        _RAW,
        content_type=ContentType.QR_TWO_LINES,
        source_app="kept",
        api_key_id=None,
        source_ip=None,
        options=options,
    )
    for task in list(svc._deferred):
        await task


def _completed(store: MagicMock) -> dict[str, Any]:
    payload: dict[str, Any] = store.set_queued_payload.await_args.args[1]
    return payload


@pytest.mark.asyncio
async def test_options_none_keeps_todays_resolution() -> None:
    svc, queue, store, _engine = _service(62)
    await _run(svc, None)
    stored = _completed(store)["options"]
    assert stored["orientation"] == "across"
    assert stored["layout_preset"] == "compact"
    assert queue.submit_with_id.await_args.kwargs["orientation"] == "across"


@pytest.mark.asyncio
async def test_options_along_on_62mm_reach_the_resolved_layout() -> None:
    svc, queue, store, engine = _service(62)
    await _run(svc, PrintOptions(orientation=LabelOrientation.ALONG))
    stored = _completed(store)["options"]
    assert stored["orientation"] == "along"
    assert stored["layout_preset"] is None
    assert queue.submit_with_id.await_args.kwargs["orientation"] == "along"
    assert engine.render.call_args.kwargs["orientation"] is LabelOrientation.ALONG


@pytest.mark.asyncio
async def test_options_non_default_preset_reach_the_layout() -> None:
    svc, _queue, store, engine = _service(62)
    await _run(svc, PrintOptions(layout_preset=QlLayoutPreset.STANDARD))
    stored = _completed(store)["options"]
    assert stored["orientation"] == "across"
    assert stored["layout_preset"] == "standard"
    assert engine.render.call_args.kwargs["preset"] is QlLayoutPreset.STANDARD


@pytest.mark.asyncio
async def test_the_queued_row_and_the_completed_payload_carry_the_options() -> None:
    """The queued row stores them, so a retry can replay the same layout."""
    svc, _queue, store, _engine = _service(62)
    await svc.accept_deferred_job(
        _RAW,
        content_type=ContentType.QR_TWO_LINES,
        source_app="kept",
        api_key_id=None,
        source_ip=None,
        options=PrintOptions(orientation=LabelOrientation.ALONG),
    )
    queued = store.save_queued.await_args.args[0].payload
    assert queued["deferred_options"] == {"orientation": "along", "layout_preset": None}
    for task in list(svc._deferred):
        await task
    assert _completed(store)["deferred_options"] == queued["deferred_options"]
    # no options: the key is absent, the row is as it is today
    svc2, _q2, store2, _e2 = _service(62)
    await _run(svc2, None)
    assert "deferred_options" not in store2.save_queued.await_args.args[0].payload
    # a no-op wish (neither field set) stores nothing either
    svc3, _q3, store3, _e3 = _service(62)
    await _run(svc3, PrintOptions())
    assert "deferred_options" not in store3.save_queued.await_args.args[0].payload


@pytest.mark.asyncio
async def test_across_on_a_pt_tape_falls_back_in_the_deferred_path() -> None:
    svc, queue, store, _engine = _service(24)
    await _run(svc, PrintOptions(orientation=LabelOrientation.ACROSS))
    store.mark_failed_code.assert_not_called()
    assert _completed(store)["options"]["orientation"] == "along"
    assert queue.submit_with_id.await_args.kwargs["orientation"] == "along"


@pytest.mark.asyncio
async def test_explicit_api_request_across_on_pt_still_raises() -> None:
    svc, _queue, _store, _engine = _service(24)
    request = PrintRequest(
        content_type=ContentType.QR_TWO_LINES,
        data=_RAW,
        options=PrintOptions(orientation=LabelOrientation.ACROSS),
    )
    with pytest.raises(UnsupportedTapeError):
        await svc.submit_print_job(request)


@pytest.mark.asyncio
async def test_options_none_still_uses_the_stored_printer_default() -> None:
    svc, _queue, store, _engine = _service(62)
    svc.set_layout_defaults({62: LayoutDefault(orientation=LabelOrientation.ALONG)})
    await _run(svc, None)
    assert _completed(store)["options"]["orientation"] == "along"


@pytest.mark.asyncio
async def test_requested_options_beat_the_stored_default() -> None:
    svc, _queue, store, _engine = _service(62)
    svc.set_layout_defaults({62: LayoutDefault(orientation=LabelOrientation.ALONG)})
    await _run(svc, PrintOptions(orientation=LabelOrientation.ACROSS))
    assert _completed(store)["options"]["orientation"] == "across"


@pytest.mark.asyncio
async def test_options_none_with_a_stored_across_default_on_pt_still_fails() -> None:
    """No wish of ours, so nothing falls back: today's ``unsupported_tape`` stays."""
    svc, queue, store, _engine = _service(24)
    svc.set_layout_defaults({24: LayoutDefault(orientation=LabelOrientation.ACROSS)})
    await _run(svc, None)
    assert store.mark_failed_code.await_args.args[1] == "unsupported_tape"
    queue.submit_with_id.assert_not_called()


@pytest.mark.asyncio
async def test_requested_across_with_a_stored_across_default_on_pt_does_not_fail() -> None:
    svc, queue, store, _engine = _service(24)
    svc.set_layout_defaults({24: LayoutDefault(orientation=LabelOrientation.ACROSS)})
    await _run(svc, PrintOptions(orientation=LabelOrientation.ACROSS))
    store.mark_failed_code.assert_not_called()
    assert queue.submit_with_id.await_args.kwargs["orientation"] == "along"


def test_a_retry_replays_the_stored_layout_wish() -> None:
    from app.api.routes.jobs import _stored_layout_options

    got = _stored_layout_options(
        {"deferred_options": {"orientation": "along", "layout_preset": None}}
    )
    assert got == PrintOptions(orientation=LabelOrientation.ALONG)
    assert _stored_layout_options({}) is None
    assert _stored_layout_options({"deferred_options": {"orientation": "sideways"}}) is None
    # each key on its own: a tampered orientation does not cost a valid preset
    assert _stored_layout_options(
        {"deferred_options": {"orientation": "sideways", "layout_preset": "standard"}}
    ) == PrintOptions(layout_preset=QlLayoutPreset.STANDARD)
