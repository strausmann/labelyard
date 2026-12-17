# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Name first and Headline (1.9.0 P5b, #551, spec 5.2), side by side and stacked.

The name leads, large. Side by side on QL 29 and on tape: the name on top (up to two lines), the
path left and the code right on the bottom row, the QR code at the right end. On QL 62 across
(``headline``): the name over the whole width, then the QR code with the code (bold) over the path
to its right. Stacked (``headline_stacked``, ``name_first_stacked_tape``): the name on top, the QR
code below it, the code and the path last. Name first and Headline are drawn the same on tape
(spec 16, known and accepted); on QL 62 the Headline is the larger name.

The numbers are the mockup page's (``p5b-01``). The QR code never shrinks: an address that does not
fit its version 3 box is refused before any text is laid out. Stacked tape is drawn upright, the
width the printable dots and its length by content; ``render_kept_label`` turns it into the
band (``band``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from PIL import Image, ImageDraw, ImageFont

from app.integrations.kept.codes import printed_code
from app.printer_backends.exceptions import UnsupportedTapeError
from app.schemas.label_data import KeptFacts
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import draw
from app.services.kept_label.tape import (
    MIN_EM_PX,
    TAPE_MAX_LENGTH_PX,
    TEXT_MAX_MM,
    px,
)
from app.services.ql_layout import (
    ALONG_MAX_LENGTH_PX,
    KEPT_ACROSS_MAX_LENGTH_PX,
    QL29_PRINTABLE_PX,
    QL62_PRINTABLE_PX,
    QR_MODULES,
)

#: Quiet zone of the QL codes in modules, all round.
QUIET_MODULES: Final = 2
#: Variants drawn on P-touch tape here and the widths that carry them.
TAPE_VARIANTS: Final = {"name_first_tape": (24, 18, 12), "name_first_stacked_tape": (24, 18)}


@dataclass(frozen=True)
class _Row:
    """Sizes of a side by side label: the em of name, path and code, and the dots around."""

    name: int
    path: int
    code: int
    name_lines: int
    margin: int
    v_margin: int
    gap: int
    row_gap: int


@dataclass(frozen=True)
class _Stack:
    """Sizes of a stacked label (dots): the em of name, code and path, and the spaces."""

    name: int
    code: int
    path: int
    name_lines: int
    pad_x: int
    pad_y: int
    gap: int
    code_gap: int
    path_lines: int = 1
    """Lines a container's brand and model may take (a path stays one line, cut at the front)."""


#: QL 29 (300 dpi): name 6.2 mm, path 3 mm, code 3.4 mm; 90 mm long, the text column 61.15 mm.
QL29_ROW: Final = _Row(
    draw.mm(6.2), draw.mm(3.0), draw.mm(3.4), 2, draw.mm(2.0), draw.mm(1.5), draw.mm(4.5), 18
)
QL29_LENGTH_PX: Final = draw.mm(90)
QL29_TEXT_PX: Final = draw.mm(61.15)
#: Tape (180 dpi): 24 mm name 5.4 mm; 18 mm 4.6 mm; 12 mm 4 mm on one line; 2.5 mm is the least.
TAPE_ROW: Final = {
    24: _Row(px(5.4), px(2.8), px(3.2), 2, 11, 2, 16, 11),
    18: _Row(px(4.6), MIN_EM_PX, px(2.8), 2, 10, 1, 12, 11),
    12: _Row(px(4.0), MIN_EM_PX, MIN_EM_PX, 1, 4, 2, 10, 11),
}
#: Module size per tape width (spec 5.2).
TAPE_DOTS: Final = {24: 4, 18: 3, 12: 2}
#: QL 62 Headline (300 dpi): name 7 mm; code 4.2 mm over the path 2.8 mm; 6 dots per module.
HEADLINE_NAME_PX: Final = draw.mm(7.0)
HEADLINE_CODE_PX: Final = draw.mm(4.2)
HEADLINE_PATH_PX: Final = draw.mm(2.8)
HEADLINE_DOTS: Final = 6
#: QL 62 Headline stacked (300 dpi): name 6.6 mm, code 4.6 mm, path 3.2 mm; 10 dots per module.
STACKED_QL: Final = _Stack(
    draw.mm(6.6), draw.mm(4.6), draw.mm(3.2), 2, draw.mm(2), draw.mm(2), draw.mm(2), draw.mm(0.8)
)
STACKED_DOTS: Final = 10
#: Stacked tape (180 dpi): the name at 2.6 / 2.5 mm on up to three lines (long words are cut
#: inside the word), the code 3.4 / 3.2 mm, the path 2.5 mm.
STACKED_TAPE: Final = {
    24: _Stack(px(2.6), px(3.4), MIN_EM_PX, 3, 4, 8, 8, 4, 2),
    18: _Stack(MIN_EM_PX, px(3.2), MIN_EM_PX, 3, 3, 8, 7, 3, 2),
}


def _name_lines(
    facts: KeptFacts, face: ImageFont.FreeTypeFont, width: int, count: int
) -> list[str]:
    if not facts.name:
        return []
    return draw.wrap(draw.printable(facts.name, face), face, width, count)


def _pitch(face: ImageFont.FreeTypeFont) -> int:
    """The distance from one wrapped name line to the next: 1.12 em, tighter than the line box
    (ascent plus descent), as the mockup sets its names; the ink of one line never touches the
    next."""
    return int(face.size * 1.12)


def _lines_height(lines: list[str], face: ImageFont.FreeTypeFont) -> int:
    if not lines:
        return 0
    return (len(lines) - 1) * _pitch(face) + draw.line_height(face)


def _draw_lines(
    pen: ImageDraw.ImageDraw, x: int, y: int, lines: list[str], face: ImageFont.FreeTypeFont
) -> int:
    """Draw ``lines`` from ``(x, y)``; returns the y below the last one."""
    for text in lines:
        draw.text_line(pen, (x, y), text, face)
        y += _pitch(face)
    return y + (draw.line_height(face) - _pitch(face) if lines else 0)


def _row(
    pen: ImageDraw.ImageDraw,
    x: int,
    y: int,
    width: int,
    path: str,
    code: str,
    faces: tuple[ImageFont.FreeTypeFont, ImageFont.FreeTypeFont],
) -> None:
    """The bottom row at ``(x, y)``: the path left and the code right-aligned in ``width``; the
    code alone sits at the left when there is no path."""
    path_face, code_face = faces
    base = y + max(draw.line_height(path_face), draw.line_height(code_face))
    code_x = x + width - draw.text_width(code, code_face) if path else x
    if path:
        draw.text_line(pen, (x, base - draw.line_height(path_face)), path, path_face)
    draw.text_line(pen, (code_x, base - draw.line_height(code_face)), code, code_face)


def _side_by_side(
    facts: KeptFacts,
    qr: Image.Image,
    spec: _Row,
    height: int,
    *,
    max_text: int,
    fixed_length: int | None,
    max_length: int,
) -> Image.Image:
    """Name first, side by side: the text column left (name on top, path and code on the bottom
    row), the QR code right, centred across the band."""
    name_face = draw.font(draw.Face.NAME, spec.name)
    path_face = draw.font(draw.Face.PATH, spec.path)
    code_face = draw.font(draw.Face.CODE, spec.code)
    code = printed_code(facts.code)
    code_w = draw.text_width(code, code_face)
    room_w = (
        max_text
        if fixed_length is not None
        else min(max_text, max_length - 2 * spec.margin - qr.width - spec.gap)
    )
    path = draw.third_text(facts, path_face, room_w - code_w - spec.row_gap)
    row_h = max(draw.line_height(path_face), draw.line_height(code_face))
    avail = height - 2 * spec.v_margin
    lines: list[str] = []
    for count in range(spec.name_lines, 0, -1):
        lines = _name_lines(facts, name_face, room_w, count)
        if _lines_height(lines, name_face) + row_h <= avail:
            break
    row_w = code_w + (draw.text_width(path, path_face) + spec.row_gap if path else 0)
    col_w = (
        max_text
        if fixed_length is not None
        else max(max((draw.text_width(t, name_face) for t in lines), default=0), row_w)
    )
    length = fixed_length or min(2 * spec.margin + col_w + spec.gap + qr.width, max_length)
    canvas = Image.new("L", (length, height), 255)
    pen = ImageDraw.Draw(canvas)
    top = spec.v_margin
    _draw_lines(pen, spec.margin, top, lines, name_face)
    _row(pen, spec.margin, top + avail - row_h, col_w, path, code, (path_face, code_face))
    canvas.paste(qr, (length - spec.margin - qr.width, (height - qr.height) // 2))
    return draw.finish(canvas)


def render_name_first_ql29(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """Name first on the 29 mm roll along: 90 x 29 mm (1063 x 306 dots), the QR code right at
    8 dots per module."""
    qr = draw.build_qr(qr_payload, 8, quiet_across=QUIET_MODULES, quiet_along=QUIET_MODULES)
    return _side_by_side(
        facts,
        qr,
        QL29_ROW,
        QL29_PRINTABLE_PX,
        max_text=QL29_TEXT_PX,
        fixed_length=QL29_LENGTH_PX,
        max_length=ALONG_MAX_LENGTH_PX,
    )


def _tape_side(facts: KeptFacts, qr_payload: str, tape_mm: int) -> Image.Image:
    qr = draw.build_tape_qr(qr_payload, TAPE_DOTS[tape_mm])
    return _side_by_side(
        facts,
        qr,
        TAPE_ROW[tape_mm],
        TAPE_GEOMETRY[tape_mm].printable_px,
        max_text=px(TEXT_MAX_MM),
        fixed_length=None,
        max_length=TAPE_MAX_LENGTH_PX,
    )


def render_headline(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """The Headline across the 62 mm roll: 696 dots wide, the name over the whole width, below it
    the QR code (6 dots per module) with the code over the path; the length follows the content."""
    qr = draw.build_qr(
        qr_payload, HEADLINE_DOTS, quiet_across=QUIET_MODULES, quiet_along=QUIET_MODULES
    )  # refuses before any text work
    pad, gap = draw.mm(2), draw.mm(2)
    box = (QR_MODULES + 2 * QUIET_MODULES) * HEADLINE_DOTS
    width = QL62_PRINTABLE_PX - 2 * pad
    name_face = draw.font(draw.Face.NAME, HEADLINE_NAME_PX)
    name = _name_lines(facts, name_face, width, 2)
    code_face = draw.font(draw.Face.CODE, HEADLINE_CODE_PX)
    path_face = draw.font(draw.Face.PATH, HEADLINE_PATH_PX)
    text_x = pad + box + gap
    path = draw.third_text(facts, path_face, QL62_PRINTABLE_PX - pad - text_x)
    small = draw.line_height(code_face) + (
        draw.mm(0.5) + draw.line_height(path_face) if path else 0
    )
    name_h = _lines_height(name, name_face)
    top = pad + name_h + (gap if name else 0)
    height = min(top + max(box, small) + pad, ALONG_MAX_LENGTH_PX)
    canvas = Image.new("L", (QL62_PRINTABLE_PX, height), 255)
    pen = ImageDraw.Draw(canvas)
    _draw_lines(pen, pad, pad, name, name_face)
    canvas.paste(qr, (pad + (box - qr.width) // 2, top + (box - qr.height) // 2))
    y = top + (max(box, small) - small) // 2
    draw.text_line(pen, (text_x, y), printed_code(facts.code), code_face)
    if path:
        draw.text_line(
            pen, (text_x, y + draw.line_height(code_face) + draw.mm(0.5)), path, path_face
        )
    return draw.finish(canvas)


def _stacked(
    facts: KeptFacts,
    qr: Image.Image,
    spec: _Stack,
    width: int,
    qr_x: int | None,
    qr_box: int,
    max_length: int,
) -> Image.Image:
    """The stacked form: the name on top, the QR code, the code and the path last, left aligned.
    ``qr_x`` is the left of the code's box (``qr_box`` wide and high, quiet zone included), or
    ``None`` to centre the code across the width."""
    text_w = width - 2 * spec.pad_x
    name_face = draw.font(draw.Face.NAME, spec.name)
    code_face = draw.font(draw.Face.CODE, spec.code)
    path_face = draw.font(draw.Face.PATH, spec.path)
    name = _name_lines(facts, name_face, text_w, spec.name_lines)
    if facts.kind == "container" and facts.brand_model and spec.path_lines > 1:
        path = draw.wrap(
            draw.printable(facts.brand_model, path_face), path_face, text_w, spec.path_lines
        )
    else:
        path = [t] if (t := draw.third_text(facts, path_face, text_w)) else []
    height = spec.pad_y + _lines_height(name, name_face) + (spec.gap if name else 0) + qr_box
    height += spec.gap + draw.line_height(code_face)
    height += spec.code_gap + len(path) * draw.line_height(path_face) if path else 0
    height = min(height + spec.pad_y, max_length)
    canvas = Image.new("L", (width, height), 255)
    pen = ImageDraw.Draw(canvas)
    y = _draw_lines(pen, spec.pad_x, spec.pad_y, name, name_face) + (spec.gap if name else 0)
    left = (width - qr.width) // 2 if qr_x is None else qr_x + (qr_box - qr.width) // 2
    canvas.paste(qr, (left, y + (qr_box - qr.height) // 2))
    y += qr_box + spec.gap
    draw.text_line(pen, (spec.pad_x, y), printed_code(facts.code), code_face)
    y += draw.line_height(code_face) + spec.code_gap
    for text in path:
        draw.text_line(pen, (spec.pad_x, y), text, path_face)
        y += draw.line_height(path_face)
    return draw.finish(canvas)


def render_headline_stacked(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """The Headline stacked on the 62 mm roll (across): 696 dots wide, the name on top, the QR
    code (10 dots per module) below it, the code and the path last; the length follows the content,
    at most 200 mm, and the QR code never shrinks."""
    qr = draw.build_qr(
        qr_payload, STACKED_DOTS, quiet_across=QUIET_MODULES, quiet_along=QUIET_MODULES
    )
    box = (QR_MODULES + 2 * QUIET_MODULES) * STACKED_DOTS
    return _stacked(
        facts, qr, STACKED_QL, QL62_PRINTABLE_PX, STACKED_QL.pad_x, box, KEPT_ACROSS_MAX_LENGTH_PX
    )


def render_name_first_stacked_tape(facts: KeptFacts, qr_payload: str, tape_mm: int) -> Image.Image:
    """Name first stacked on 24 or 18 mm tape, upright: the width the printable dots, the QR code
    across it (4 / 3 dots per module, centred), the name over it, the code and the path below."""
    spec = STACKED_TAPE[tape_mm]
    qr = draw.build_tape_qr(qr_payload, TAPE_DOTS[tape_mm])
    return _stacked(
        facts, qr, spec, TAPE_GEOMETRY[tape_mm].printable_px, None, qr.height, TAPE_MAX_LENGTH_PX
    )


def render_name_first_tape(
    facts: KeptFacts, qr_payload: str, variant_id: str, tape_mm: int
) -> Image.Image:
    """The Name first strip ``variant_id`` on P-touch ``tape_mm`` (see ``TAPE_VARIANTS``)."""
    if tape_mm not in TAPE_VARIANTS.get(variant_id, ()):
        raise UnsupportedTapeError(tape_mm=tape_mm, layout=variant_id)
    if variant_id == "name_first_stacked_tape":
        return render_name_first_stacked_tape(facts, qr_payload, tape_mm)
    return _tape_side(facts, qr_payload, tape_mm)
