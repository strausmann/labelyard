# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""One decision by the cell source: how a sheet cell is drawn, fit-checked and previewed (1.9.0 P4,
#151, review 28a, I1 and G2).

An ASN label has a cell design of its own (``app.asn.labels``): its box is the **label**, not the
generic content box, and it is drawn by ``render_asn_cell`` at a module the floor allows. The
generic QR path has no such floor (it asks for one dot per module), so it would draw an ASN label
silently at 0.17 mm modules; **an ASN cell must never reach it**. Every place that draws,
fit-checks or previews a sheet cell asks this module, and the answer is the cell's source
(``paperless-asn``), nothing else:

=====================================  ===========================================================
place                                  what it asks
=====================================  ===========================================================
``print_service.check_item_fits``      :func:`check_fits` (``_check_plan_items``,
                                       ``_check_retry_fits`` and ``_cell_payload`` go through it)
``print_service._render_cell``         :func:`draw`, the box from :func:`cell_box`
``print_service._draw_page``           :func:`cell_box` (also for the page picture)
``sheet_page.render_sheet_page``       :func:`cell_box` and :func:`draw` (the job's PDF)
``sheet_page.render_preview_png``      :func:`cell_box` (where the picture goes)
``cell_label.render_cell_preview``     :func:`cell_box` (the route) and :func:`draw`
=====================================  ===========================================================

Every other source is untouched: :func:`draw` answers ``None``, :func:`check_fits` answers
``False`` and :func:`cell_box` is the content box. Behind all of it the generic path refuses the
source (:func:`refuse_generic`, and the renderer itself), so a place that forgot to ask fails
loudly instead of drawing a label the floor forbids.

**Which sheet types an ASN item is refused on:** a type without QR codes (``allow_qr`` false: a
label without its QR code is not an ASN label, and a QR content type would be mapped to text) and
round cells (the label is a rectangle). Both answer ``content_type_data_mismatch`` for the item
(``qr_payload``) before anything is reserved.
"""

from __future__ import annotations

from app.asn.labels import label_parts, plan_cell, render_asn_cell
from app.asn.settle import ASN_CELL_SOURCE
from app.printer_backends.exceptions import ContentTypeDataMismatchError
from app.schemas.label_data import LabelData
from app.sheets.cell_render import BoxHmm, CellImage, box_px, content_box
from app.sheets.errors import ItemContentMismatchError
from app.sheets.geometry import Geometry, cell_origin


def is_asn_cell(source: str | None) -> bool:
    """Whether a cell with this source is an ASN cell: the one decision, by the source only."""
    return source == ASN_CELL_SOURCE


def cell_box(geometry: Geometry, cell: int, source: str | None) -> BoxHmm:
    """Where a cell's picture goes: the whole label for an ASN cell, the content box (the label
    less its inset) for every other."""
    if is_asn_cell(source):
        x, y = cell_origin(geometry, cell)
        return BoxHmm(x, y, geometry.label_w, geometry.label_h)
    return content_box(geometry, cell)


def refuse_generic(source: str | None, data: LabelData | None = None) -> None:
    """Refuse an ASN cell on the generic path: the cell's source, or a label that says it is an
    ASN label (``source_app``), is never drawn or checked there. Raises
    :class:`ContentTypeDataMismatchError` with ``source`` as the field."""
    if is_asn_cell(source) or (data is not None and data.source_app == ASN_CELL_SOURCE):
        raise ContentTypeDataMismatchError(content_type="qr_one_line", missing_fields=("source",))


def check_fits(
    source: str | None,
    label: LabelData,
    *,
    index: int,
    allow_qr: bool,
    geometry: Geometry,
    render_dpi: int,
) -> bool:
    """The fit check of an ASN cell: ``True`` when it is one and it fits, ``False`` for every other
    source (the caller goes on with the generic check).

    Raises ``AsnLabelDoesNotFitError`` when the label design cannot draw it (``reason`` ``qr`` or
    ``text``), and ``ItemContentMismatchError`` when the sheet type cannot hold an ASN label at all
    (no QR codes, round cells) or the label is not one (the texts differ).
    """
    if not is_asn_cell(source):
        return False
    if not allow_qr or geometry.shape == "round":
        raise ItemContentMismatchError(index, ("qr_payload",))
    try:
        head, number = label_parts(label)
    except ContentTypeDataMismatchError as exc:
        raise ItemContentMismatchError(index, exc.missing_fields) from None
    width, height = box_px(geometry.label_w / 100, geometry.label_h / 100, render_dpi)
    plan_cell(head, number, width, height, render_dpi)
    return True


def draw(
    source: str | None, data: LabelData, box: BoxHmm, dpi: int, *, qr_mask: int | None = None
) -> CellImage | None:
    """The picture of an ASN cell in ``box`` (:func:`cell_box`) at ``dpi``; ``None`` for every
    other source, which the caller draws generically. ``qr_mask`` fixes the mask (a preview), else
    the best one is searched (the job)."""
    if not is_asn_cell(source):
        return None
    width, height = box_px(box.w / 100, box.h / 100, dpi)
    image = render_asn_cell(data, width_px=width, height_px=height, dpi=dpi, qr_mask=qr_mask)
    return CellImage(image, truncated=False)
