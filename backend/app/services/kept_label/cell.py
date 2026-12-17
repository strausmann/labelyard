# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label on a sheet cell (1.9.0 P5b, #551, spec 5.4).

The variant is chosen from the **cell** (``geometry.label_w`` x ``geometry.label_h``), not from
the content box the renderer draws into: the inset depends on the corner radius, so a rounded
cell keeps the variant its size asks for. Without a geometry the cell is the box plus the base
inset on every side.

Six variants (``kept_cell_3``, ``kept_cell_2``, ``qr_and_code``, ``headline_cell``,
``kind_bar_cell``, ``tower_cell``) are drawn here at the job's dpi from the mockup's proportions;
the QR code is the sheet's (whole device pixels, four quiet modules inside its square, never
resampled). ``classic_cell`` is the rc.2 cell label: the lines of the facts through the generic
fractions path, exactly as the P4 sheet mapping drew them.

An explicit ``across`` draws the variant of the cell turned by 90 degrees (the canvas is the
content box swapped) and turns the image clockwise into the cell; a sheet is stuck by hand, so
the turn is allowed here and nowhere else (spec 5.5).
"""

from __future__ import annotations

from typing import Final

from PIL import Image, ImageDraw, ImageFont

from app.integrations.kept.codes import printed_code
from app.integrations.kept.styles import Medium, Variant, resolve_variant
from app.schemas.content_type import ContentType
from app.schemas.label_data import KeptFacts
from app.schemas.label_layout import LabelOrientation
from app.services.kept_label import draw
from app.services.kept_label.kind_bar import paint_bar
from app.services.kept_label.plain import classic_cell_request
from app.services.kept_label.stacked import name_lines, path_lines
from app.sheets.cell_render import QrDoesNotFitError, box_px, build_qr
from app.sheets.geometry import Geometry

#: The inset a content box has on a square-cornered cell (hundredths of a mm): added back when no
#: geometry is known (``cell_render._BASE_INSET_HMM``).
_BASE_INSET_HMM: Final = 100
#: How a turned cell is drawn into the cell: clockwise (the mockup's choice).
TURN: Final = Image.Transpose.ROTATE_270
_MIN_EM_MM: Final = 2.5  # print-feasibility: the smallest text


def medium_of_cell(box_w_mm: float, box_h_mm: float, geometry: Geometry | None) -> Medium:
    """The medium of a sheet cell: its own size, never the content box's."""
    if geometry is not None:
        return Medium("cell", cell_w_hmm=geometry.label_w, cell_h_hmm=geometry.label_h)
    return Medium(
        "cell",
        cell_w_hmm=round(box_w_mm * 100) + 2 * _BASE_INSET_HMM,
        cell_h_hmm=round(box_h_mm * 100) + 2 * _BASE_INSET_HMM,
    )


def cell_variant(
    facts: KeptFacts,
    direction: LabelOrientation | None,
    box_w_mm: float,
    box_h_mm: float,
    geometry: Geometry | None,
) -> Variant:
    """The variant that draws ``facts`` in this cell (pure). Raises ``VariantUnavailable`` for a
    cell below 10 mm."""
    return resolve_variant(
        facts.style, direction, facts.kind, medium_of_cell(box_w_mm, box_h_mm, geometry)
    )


def render_kept_cell(
    facts: KeptFacts,
    qr_payload: str | None,
    box_w_mm: float,
    box_h_mm: float,
    dpi: int,
    direction: LabelOrientation | None,
    *,
    allow_qr: bool,
    geometry: Geometry | None,
    qr_mask: int | None = None,
) -> Image.Image:
    """The Kept label of ``facts`` in a content box of ``box_w_mm`` x ``box_h_mm`` at ``dpi``,
    1-bit, exactly the box (:func:`draw_kept_cell` without the ``truncated`` flag)."""
    return draw_kept_cell(
        facts,
        qr_payload,
        box_w_mm,
        box_h_mm,
        dpi,
        direction,
        allow_qr=allow_qr,
        geometry=geometry,
        qr_mask=qr_mask,
    )[0]


def draw_kept_cell(
    facts: KeptFacts,
    qr_payload: str | None,
    box_w_mm: float,
    box_h_mm: float,
    dpi: int,
    direction: LabelOrientation | None,
    *,
    allow_qr: bool,
    geometry: Geometry | None,
    qr_mask: int | None = None,
) -> tuple[Image.Image, bool]:
    """The Kept label of ``facts`` and whether text was shortened to fit (the sheet answer's
    ``truncated``): a line ending in ``…`` or a line left out for want of room. Classic reports
    what the generic layout reports, as rc.2 did.

    ``allow_qr`` false (a sheet type without a QR code) or no ``qr_payload`` draws the same
    variant without the QR code: the text takes its room and no web address is needed.
    ``direction`` is the requested one (``None``: the facts' own orientation); only ``across``
    turns the cell. ``qr_mask`` is ``build_qr``'s ``mask`` (the preview's fixed one).
    """
    if direction is None:
        direction = facts.orientation
    variant = cell_variant(facts, direction, box_w_mm, box_h_mm, geometry)
    code = qr_payload if (allow_qr and qr_payload) else None
    width, height = box_px(box_w_mm, box_h_mm, dpi)
    if variant.id == "classic_cell":
        return _classic(facts, code, box_w_mm, box_h_mm, dpi)
    cw, ch = (height, width) if variant.cell_turned else (width, height)
    canvas = Image.new("L", (cw, ch), 255)
    painter = {
        "kept_cell_3": _side_by_side,
        "kept_cell_2": _side_by_side,
        "qr_and_code": _qr_and_code,
        "headline_cell": _headline,
        "kind_bar_cell": _kind_bar,
        "tower_cell": _tower,
    }[variant.id]
    truncated = painter(canvas, facts, code, variant, dpi, qr_mask)
    image = draw.finish(canvas)
    return (image.transpose(TURN) if variant.cell_turned else image), truncated


# ---------------------------------------------------------------------------- Classic


def _classic(
    facts: KeptFacts, code: str | None, box_w_mm: float, box_h_mm: float, dpi: int
) -> tuple[Image.Image, bool]:
    """The rc.2 cell: the generic renderer draws the lines of the facts as the content type the
    facts' Classic block names (``map_content_type`` for a sheet without a QR code)."""
    from app.sheets.cell_render import DEFAULT_CELL_RENDERER

    content_type, data = classic_cell_request(facts, code)
    cell = DEFAULT_CELL_RENDERER.render(
        box_w_mm=box_w_mm, box_h_mm=box_h_mm, dpi=dpi, content_type=content_type, data=data
    )
    return cell.image, cell.truncated


# ---------------------------------------------------------------------------- helpers

_Row = tuple[list[str], ImageFont.FreeTypeFont, int]


class _Unit:
    """Millimetres to pixels at one dpi."""

    def __init__(self, dpi: int) -> None:
        self.per_mm = dpi / 25.4

    def px(self, mm: float) -> int:
        return max(1, round(mm * self.per_mm))

    def em(self, mm: float) -> int:
        """A text size in pixels: never below the smallest legible text."""
        return self.px(max(mm, _MIN_EM_MM))

    def mm(self, px: int) -> float:
        return px / self.per_mm


def _qr(payload: str, edge: int, mask: int | None) -> Image.Image:
    image = build_qr(payload, edge, mask=mask)
    if image is None:
        raise QrDoesNotFitError(content_type=str(ContentType.KEPT_LABEL))
    return image


def _qr_fitting(payload: str, edge: int, limit: int, mask: int | None) -> Image.Image:
    """The QR code at ``edge``; when no symbol holds the payload there, at the largest edge the
    cell allows (``limit``). Never smaller than asked, never resampled."""
    image = build_qr(payload, edge, mask=mask)
    if image is None and limit > edge:
        image = build_qr(payload, limit, mask=mask)
    if image is None:
        raise QrDoesNotFitError(content_type=str(ContentType.KEPT_LABEL))
    return image


def _third(facts: KeptFacts, face: ImageFont.FreeTypeFont, width: int) -> list[str]:
    return path_lines(facts, face, width, 1)


def _centre_y(height: int, block: int) -> int:
    return max(0, (height - block) // 2)


def _paint_lines(
    pen: ImageDraw.ImageDraw,
    x: int,
    y: int,
    rows: list[_Row],
    *,
    centred_in: int | None = None,
) -> None:
    """Draw ``rows`` (lines, face, gap above) from ``y``; centred in a column of ``centred_in``
    pixels starting at ``x`` when given."""
    for lines, face, gap in rows:
        for index, text in enumerate(lines):
            y += gap if index == 0 else 0
            line_x = x
            if centred_in is not None:
                line_x = x + max(0, (centred_in - draw.text_width(text, face)) // 2)
            draw.text_line(pen, (line_x, y), text, face)
            y += draw.line_height(face)


def _rows_cut(rows: list[_Row]) -> bool:
    """Whether a drawn line ends in ``…``: text was shortened to fit."""
    return any(draw.ELLIPSIS in text for lines, _, _ in rows for text in lines)


def _rows_height(rows: list[_Row]) -> int:
    total = 0
    for lines, face, gap in rows:
        if lines:
            total += gap + len(lines) * draw.line_height(face)
    return total


# ---------------------------------------------------------------------------- variants


def _side_by_side(
    canvas: Image.Image,
    facts: KeptFacts,
    payload: str | None,
    variant: Variant,
    dpi: int,
    mask: int | None,
) -> bool:
    """``kept_cell_3`` / ``kept_cell_2``: the QR code left, the code (bold), the name and the
    path to its right; sizes follow the cell's height (the mockup's 70 x 36 and 25.4 cells)."""
    u = _Unit(dpi)
    w, h = canvas.size
    cell_mm = u.mm(h) + 2.0
    pen = ImageDraw.Draw(canvas)
    text_x = 0
    if payload is not None:
        edge = min(h, round(0.4 * w), round(0.7 * (h + u.px(2.0))))
        qr = _qr_fitting(payload, edge, min(h, w // 2), mask)
        canvas.paste(qr, (0, (h - qr.height) // 2))
        text_x = qr.width + u.px(2.0)
    sizes = (
        u.em(min(0.175 * cell_mm, 6.2)),
        u.em(min(0.13 * cell_mm, 4.8)),
        u.em(min(0.085 * cell_mm, 3.4)),
    )
    block = draw.compose_text(
        facts,
        sizes_px=sizes,
        width=max(1, w - text_x),
        name_lines=2,
        lines=variant.lines,
        gap=u.px(0.5),
        room=h,
    )
    draw.paint_block(pen, text_x, _centre_y(h, draw.block_height(block)), block)
    name_face = draw.font(draw.Face.NAME, sizes[1])
    path_face = draw.font(draw.Face.PATH, sizes[2])
    drawn = {line.face for line in block}
    lost_name = variant.lines >= 2 and bool(facts.name) and name_face not in drawn
    lost_third = (
        variant.lines >= 3
        and bool(draw.third_text(facts, path_face, max(1, w - text_x)))
        and path_face not in drawn
    )
    return lost_name or lost_third or any(draw.ELLIPSIS in line.text for line in block)


def _qr_and_code(
    canvas: Image.Image,
    facts: KeptFacts,
    payload: str | None,
    variant: Variant,  # noqa: ARG001
    dpi: int,
    mask: int | None,
) -> bool:
    """``qr_and_code`` (the ASN cell, from 10 mm): the QR code and the grouped code, no name.

    The QR code here is drawn at the finest module the cell allows (2 dots at 300 dpi, 0.17 mm).
    That is **below** ``sheet_min_module_px`` (0.25 mm), the floor the spool layouts keep, and it
    is deliberate: spec 5.4 draws the A4 189-up ASN size with this variant, "marginal, print at
    600 dpi or test it first" (``print-feasibility.md``). Do not apply the floor here: the cell
    would be refused, and the 10 mm cell is the one the variant exists for."""
    u = _Unit(dpi)
    w, h = canvas.size
    pen = ImageDraw.Draw(canvas)
    text_x = 0
    if payload is not None:
        edge = min(h, w // 2)
        qr = _qr(payload, edge, mask)
        canvas.paste(qr, (0, (h - qr.height) // 2))
        text_x = qr.width + u.px(1.2)
    code = printed_code(facts.code)
    room = max(1, w - text_x)
    size = u.em(min(0.4 * u.mm(h), 6.0))
    face = draw.font(draw.Face.CODE, size)
    while draw.text_width(code, face) > room and size > u.em(_MIN_EM_MM):
        size -= 1
        face = draw.font(draw.Face.CODE, size)
    shown = draw.ellipsize(code, face, room)
    draw.text_line(pen, (text_x, _centre_y(h, draw.line_height(face))), shown, face)
    return shown != code


def _headline(
    canvas: Image.Image,
    facts: KeptFacts,
    payload: str | None,
    variant: Variant,  # noqa: ARG001
    dpi: int,
    mask: int | None,
) -> bool:
    """``headline_cell``: the name large across the top, below it the QR code at the left with
    the code and the path beside it."""
    u = _Unit(dpi)
    w, h = canvas.size
    cell_mm = u.mm(h) + 2.0
    pen = ImageDraw.Draw(canvas)
    gap = u.px(1.5)
    edge = min(round(0.35 * h), w // 2) if payload is not None else 0
    qr = _qr_fitting(payload, edge, min(round(0.5 * h), w // 2), mask) if payload else None
    row_h = qr.height if qr is not None else u.em(0.105 * cell_mm) * 2
    name_face = draw.font(draw.Face.NAME, u.em(min(0.17 * cell_mm, 6.4)))
    code_face = draw.font(draw.Face.CODE, u.em(min(0.105 * cell_mm, 4.0)))
    path_face = draw.font(draw.Face.PATH, u.em(min(0.078 * cell_mm, 3.0)))
    text_x = (qr.width + u.px(1.5)) if qr is not None else 0
    third = _third(facts, path_face, max(1, w - text_x))
    code_rows = [([printed_code(facts.code)], code_face, 0), (third, path_face, u.px(0.4))]
    top_room = h - row_h - gap
    for count in (2, 1):
        names = name_lines(facts, name_face, w, count)
        if len(names) * draw.line_height(name_face) <= top_room or count == 1:
            break
    if len(names) * draw.line_height(name_face) > top_room:
        names = []  # no room for a headline: the code row alone, nothing inks beyond the box
    _paint_lines(pen, 0, 0, [(names, name_face, 0)])
    row_y = h - row_h
    if qr is not None:
        canvas.paste(qr, (0, row_y))
    _paint_lines(pen, text_x, row_y + _centre_y(row_h, _rows_height(code_rows)), code_rows)
    lost_name = bool(facts.name) and not names
    return lost_name or _rows_cut([(names, name_face, 0), *code_rows])


def _kind_bar(
    canvas: Image.Image,
    facts: KeptFacts,
    payload: str | None,
    variant: Variant,  # noqa: ARG001
    dpi: int,
    mask: int | None,
) -> bool:
    """``kind_bar_cell``: the black bar with the kind symbol and the code across the top; below
    it the QR code at the left with the name and the path (or brand and model) to its right."""
    u = _Unit(dpi)
    w, h = canvas.size
    cell_mm = u.mm(h) + 2.0
    pen = ImageDraw.Draw(canvas)
    bar = u.px(0.2 * cell_mm)
    paint_bar(canvas, pen, 0, bar, facts, u.em(min(0.13 * cell_mm, 4.8)), u.px(2.5))
    top = bar + u.px(2.0)
    room = h - top
    text_x = 0
    if payload is not None and room > 0:
        edge = min(room, round(0.4 * w), round(0.65 * cell_mm * u.per_mm))
        qr = _qr_fitting(payload, edge, min(room, w // 2), mask)
        canvas.paste(qr, (0, top + (room - qr.height) // 2))
        text_x = qr.width + u.px(2.0)
    name_face = draw.font(draw.Face.NAME, u.em(min(0.139 * cell_mm, 5.2)))
    path_face = draw.font(draw.Face.PATH, u.em(min(0.083 * cell_mm, 3.2)))
    width = max(1, w - text_x)
    third = _third(facts, path_face, width)
    rows: list[_Row] = []
    for count in (2, 1):
        rows = [
            (name_lines(facts, name_face, width, count), name_face, 0),
            (third, path_face, u.px(0.5)),
        ]
        if _rows_height(rows) <= room:
            break
    lost_third = False
    if _rows_height(rows) > room:
        lost_third = bool(third)
        rows = [(rows[0][0][:1], name_face, 0)]
    _paint_lines(pen, text_x, top + _centre_y(room, _rows_height(rows)), rows)
    return lost_third or _rows_cut(rows)


def _tower(
    canvas: Image.Image,
    facts: KeptFacts,
    payload: str | None,
    variant: Variant,  # noqa: ARG001
    dpi: int,
    mask: int | None,
) -> bool:
    """``tower_cell`` (a portrait cell of 60 x 80 mm): the QR code centred on top, then the
    name, the path and the code, centred."""
    u = _Unit(dpi)
    w, h = canvas.size
    cell_mm = u.mm(w) + 2.0
    pen = ImageDraw.Draw(canvas)
    gap = u.px(3.0)
    qr = None
    if payload is not None:
        qr = _qr_fitting(payload, min(w, round(0.675 * w)), w, mask)
    top = (qr.height + gap) if qr is not None else 0
    name_face = draw.font(draw.Face.NAME, u.em(min(0.1 * cell_mm, 6.6)))
    path_face = draw.font(draw.Face.PATH, u.em(min(0.063 * cell_mm, 4.2)))
    code_face = draw.font(draw.Face.CODE, u.em(min(0.094 * cell_mm, 6.2)))
    third = path_lines(facts, path_face, w, 2)
    rows: list[_Row] = []
    for count in (2, 1):
        rows = [
            (name_lines(facts, name_face, w, count), name_face, 0),
            (third, path_face, u.px(1.0)),
            ([printed_code(facts.code)], code_face, u.px(1.0)),
        ]
        if top + _rows_height(rows) <= h:
            break
    lost_third = False
    if top + _rows_height(rows) > h:  # no room for the path: name and code only
        lost_third = bool(third)
        rows = [rows[0], rows[2]]
    y = _centre_y(h, top + _rows_height(rows))
    if qr is not None:
        canvas.paste(qr, ((w - qr.width) // 2, y))
    _paint_lines(pen, 0, y + top, rows, centred_in=w)
    return lost_third or _rows_cut(rows)
