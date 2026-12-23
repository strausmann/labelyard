# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What was printed on a sheet cell (#248, design 8.1): the stored label, its bound, its summary
and its preview.

The reservation writes ``sheet_cells.label`` from the item it reserves the cell for: source, ref,
purpose, the content type the cell draws (already mapped for the sheet type), the **whole** label
data (``items`` and ``swatch`` included, so "Print again" can rebuild a listing or a swatch
label) and the layout (the content type asked for and whether it was mapped). Never an image.

The label is bounded to :data:`CELL_LABEL_MAX_BYTES` as compact JSON; a larger one is refused
where ``check_item_fits`` runs, before anything is reserved. One function builds the record for
the check and for the reservation, so what is checked is what is stored.
"""

from __future__ import annotations

import io
import json
from typing import Any, Final

from PIL import Image
from pydantic import ValidationError

from app.asn.labels import AsnLabelDoesNotFitError
from app.asn.settle import ASN_CELL_SOURCE
from app.schemas.content_type import ContentType, is_spool_label
from app.schemas.label_data import LabelData
from app.sheets import cell_dispatch
from app.sheets.cell_render import (
    DEFAULT_CELL_RENDERER,
    BoxHmm,
    QrDoesNotFitError,
    box_px,
    map_content_type,
)
from app.sheets.errors import CellLabelTooLargeError
from app.sheets.geometry import Geometry
from app.sheets.text import sanitise_text

CELL_LABEL_MAX_BYTES: Final = 4096
"""The largest stored label per cell, as compact UTF-8 JSON (design 8.1)."""

PREVIEW_DPI: Final = 300
"""The resolution of a cell preview: the cell's content box at this dpi."""

FINE_DPI: Final = 600
"""The resolution a too dense code is drawn at before the preview reduces it."""

SUMMARY_MAX: Final = 120
"""The longest first line in a sheet answer's cell summary."""


def cell_label_record(
    *,
    source: str,
    purpose: str | None,
    ref: str | None,
    content_type: ContentType | str,
    label_data: dict[str, Any],
    allow_qr: bool,
    drawn: tuple[str, bool] | None = None,
    fallback: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The label stored on a cell for an item asking for ``content_type`` on a type with
    ``allow_qr``: the content type the cell draws, the label data as the job draws it, the
    layout. ``drawn`` (content type, mapped) is a retry's stored decision: it is kept instead of
    mapping again, because the retry prints the stored cells as they are."""
    requested = ContentType(content_type)
    if drawn is None:
        shown, mapped = map_content_type(requested, allow_qr)
    else:
        shown, mapped = ContentType(drawn[0]), drawn[1]
    layout: dict[str, Any] = {"requested_content_type": requested.value, "mapped": mapped}
    if fallback is not None:
        layout["content_type_fallback"] = fallback  # #503: the spool layout asked for, and why
    return {
        "source": source,
        "ref": ref,
        "purpose": purpose,
        "content_type": shown.value,
        "label_data": label_data,
        "layout": layout,
    }


def label_bytes(record: dict[str, Any]) -> int:
    """The size of ``record`` as compact UTF-8 JSON, the form the bound counts."""
    text = json.dumps(record, separators=(",", ":"), ensure_ascii=False)
    return len(text.encode("utf-8"))


def check_size(record: dict[str, Any], index: int) -> None:
    """Refuse the item ``index`` whose stored label would exceed the bound (422)."""
    if label_bytes(record) > CELL_LABEL_MAX_BYTES:
        raise CellLabelTooLargeError(index, CELL_LABEL_MAX_BYTES)


def readable(label: Any) -> dict[str, Any] | None:
    """``label`` when it is a stored label the hub can show and draw, else ``None``.

    A row written by a later or a broken version (no ``label_data`` object, label data the
    label model refuses, an unknown content type) reads as "not recorded" instead of failing.
    """
    if not isinstance(label, dict):
        return None
    data = label.get("label_data")
    content_type = label.get("content_type")
    if not isinstance(data, dict) or not isinstance(content_type, str):
        return None
    try:
        ContentType(content_type)
        LabelData.model_validate(data)
    except (ValueError, ValidationError):
        return None
    return label


def _text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    try:
        return sanitise_text(value[: 4 * SUMMARY_MAX], max_len=4 * SUMMARY_MAX)[:SUMMARY_MAX]
    except ValueError:
        return ""


def _is_spool_value(content_type: str) -> bool:
    """Whether ``content_type`` is one of the three spool label values (``spool_kind``)."""
    try:
        return is_spool_label(ContentType(content_type))
    except ValueError:
        return False


def summary_of(label: dict[str, Any] | None) -> tuple[str, str] | None:
    """``(first line, content type)`` of a stored label, ``None`` without one.

    The first line is what the renderer draws first: the primary id, else the title (a swatch
    label: the spool's title). Never the QR payload.
    """
    if not isinstance(label, dict):
        return None
    data = label.get("label_data")
    data = data if isinstance(data, dict) else {}
    content_type = label.get("content_type")
    content_type = content_type if isinstance(content_type, str) else ""
    swatch = data.get("swatch")
    if _is_spool_value(content_type) and isinstance(swatch, dict):
        # what the spool label draws first: its title, else the spool number
        title = _text(swatch.get("title"))
        return title or f"#{swatch.get('spool_id')}", content_type
    first = next((t for t in map(_text, (data.get("primary_id"), data.get("title"))) if t), "")
    return first, content_type


def _draw(
    data: LabelData,
    kind: ContentType,
    box_w_mm: float,
    box_h_mm: float,
    dpi: int,
    geometry: Geometry | None,
) -> Image.Image:
    extra: dict[str, Any] = {"geometry": geometry} if kind is ContentType.KEPT_LABEL else {}
    return DEFAULT_CELL_RENDERER.render(
        box_w_mm=box_w_mm, box_h_mm=box_h_mm, dpi=dpi, content_type=kind, data=data, **extra
    ).image


def render_cell_preview(
    label_data: dict[str, Any],
    content_type: str,
    box_w_mm: float,
    box_h_mm: float,
    geometry: Geometry | None = None,
    source: str | None = None,
) -> bytes:
    """The stored label drawn into the cell's content box at :data:`PREVIEW_DPI`, as a PNG.

    CPU work: the route runs it under the render slots, never on the event loop. The caller
    passes the label data a viewer may see (the QR payload already chosen for them).
    ``geometry`` is the sheet's: the Kept label chooses its variant by the cell, not its box.

    ``source`` is the cell's source (``None``: not a cell of a sheet, the inbox's picture). An ASN
    cell (``paperless-asn``) is drawn by its own design and the box passed is the **label**
    (``cell_dispatch.cell_box``); the generic path refuses that source and every label that says
    it is an ASN label.
    """
    data = LabelData.model_validate(label_data)
    if (
        source is not None
        and not cell_dispatch.is_asn_cell(source)
        and cell_dispatch.is_asn_cell(data.source_app)
    ):
        # A cell stored before the dispatch by source whose label alone kept the ASN name (an
        # inbox line that named it): an ordinary label, as the inbox stores it now.
        data = data.model_copy(update={"source_app": "manual"})
    kind = ContentType(content_type)
    size = box_px(box_w_mm, box_h_mm, PREVIEW_DPI)
    image: Image.Image
    if cell_dispatch.is_asn_cell(source):
        return _asn_preview(data, box_w_mm, box_h_mm, size)
    cell_dispatch.refuse_generic(source, data)
    try:
        image = _draw(data, kind, box_w_mm, box_h_mm, PREVIEW_DPI, geometry)
    except QrDoesNotFitError:
        # A code printed at the job's resolution can be too dense for the preview's: draw it
        # at the finest print resolution and reduce it, so the preview is never stricter than
        # the print (Codex and Copilot on #461).
        fine = _draw(data, kind, box_w_mm, box_h_mm, FINE_DPI, geometry)
        image = fine.convert("L").resize(size, Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _asn_preview(data: LabelData, box_w_mm: float, box_h_mm: float, size: tuple[int, int]) -> bytes:
    """The picture of an ASN cell: its own design in the label box, at the preview's resolution,
    or at the finest print resolution and reduced when the symbol is too fine for the preview's
    (the same rule as the generic cells). A label that the design refuses at the finest
    resolution too raises ``AsnLabelDoesNotFitError``, a ``ContentTypeDataMismatchError``.

    The picture is made at 300 dpi whatever the printer's resolution, like the spool cells'
    (re-review 28a, N2): whether a text fits is not monotone in the resolution (ten capital ``A``
    fit at 300 dpi and not at 600), so a cell printed at 300 dpi whose text fits only there
    answers ``cell_preview_unavailable`` when the picture falls back to 600 dpi. The print itself
    is decided at the page job's own resolution."""
    box = BoxHmm(0, 0, round(box_w_mm * 100), round(box_h_mm * 100))
    drawn = None
    try:
        drawn = cell_dispatch.draw(ASN_CELL_SOURCE, data, box, PREVIEW_DPI)
    except AsnLabelDoesNotFitError:
        fine = cell_dispatch.draw(ASN_CELL_SOURCE, data, box, FINE_DPI)
        if fine is None:  # the source is the ASN source: never reached, never an ``assert``
            raise AssertionError("the ASN source was not drawn by its own design") from None
        image = fine.image.convert("L").resize(size, Image.Resampling.LANCZOS)
    else:
        if drawn is None:
            raise AssertionError("the ASN source was not drawn by its own design")
        image = drawn.image
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()
