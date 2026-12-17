# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label on the sheet path (1.9.0 P5b, #551, plan Task 9).

The facts reach the cell renderer from the sheet item, the stored cell label and "Print again";
the callers hand the renderer the sheet's geometry so the variant follows the cell; the check
before anything is reserved refuses what the renderer would refuse.
"""

from __future__ import annotations

import io
from dataclasses import asdict
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from app.integrations.kept.label import build_kept_facts
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import LabelData
from app.schemas.print_request import PrintLookupRequest
from app.schemas.sheet_print import SheetItem, SheetRawLabelData
from app.services.page_jobs import PagePayload
from app.sheets import cell_label
from app.sheets.cell_label import cell_label_record
from app.sheets.cell_render import DEFAULT_CELL_RENDERER, CellImage, content_box
from app.sheets.errors import ItemContentMismatchError
from app.sheets.geometry import Geometry
from app.sheets.print_service import (
    ResolvedItem,
    _CellJob,
    _render_cell,
    check_item_fits,
    resolve_items,
)
from app.sheets.reservation import ItemMeta
from app.sheets.sheet_page import SheetCellPayload, SheetPageDetail, render_sheet_page
from PIL import Image

from tests.unit.services.kept_label.conftest import ADDRESS, decode

FACTS = build_kept_facts(
    "thing",
    name="Cordless drill",
    brand="Acme",
    model="D-18",
    place_path=["Kept", "Basement", "Shelf 2"],
    code="K7D2QX",
    style=KeptStyle.KEPT,
    orientation=None,
)


def _geometry(w: int, h: int, radius: int | None = None) -> Geometry:
    return Geometry("A4", 21000, 29700, w, h, 1, 1, w, h, 0, 0, radius, "rectangle")


def _item(**changes: Any) -> SheetItem:
    data = SheetRawLabelData(kept=FACTS, qr_payload=ADDRESS)
    return SheetItem(content_type=ContentType.KEPT_LABEL, data=data, **changes)


def _resolved(label: LabelData) -> ResolvedItem:
    return ResolvedItem(
        label=label,
        content_type=ContentType.KEPT_LABEL,
        meta=ItemMeta(source="kept", purpose="p", ref=None),
        lookup=None,
    )


def _png_decodes(png: bytes) -> list[str]:
    return decode(Image.open(io.BytesIO(png)))


def test_a_sheet_item_may_ask_for_the_kept_label() -> None:
    assert _item().content_type is ContentType.KEPT_LABEL
    lookup = SheetItem(
        content_type=ContentType.KEPT_LABEL,
        lookup=PrintLookupRequest(app="kept", identifier="K7D2QX"),
    )
    assert lookup.lookup is not None


async def test_a_sheet_item_with_kept_facts_prints_through_resolve_items_and_print_again() -> None:
    g = _geometry(7000, 3600)
    box = content_box(g, 1)
    resolved = await resolve_items([_item()], MagicMock(), source_app="kept", allow_qr_for=[True])
    label = resolved[0].label
    assert label.kept == FACTS and resolved[0].content_type is ContentType.KEPT_LABEL
    # what the cell keeps: the label data as the job draws it, the content type asked for
    record = cell_label_record(
        source="kept",
        purpose="Cordless drill",
        ref="K7D2QX",
        content_type=resolved[0].content_type,
        label_data=label.model_dump(mode="json"),
        allow_qr=True,
    )
    assert record["content_type"] == "kept_label"
    assert cell_label.readable(record) is not None
    # "Print again" and the cell preview read the stored label back and draw the same cell
    png = cell_label.render_cell_preview(
        record["label_data"], record["content_type"], box.w / 100, box.h / 100, g
    )
    assert _png_decodes(png) == [ADDRESS]
    # the job's page: the stored cell through render_sheet_page draws it (a PDF, no error)
    detail = SheetPageDetail(
        sheet_id=uuid4(),
        sheet_code="S-1",
        type_key="t",
        type_version_id=uuid4(),
        geometry=asdict(g),
        allow_qr=True,
        cells=[
            SheetCellPayload(
                cell=1,
                content_type=ContentType.KEPT_LABEL,
                label_data=record["label_data"],
                mapped=False,
            )
        ],
        id_cell=None,
        margin_id=None,
        feed_mark=None,
        job_summary={"sheet_code": "S-1", "cell_count": 1},
    )
    payload = PagePayload(
        kind="sheet_page",
        media="A4",
        tray="auto",
        render_dpi=300,
        job_name="s",
        calibration=None,
        detail=detail.model_dump(mode="json"),
    )
    assert render_sheet_page(payload, compress=False).startswith(b"%PDF")


async def test_a_sheet_without_qr_draws_the_kept_label_without_it_and_needs_no_address() -> None:
    no_address = SheetItem(
        content_type=ContentType.KEPT_LABEL, data=SheetRawLabelData(kept=FACTS, qr_payload=None)
    )
    resolved = await resolve_items(
        [no_address], MagicMock(), source_app="kept", allow_qr_for=[False]
    )
    assert resolved[0].label.qr_payload is None
    # a type that cannot draw a code does not draw the address either
    with_address = await resolve_items(
        [_item()], MagicMock(), source_app="kept", allow_qr_for=[False]
    )
    assert with_address[0].label.qr_payload is None
    kept_it = await resolve_items([_item()], MagicMock(), source_app="kept", allow_qr_for=[True])
    assert kept_it[0].label.qr_payload == ADDRESS
    g = _geometry(7000, 3600)
    check_item_fits(
        _resolved(with_address[0].label), 0, allow_qr=False, geometry=g, cell=1, render_dpi=300
    )


def test_check_item_fits_refuses_a_cell_below_10_mm() -> None:
    label = LabelData(source_app="kept", kept=FACTS, qr_payload=ADDRESS)
    check_item_fits(
        _resolved(label), 0, allow_qr=True, geometry=_geometry(2540, 1000), cell=1, render_dpi=300
    )
    with pytest.raises(ItemContentMismatchError) as exc:
        check_item_fits(
            _resolved(label),
            0,
            allow_qr=True,
            geometry=_geometry(2540, 900),
            cell=1,
            render_dpi=300,
        )
    assert exc.value.detail == {"item_index": 0, "missing_fields": ["label_size"]}


def test_check_item_fits_refuses_a_symbol_the_cell_cannot_hold() -> None:
    label = LabelData(
        source_app="kept", kept=FACTS, qr_payload="https://kept.example.invalid/" + "a" * 3000
    )
    with pytest.raises(ItemContentMismatchError) as exc:
        check_item_fits(
            _resolved(label),
            0,
            allow_qr=True,
            geometry=_geometry(7000, 3600),
            cell=1,
            render_dpi=300,
        )
    assert exc.value.detail == {"item_index": 0, "missing_fields": ["qr_payload"]}


class _Spy:
    """A cell renderer that records what it is called with."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def render(self, **kwargs: Any) -> CellImage:
        self.calls.append(kwargs)
        return CellImage(Image.new("1", (10, 10), 1), False)


def test_the_preview_caller_passes_the_geometry_for_a_kept_cell_only() -> None:
    g = _geometry(3810, 2120, 1000)
    box = content_box(g, 1)
    spy = _Spy()
    label = LabelData(source_app="kept", kept=FACTS, qr_payload=ADDRESS)
    _render_cell(spy, box, _CellJob(1, ContentType.KEPT_LABEL, label, 0), 300, g)
    assert spy.calls[0]["geometry"] == g
    plain = _Spy()
    text = LabelData(source_app="t", primary_id="A", title="B")
    _render_cell(plain, box, _CellJob(1, ContentType.TEXT_TWO_LINES, text, 0), 300, g)
    assert "geometry" not in plain.calls[0]  # a renderer that does not know it is not told


def test_the_page_caller_passes_the_geometry_for_a_kept_cell_only() -> None:
    g = _geometry(7000, 3600)
    spy = _Spy()
    label = LabelData(source_app="kept", kept=FACTS, qr_payload=ADDRESS)
    plain_label = LabelData(source_app="t", primary_id="A", title="B")
    detail = SheetPageDetail(
        sheet_id=uuid4(),
        sheet_code="S-1",
        type_key="t",
        type_version_id=uuid4(),
        geometry=asdict(g),
        allow_qr=True,
        cells=[
            SheetCellPayload(
                cell=1,
                content_type=ContentType.KEPT_LABEL,
                label_data=label.model_dump(mode="json"),
                mapped=False,
            )
        ],
        id_cell=None,
        margin_id=None,
        feed_mark=None,
        job_summary={"sheet_code": "S-1", "cell_count": 1},
    )
    payload = PagePayload(
        kind="sheet_page",
        media="A4",
        tray="auto",
        render_dpi=300,
        job_name="s",
        calibration=None,
        detail=detail.model_dump(mode="json"),
    )
    render_sheet_page(payload, spy, compress=False)
    assert spy.calls[0]["geometry"] == g
    other = detail.model_copy(
        update={
            "cells": [
                SheetCellPayload(
                    cell=1,
                    content_type=ContentType.TEXT_TWO_LINES,
                    label_data=plain_label.model_dump(mode="json"),
                    mapped=False,
                )
            ]
        }
    )
    again = payload.model_copy(update={"detail": other.model_dump(mode="json")})
    plain_spy = _Spy()
    render_sheet_page(again, plain_spy, compress=False)
    assert "geometry" not in plain_spy.calls[0]


def test_a_rounded_cell_prints_the_variant_of_the_cell_through_the_job_path() -> None:
    """The job draws with the cell's geometry: the 38.1 x 21.2 cell with a 10 mm radius keeps its
    two-line label; without the geometry the same call would draw the QR and code only."""
    g = _geometry(3810, 2120, 1000)
    box = content_box(g, 1)
    label = LabelData(source_app="kept", kept=FACTS, qr_payload=ADDRESS)
    args: dict[str, Any] = {
        "box_w_mm": box.w / 100,
        "box_h_mm": box.h / 100,
        "dpi": 300,
        "content_type": ContentType.KEPT_LABEL,
        "data": label,
    }
    with_cell = DEFAULT_CELL_RENDERER.render(**args, geometry=g).image
    bare = DEFAULT_CELL_RENDERER.render(**args).image
    assert with_cell.tobytes() != bare.tobytes()
    assert decode(with_cell) == [ADDRESS]


# ---------------------------------------------------------------------------- preview = print

PREVIEW_CASES = [
    ("a4_24", (7000, 3600), None, True),
    ("a4_24_no_qr", (7000, 3600), None, False),
    ("letter_30", (6670, 2540), None, True),
    ("a4_40", (4570, 2540), None, True),
    ("a4_65", (3810, 2120), None, True),
    ("a4_65_rounded", (3810, 2120), 1000, True),
    ("a4_65_rounded_no_qr", (3810, 2120), 1000, False),
    ("a4_189", (2540, 1000), None, True),
    ("portrait", (6350, 8890), None, True),
]


async def _print_image(g: Geometry, allow_qr: bool) -> Image.Image:
    box = content_box(g, 1)
    resolved = await resolve_items(
        [_item()], MagicMock(), source_app="kept", allow_qr_for=[allow_qr]
    )
    return DEFAULT_CELL_RENDERER.render(
        box_w_mm=box.w / 100,
        box_h_mm=box.h / 100,
        dpi=300,
        content_type=ContentType.KEPT_LABEL,
        data=resolved[0].label,
        geometry=g,
    ).image


@pytest.mark.parametrize(("name", "cell", "radius", "allow_qr"), PREVIEW_CASES)
async def test_the_inbox_cell_preview_draws_the_cell_the_print_draws(
    name: str, cell: tuple[int, int], radius: int | None, allow_qr: bool
) -> None:
    """The inbox preview (``_for_cell`` + ``_draw_cell`` with the medium's geometry, as the route
    calls them) and the print (``resolve_items`` + the renderer) give the same picture, on the
    rounded cell near a threshold and on a sheet type without a QR code."""
    from app.api.routes.inbox_preview import Medium, _draw_cell, _for_cell

    g = _geometry(*cell, radius)
    box = content_box(g, 1)
    medium = Medium(MagicMock(), cell_mm=(box.w / 100, box.h / 100), allow_qr=allow_qr, geometry=g)
    label = LabelData(source_app="kept", kept=FACTS, qr_payload=ADDRESS).model_dump(mode="json")
    shown = _for_cell(label, ContentType.KEPT_LABEL, medium)
    assert medium.cell_mm is not None
    png = _draw_cell(shown, ContentType.KEPT_LABEL, *medium.cell_mm, medium.geometry)
    previewed = Image.open(io.BytesIO(png)).convert("L")
    printed = (await _print_image(g, allow_qr)).convert("L")
    assert previewed.size == printed.size, name
    assert previewed.tobytes() == printed.tobytes(), name
    assert (decode(previewed) == [ADDRESS]) is allow_qr, name


async def test_the_preview_without_the_geometry_would_draw_another_cell() -> None:
    """The counter-test's premise: the rounded cell differs with and without the geometry."""
    g = _geometry(3810, 2120, 1000)
    box = content_box(g, 1)
    label = LabelData(source_app="kept", kept=FACTS, qr_payload=ADDRESS).model_dump(mode="json")
    from app.api.routes.inbox_preview import _draw_cell

    with_cell = _draw_cell(label, ContentType.KEPT_LABEL, box.w / 100, box.h / 100, g)
    bare = _draw_cell(label, ContentType.KEPT_LABEL, box.w / 100, box.h / 100)
    assert with_cell != bare
