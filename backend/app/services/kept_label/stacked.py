# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The stacked Kept forms: the QR code above the text (1.9.0 P5b, #551, spec 5.2).

``kept_stacked`` on QL 62 across (QR left, 12 dots per module; then the code, bold, the name and
the path, left aligned) and ``kept_stacked_tape`` on 24 and 18 mm tape (the QR code across the
printable width at 4 / 3 dots per module). The Kind bar and the Tower build their stacked forms
from the same small layout engine (:func:`flow`).

A stacked label is a vertical flow: blocks one below the other, the length following the content.
Its length is bounded by ``KEPT_ACROSS_MAX_LENGTH_PX`` (200 mm) on QL and ``TAPE_MAX_LENGTH_PX``
on tape; before an image would grow past that the name gives up lines, the QR code is never
shrunk (an address that does not fit its box is refused before any text is laid out). A stacked
**tape** label is drawn upright here (the printable dots wide); ``render_kept_label`` turns it into
the band (:mod:`band`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from PIL import Image, ImageDraw, ImageFont

from app.integrations.kept.codes import printed_code
from app.printer_backends.exceptions import UnsupportedTapeError
from app.schemas.label_data import KeptFacts
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import draw
from app.services.kept_label.tape import TAPE_MAX_LENGTH_PX, px
from app.services.ql_layout import KEPT_ACROSS_MAX_LENGTH_PX, QL62_PRINTABLE_PX

#: Quiet zone of the QL codes in modules, all round.
QUIET_MODULES: Final = 2
#: Module size of the QL code on a stacked Kept label (dots).
KEPT_STACKED_DOTS: Final = 12
#: Module size per tape width that has a stacked form (spec 5.2).
TAPE_DOTS: Final = {24: 4, 18: 3}
#: Stacked tape variants and the widths that carry them.
TAPE_VARIANTS: Final = {"kept_stacked_tape": (24, 18)}

Paint = Callable[[Image.Image, ImageDraw.ImageDraw, int], None]


@dataclass(frozen=True)
class Block:
    """One thing in the vertical flow: its height, how to paint it at a top y, the blank above."""

    height: int
    paint: Paint
    gap: int = 0


@dataclass(frozen=True)
class StackSpec:
    """The numbers of one stacked label (dots): the em of code, name and path, and the spaces."""

    code: int
    name: int
    path: int
    name_lines: int
    pad_x: int
    pad_y: int
    gap: int
    """The blank between the QR code (or bar) and the first text."""
    line_gap: int
    """The blank between one text block and the next."""
    path_lines: int = 1
    """Lines a container's brand and model may take (a path stays one line, cut at the front)."""


#: QL 62 across (300 dpi): code 6.4 mm, name 5.0 mm, path 3.4 mm; padding 2 mm.
KEPT_QL: Final = StackSpec(
    draw.mm(6.4),
    draw.mm(5.0),
    draw.mm(3.4),
    2,
    draw.mm(2),
    draw.mm(2),
    draw.mm(2),
    draw.mm(0.8),
)
#: Tape (180 dpi): the name on up to three lines (long words are cut inside the word), the path
#: on one line (a container's brand and model on two), 2.5 mm em at the least.
KEPT_TAPE: Final = {
    24: StackSpec(px(3.6), px(2.6), px(2.5), 3, 4, 8, 8, 4, 2),
    18: StackSpec(px(3.2), px(2.5), px(2.5), 3, 3, 8, 7, 3, 2),
}


def qr_block(qr: Image.Image, width: int, left: int | None, gap: int = 0) -> Block:
    """The QR image; ``left`` is its left edge, or ``None`` to centre it across ``width``."""
    x = (width - qr.width) // 2 if left is None else left

    def paint(canvas: Image.Image, _pen: ImageDraw.ImageDraw, y: int) -> None:
        canvas.paste(qr, (x, y))

    return Block(qr.height, paint, gap)


def text_block(
    lines: list[str],
    face: ImageFont.FreeTypeFont,
    *,
    x: int,
    width: int,
    centred: bool = False,
    gap: int = 0,
) -> Block | None:
    """The ``lines`` one below the other, left at ``x`` or each centred across ``width``;
    ``None`` when there is nothing to draw."""
    if not lines:
        return None
    step = draw.line_height(face)

    def paint(_canvas: Image.Image, pen: ImageDraw.ImageDraw, y: int) -> None:
        for text in lines:
            left = (width - draw.text_width(text, face)) // 2 if centred else x
            draw.text_line(pen, (left, y), text, face)
            y += step

    return Block(step * len(lines), paint, gap)


def text_blocks(
    parts: list[tuple[list[str], ImageFont.FreeTypeFont]],
    *,
    x: int,
    width: int,
    first_gap: int,
    gap: int,
    centred: bool = False,
) -> list[Block]:
    """The text blocks of ``parts`` (lines and their face) one below the other: the blank above
    the first one that has any lines is ``first_gap``, above the others ``gap``."""
    blocks: list[Block] = []
    for lines, face in parts:
        block = text_block(
            lines, face, x=x, width=width, centred=centred, gap=gap if blocks else first_gap
        )
        if block is not None:
            blocks.append(block)
    return blocks


def name_lines(facts: KeptFacts, face: ImageFont.FreeTypeFont, width: int, count: int) -> list[str]:
    """The name wrapped to at most ``count`` lines of ``width`` (the last ends in ``…``)."""
    if not facts.name:
        return []
    return draw.wrap(draw.printable(facts.name, face), face, width, count)


def path_lines(
    facts: KeptFacts,
    face: ImageFont.FreeTypeFont,
    width: int,
    max_lines: int,
    *,
    last_steps: int | None = None,
) -> list[str]:
    """The third text: a container's brand and model (wrapped to ``max_lines``), else the path
    on one line cut at the front (its ``last_steps`` final steps when given); empty if none."""
    if facts.kind == "container" and facts.brand_model and max_lines > 1:
        return draw.wrap(draw.printable(facts.brand_model, face), face, width, max_lines)
    text = draw.third_text(facts, face, width, last_steps=last_steps)
    return [text] if text else []


def flow(
    width: int,
    build: Callable[[int], list[Block]],
    *,
    name_lines: int,
    top: int,
    bottom: int,
    max_length: int,
) -> Image.Image:
    """The label: ``build(count)`` gives the blocks for a name of at most ``count`` lines; the
    first ``count`` from ``name_lines`` down that keeps the label within ``max_length`` is drawn.
    The 1-bit image is ``width`` wide, its length the blocks plus ``top`` and ``bottom``."""
    blocks: list[Block] = []
    height = 0
    for count in range(name_lines, 0, -1):
        blocks = build(count)
        height = top + sum(b.gap + b.height for b in blocks) + bottom
        if height <= max_length:
            break
    canvas = Image.new("L", (width, min(height, max_length)), 255)
    pen = ImageDraw.Draw(canvas)
    y = top
    for block in blocks:
        y += block.gap
        block.paint(canvas, pen, y)
        y += block.height
    return draw.finish(canvas)


def kept_blocks(
    facts: KeptFacts, qr: Image.Image, spec: StackSpec, width: int, left: int | None
) -> Callable[[int], list[Block]]:
    """The blocks of the Kept stacked form: the QR code, then the code, the name, the path, left
    aligned at ``spec.pad_x``."""
    text_w = width - 2 * spec.pad_x
    code_face = draw.font(draw.Face.CODE, spec.code)
    name_face = draw.font(draw.Face.NAME, spec.name)
    path_face = draw.font(draw.Face.PATH, spec.path)
    path = path_lines(facts, path_face, text_w, spec.path_lines)

    def build(count: int) -> list[Block]:
        return [
            qr_block(qr, width, left),
            *text_blocks(
                [
                    ([printed_code(facts.code)], code_face),
                    (name_lines(facts, name_face, text_w, count), name_face),
                    (path, path_face),
                ],
                x=spec.pad_x,
                width=width,
                first_gap=spec.gap,
                gap=spec.line_gap,
            ),
        ]

    return build


def render_kept_stacked(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """The Kept style stacked on the 62 mm roll (across): 696 dots wide, the QR code on top at
    12 dots per module, then the code (bold), the name and the path; the length follows the
    content, at most 200 mm, and the QR code never shrinks."""
    spec = KEPT_QL
    qr = draw.build_qr(
        qr_payload, KEPT_STACKED_DOTS, quiet_across=QUIET_MODULES, quiet_along=QUIET_MODULES
    )  # refuses before any text work
    return flow(
        QL62_PRINTABLE_PX,
        kept_blocks(facts, qr, spec, QL62_PRINTABLE_PX, spec.pad_x),
        name_lines=spec.name_lines,
        top=spec.pad_y,
        bottom=spec.pad_y,
        max_length=KEPT_ACROSS_MAX_LENGTH_PX,
    )


def render_kept_stacked_tape(facts: KeptFacts, qr_payload: str, tape_mm: int) -> Image.Image:
    """The Kept style stacked on 24 or 18 mm tape, upright: the printable dots wide, the QR code
    across it (4 / 3 dots per module, centred), then the code, the name and the path."""
    if tape_mm not in TAPE_VARIANTS["kept_stacked_tape"]:
        raise UnsupportedTapeError(tape_mm=tape_mm, layout="kept_stacked_tape")
    spec = KEPT_TAPE[tape_mm]
    width = TAPE_GEOMETRY[tape_mm].printable_px
    qr = draw.build_tape_qr(qr_payload, TAPE_DOTS[tape_mm])
    return flow(
        width,
        kept_blocks(facts, qr, spec, width, None),
        name_lines=spec.name_lines,
        top=spec.pad_y,
        bottom=spec.pad_y,
        max_length=TAPE_MAX_LENGTH_PX,
    )
