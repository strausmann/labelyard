# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kind bar (1.9.0 P5b, #551, spec 5.2): a solid black bar across the label with the kind
symbol (hexagon, box, pin) at its left and the code in white at its right. The bar is the only
place the code appears.

``kind_bar`` on QL 62 across: the bar 7.5 mm high, below it the QR code (6 dots per module) at the
left with the name (bold) and the path or brand and model to its right. ``kind_bar_stacked`` (QL 62
chosen across) and ``kind_bar_stacked_tape`` (24 and 18 mm): the bar on top, the QR code below it,
the name and the path last. A solid bar is a thermal-head load: a print test before it becomes a
preset (``print-feasibility.md``).
"""

from __future__ import annotations

from typing import Final

from PIL import Image, ImageDraw

from app.integrations.kept.codes import printed_code
from app.printer_backends.exceptions import UnsupportedTapeError
from app.schemas.label_data import KeptFacts
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import draw
from app.services.kept_label.stacked import (
    QUIET_MODULES,
    TAPE_DOTS,
    Block,
    StackSpec,
    compact,
    flow,
    name_lines,
    path_lines,
    qr_block,
    text_block,
)
from app.services.kept_label.symbols import symbol_for
from app.services.kept_label.tape import TAPE_MAX_LENGTH_PX, px
from app.services.ql_layout import KEPT_ACROSS_MAX_LENGTH_PX, QL62_PRINTABLE_PX, QR_MODULES

#: Variants drawn on tape here and the widths that carry them.
TAPE_VARIANTS: Final = {"kind_bar_stacked_tape": (24, 18)}
#: The bar's height (dots): 7.5 mm on the side by side label, 8.5 mm stacked on QL, 5 mm on tape.
BAR_QL_PX: Final = draw.mm(7.5)
BAR_STACKED_QL_PX: Final = draw.mm(8.5)
BAR_TAPE_PX: Final = px(5)
_SYMBOL_SHARE: Final = 0.66
_MIN_SYMBOL_PX: Final = 8

#: QL 62 side by side (300 dpi): code 4.2 mm, name 4.4 mm, path 2.7 mm; QR 6 dots per module.
CODE_PX: Final = draw.mm(4.2)
NAME_PX: Final = draw.mm(4.4)
PATH_PX: Final = draw.mm(2.7)
DOTS: Final = 6
#: QL 62 stacked: bar 8.5 mm, code 5.2 mm, name 5.0 mm, path 3.2 mm, QR 10 dots per module.
STACKED_QL: Final = StackSpec(
    draw.mm(5.2), draw.mm(5.0), draw.mm(3.2), 2, draw.mm(2), draw.mm(2), draw.mm(2), draw.mm(0.8)
)
STACKED_DOTS: Final = 10
#: Tape (180 dpi): code 2.8 / 2.5 mm in the bar, name and path 2.5 mm at the least.
STACKED_TAPE: Final = {
    24: StackSpec(px(2.8), px(2.6), px(2.5), 3, 4, 8, 7, 4, 2),
    18: StackSpec(px(2.5), px(2.5), px(2.5), 3, 3, 8, 7, 3, 2),
}


def paint_bar(
    canvas: Image.Image,
    pen: ImageDraw.ImageDraw,
    y: int,
    height: int,
    facts: KeptFacts,
    code_px: int,
    pad: int,
) -> None:
    """The bar from ``y`` to ``y + height`` across the whole canvas: the kind symbol at the left
    (white), the code at the right (white). A symbol that would crowd the code gets smaller."""
    width = canvas.width
    pen.rectangle([0, y, width - 1, y + height - 1], fill=0)
    face = draw.font(draw.Face.CODE, code_px)
    code = printed_code(facts.code)
    code_w = draw.text_width(code, face)
    code_x = width - pad - code_w
    side = min(round(height * _SYMBOL_SHARE), code_x - 2 * pad)
    side = max(side, _MIN_SYMBOL_PX)
    top = y + (height - side) // 2
    symbol_for(facts.kind)(pen, (pad, top, pad + side, top + side))
    draw.text_line(pen, (code_x, y + (height - draw.line_height(face)) // 2), code, face, 255)


def bar_block(facts: KeptFacts, height: int, code_px: int, pad: int) -> Block:
    """The bar as the first block of a stacked flow ."""

    def paint(canvas: Image.Image, pen: ImageDraw.ImageDraw, y: int) -> None:
        paint_bar(canvas, pen, y, height, facts, code_px, pad)

    return Block(height, paint)


def render_kind_bar(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """The Kind bar across the 62 mm roll: 696 dots wide, about 28 mm long: the bar, below it the
    QR code (6 dots per module) with the name and the path (or brand and model) to its right."""
    qr = draw.build_qr(
        qr_payload, DOTS, quiet_across=QUIET_MODULES, quiet_along=QUIET_MODULES
    )  # refuses before any text work
    pad, gap, below = draw.mm(1.8), draw.mm(2), draw.mm(1.87)
    box = (QR_MODULES + 2 * QUIET_MODULES) * DOTS
    text_x = pad + box + gap
    width = QL62_PRINTABLE_PX - text_x - pad
    name_face = draw.font(draw.Face.NAME, NAME_PX)
    path_face = draw.font(draw.Face.PATH, PATH_PX)
    path = path_lines(facts, path_face, width, 1)
    line_gap = draw.mm(0.45)
    names: list[str] = []
    for count in (2, 1):
        names = name_lines(facts, name_face, width, count)
        text_h = draw.line_height(name_face) * len(names)
        text_h += (line_gap + draw.line_height(path_face)) if path else 0
        if text_h <= box:
            break
    top = BAR_QL_PX + below
    canvas = Image.new("L", (QL62_PRINTABLE_PX, top + box + below), 255)
    pen = ImageDraw.Draw(canvas)
    paint_bar(canvas, pen, 0, BAR_QL_PX, facts, CODE_PX, pad)
    canvas.paste(qr, (pad, top))
    y = top + (box - text_h) // 2
    for line in names:
        draw.text_line(pen, (text_x, y), line, name_face)
        y += draw.line_height(name_face)
    if path:
        draw.text_line(pen, (text_x, y + line_gap), path[0], path_face)
    return draw.finish(canvas)


def _stacked(
    facts: KeptFacts,
    qr: Image.Image,
    spec: StackSpec,
    width: int,
    bar_px: int,
    left: int | None,
    max_length: int,
) -> Image.Image:
    text_w = width - 2 * spec.pad_x
    name_face = draw.font(draw.Face.NAME, spec.name)
    path_face = draw.font(draw.Face.PATH, spec.path)
    path = path_lines(facts, path_face, text_w, spec.path_lines)

    def build(count: int) -> list[Block]:
        return compact(
            [
                bar_block(facts, bar_px, spec.code, spec.pad_x),
                qr_block(qr, width, left, spec.pad_y),
                text_block(
                    name_lines(facts, name_face, text_w, count),
                    name_face,
                    x=spec.pad_x,
                    width=width,
                    gap=spec.gap,
                ),
                text_block(path, path_face, x=spec.pad_x, width=width, gap=spec.line_gap),
            ]
        )

    return flow(
        width, build, name_lines=spec.name_lines, top=0, bottom=spec.pad_y, max_length=max_length
    )


def render_kind_bar_stacked(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """The Kind bar stacked on the 62 mm roll (across): 696 dots wide, the bar on top, the QR
    code (10 dots per module) below it, the name and the path last; at most 200 mm."""
    spec = STACKED_QL
    qr = draw.build_qr(
        qr_payload, STACKED_DOTS, quiet_across=QUIET_MODULES, quiet_along=QUIET_MODULES
    )
    return _stacked(
        facts, qr, spec, QL62_PRINTABLE_PX, BAR_STACKED_QL_PX, spec.pad_x, KEPT_ACROSS_MAX_LENGTH_PX
    )


def render_kind_bar_stacked_tape(facts: KeptFacts, qr_payload: str, tape_mm: int) -> Image.Image:
    """The Kind bar stacked on 24 or 18 mm tape, upright: the printable dots wide, the bar on top,
    the QR code across the width (4 / 3 dots per module, centred), then the name and the path."""
    if tape_mm not in TAPE_VARIANTS["kind_bar_stacked_tape"]:
        raise UnsupportedTapeError(tape_mm=tape_mm, layout="kind_bar_stacked_tape")
    qr = draw.build_tape_qr(qr_payload, TAPE_DOTS[tape_mm])
    return _stacked(
        facts,
        qr,
        STACKED_TAPE[tape_mm],
        TAPE_GEOMETRY[tape_mm].printable_px,
        BAR_TAPE_PX,
        None,
        TAPE_MAX_LENGTH_PX,
    )
