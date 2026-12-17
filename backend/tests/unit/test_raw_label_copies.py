# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Every copy of raw label data into a ``LabelData`` carries every field (1.9.0 P5b, #551).

The copies used to be hand-written field lists, and each one forgot a field once (``swatch``
in the deferred job, then ``kept``). They now share ``label_from_raw``; this test sets **every**
field of ``RawLabelData`` to a non-default value and asks each copy for it, so a field added
later that a copy misses fails here by name.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

from app.inbox.snapshot import snapshot_to_label
from app.integrations.kept.label import build_kept_facts
from app.printer_backends.snmp_helper import PreflightStatus
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import LabelData
from app.schemas.print_request import PrintRequest, RawLabelData, RawListingItem, label_from_raw
from app.schemas.sheet_print import SheetItem, SheetRawLabelData
from app.schemas.spool_swatch import SpoolSwatch
from app.services.layout_engine import LayoutEngine
from app.services.print_service import PrintService
from app.sheets.print_service import resolve_items

FILLED: dict[str, Any] = {
    "title": "A title",
    "primary_id": "A primary",
    "qr_payload": "https://x.example.invalid/q",
    "secondary": ("one", "two"),
    "items": (RawListingItem(item="row", qr_payload="https://x.example.invalid/r"),),
    "swatch": SpoolSwatch(spool_id=12, vendor="TecBears"),
    "kept": build_kept_facts(
        "place",
        name="Shelf",
        brand=None,
        model=None,
        place_path=["Garage"],
        code="6TV3WX",
        style=KeptStyle.TOWER,
        orientation=None,
    ),
}


def _raw() -> RawLabelData:
    return RawLabelData(**FILLED)


def _assert_all_fields(label: LabelData) -> None:
    for name in RawLabelData.model_fields:
        assert name in FILLED, f"{name}: add a non-default value for the new field to FILLED"
        got, want = getattr(label, name), getattr(_raw(), name)
        if name == "items":  # the label's row type is the raw row's parent
            got, want = [i.model_dump() for i in got], [i.model_dump() for i in want]
        assert got == want, f"the copy lost {name!r}"


def _service() -> tuple[PrintService, MagicMock]:
    backend = AsyncMock()
    backend.half_cut_supported = False
    backend.preflight_check = AsyncMock(
        return_value=PreflightStatus(hr_printer_status="idle", loaded_tape_mm=62, error_flags=[])
    )
    queue = MagicMock()
    queue.submit_with_id = AsyncMock()
    store = MagicMock()
    store.save_queued = AsyncMock()
    store.set_queued_payload = AsyncMock(return_value=True)
    store.mark_failed_code = AsyncMock(return_value=True)
    svc = PrintService(
        printer_id=UUID("bbbbbbbb-0000-0000-0000-000000000005"),
        backend=backend,
        queue=queue,
        store=store,
        engine=MagicMock(wraps=LayoutEngine()),
    )
    return svc, store


def test_label_from_raw_copies_every_field() -> None:
    _assert_all_fields(label_from_raw(_raw(), source_app="x"))


def test_the_snapshot_copy_carries_every_field() -> None:
    _assert_all_fields(snapshot_to_label(_raw(), source_app="x"))


async def test_the_request_copy_carries_every_field() -> None:
    svc, _store = _service()
    request = PrintRequest(content_type=ContentType.QR_TWO_LINES, data=_raw())
    _assert_all_fields(await svc._resolve_label_data(request, source_app="x"))


async def test_the_deferred_job_copy_carries_every_field() -> None:
    svc, store = _service()
    await svc.accept_deferred_job(
        _raw(),
        content_type=ContentType.QR_TWO_LINES,
        source_app="x",
        api_key_id=None,
        source_ip=None,
    )
    stored = store.save_queued.await_args.args[0].payload["label_data"]
    _assert_all_fields(LabelData.model_validate(stored))
    for task in list(svc._deferred):
        await task


async def test_the_sheet_copy_carries_every_field() -> None:
    item = SheetItem(content_type=ContentType.QR_TWO_LINES, data=SheetRawLabelData(**FILLED))
    resolved = await resolve_items([item], MagicMock(), source_app="x")
    _assert_all_fields(resolved[0].label)


def test_a_new_raw_field_is_noticed() -> None:
    """A raw field missing from FILLED fails here, by name, before a copy can lose it."""
    assert set(RawLabelData.model_fields) == set(FILLED)
