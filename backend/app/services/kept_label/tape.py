# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The side-by-side Kept style on P-touch tape (1.9.0 P5b, #551, spec 5.2).

Six variants, one per kind of strip: ``kept_tape`` (24 and 18 mm, three lines), ``kept_tape_12``
(code, name, path or brand and model; two lines when there is no third), ``kept_tape_9_short`` (the
QR code holds the bare short code; code and name on two lines), ``text_only_9`` (no QR code; the
name over the path and the code), ``one_line_short_6`` (the name and the code, a one-dot
short-code QR) and
``text_only_3_5`` (no QR code, the text starts at the front). The image is the P-touch band: its
height is ``TAPE_GEOMETRY[width].printable_px`` (180 dpi, one dot is 0.141 mm), its length follows
the content, at most ``TAPE_MAX_LENGTH_PX``.

The QR code has whole-dot modules at the size of the variant and is never shrunk: the address
that does not fit version 3 at that size is refused, as on the QL rolls. On tape the code takes
the whole printable height less a margin (1.5 modules on 24 mm, 4 on 18, 3 on 12, 2 on 9; on
6 mm 5.5 dots; spec 5.2), the
white of the tape and the gap to the text are its quiet zone along the feed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from PIL import Image, ImageDraw

from app.integrations.kept.codes import printed_code
from app.integrations.kept.styles import Variant
from app.printer_backends.exceptions import UnsupportedTapeError
from app.schemas.label_data import KeptFacts
from app.schemas.tape_geometry import GEOMETRY_DPI, TAPE_GEOMETRY
from app.services.kept_label import draw

#: One dot of the tape bands is 25.4 / 180 mm.
DOTS_PER_MM: Final = GEOMETRY_DPI / 25.4
#: The longest strip: 200 mm like the along cap of the QL rolls (a longer name ends in ``…``).
TAPE_MAX_LENGTH_PX: Final = round(200 * DOTS_PER_MM)
#: The widest text column (mm); the length follows the content up to the cap above.
TEXT_MAX_MM: Final = 110.0
#: Smallest text on tape: 2.5 mm em (print-feasibility), in dots.
MIN_EM_PX: Final = 18
#: Strip variants and the widths that carry them.
TAPE_VARIANTS: Final = {
    "kept_tape": (24, 18),
    "kept_tape_12": (12,),
    "kept_tape_9_short": (9,),
    "text_only_9": (9,),
    "one_line_short_6": (6,),
    "text_only_3_5": (4,),
}


def px(mm: float) -> int:
    """Millimetres as dots of the 180 dpi tape bands."""
    return round(mm * DOTS_PER_MM)


@dataclass(frozen=True)
class _Spec:
    """The numbers of one strip (dots; the sizes are the em)."""

    code_px: int
    name_px: int
    path_px: int
    name_lines: int
    margin_px: int
    gap_px: int
    line_gap_px: int = 0

    @property
    def sizes_px(self) -> tuple[int, int, int]:
        return self.code_px, self.name_px, self.path_px


#: 24 mm (128 dots): code 4.2 mm, name 3.4 mm on up to two lines, path 2.5 mm.
SPEC_24: Final = _Spec(30, 24, 18, 2, 6, 16, 3)
#: 18 mm (112 dots).
SPEC_18: Final = _Spec(24, 20, 18, 2, 5, 12, 2)
#: 12 mm (70 dots): three lines of 2.5 mm text, none wrapped; a line box is 24 dots (ascent and
#: descent), the ink 18, so the boxes overlap by 2 dots (the ink does not).
SPEC_12: Final = _Spec(18, 18, 18, 1, 3, 10, -2)
#: 9 mm (50 dots): code and name on two lines of 2.5 mm text (2 x 24 dots).
SPEC_9: Final = _Spec(18, 18, 18, 1, 2, 8, 0)
#: 6 mm (32 dots): the name at 3.2 mm and the code at 2.5 mm on one line.
SPEC_6: Final = _Spec(18, 23, 18, 1, 2, 8, 0)
#: 3.5 mm (24 dots): one line of 2.5 mm text.
SPEC_ONE_LINE: Final = _Spec(18, 18, 18, 1, 2, 8, 0)
#: 9 mm text only: the name at 3.2 mm over the path and the code at 2.5 mm.
SPEC_TEXT_9: Final = _Spec(18, 23, 18, 1, 2, 8, 0)

#: Module size per strip in dots.
_ADDRESS_DOTS: Final = {24: 4, 18: 3, 12: 2}


def _paste_centred(canvas: Image.Image, qr: Image.Image, x: int) -> None:
    canvas.paste(qr, (x, (canvas.height - qr.height) // 2))


def _strip(
    facts: KeptFacts, qr: Image.Image | None, spec: _Spec, height: int, lines: int
) -> Image.Image:
    """The side-by-side strip: the QR code left (when there is one), the text block right."""
    text_x = spec.margin_px if qr is None else spec.margin_px + qr.width + spec.gap_px
    block = draw.compose_text(
        facts,
        sizes_px=spec.sizes_px,
        width=min(px(TEXT_MAX_MM), TAPE_MAX_LENGTH_PX - text_x - spec.margin_px),
        name_lines=spec.name_lines,
        lines=lines,
        gap=spec.line_gap_px,
        room=height,
    )
    length = min(text_x + draw.block_width(block) + spec.margin_px, TAPE_MAX_LENGTH_PX)
    canvas = Image.new("L", (length, height), 255)
    if qr is not None:
        _paste_centred(canvas, qr, spec.margin_px)
    draw.paint_block(
        ImageDraw.Draw(canvas), text_x, (height - draw.block_height(block)) // 2, block
    )
    return draw.finish(canvas)


def _one_line(
    facts: KeptFacts, qr: Image.Image | None, spec: _Spec, height: int, *, name_first: bool
) -> Image.Image:
    """One line: the code (mono, bold) and the name. On 6 mm tape the name leads, 3.2 mm, and
    the code follows (the QR code holds it too); on 3.5 mm tape the code leads. The name ends
    in ``…`` at the longest strip."""
    code_face = draw.font(draw.Face.CODE, spec.code_px)
    name_face = draw.font(draw.Face.NAME, spec.name_px)
    text_x = spec.margin_px if qr is None else spec.margin_px + qr.width + spec.gap_px
    code = printed_code(facts.code)
    code_w = draw.text_width(code, code_face)
    room = min(px(TEXT_MAX_MM), TAPE_MAX_LENGTH_PX - text_x - spec.margin_px) - code_w - spec.gap_px
    name = draw.ellipsize(draw.printable(facts.name, name_face), name_face, max(room, 0))
    name_w = draw.text_width(name, name_face)
    # the gap sits between the two texts only: the right margin is ``margin_px``
    gap = spec.gap_px if name else 0
    length = min(text_x + code_w + gap + name_w + spec.margin_px, TAPE_MAX_LENGTH_PX)
    canvas = Image.new("L", (length, height), 255)
    if qr is not None:
        _paste_centred(canvas, qr, spec.margin_px)
    pen = ImageDraw.Draw(canvas)
    if name_first:
        code_x, name_x = text_x + name_w + gap, text_x
    else:
        code_x, name_x = text_x, text_x + code_w + gap
    draw.text_line(pen, (code_x, (height - draw.line_height(code_face)) // 2), code, code_face)
    if name:
        draw.text_line(pen, (name_x, (height - draw.line_height(name_face)) // 2), name, name_face)
    return draw.finish(canvas)


def _text_only_9(facts: KeptFacts, height: int) -> Image.Image:
    """The 9 mm text-only label as drawn: the name large (3.1 mm) over the path (or brand and
    model) and the code (mono, bold). The line boxes overlap by 4 dots, the ink does not."""
    spec = SPEC_TEXT_9
    name_face = draw.font(draw.Face.NAME, spec.name_px)
    low_face = draw.font(draw.Face.PATH, spec.path_px)
    code_face = draw.font(draw.Face.CODE, spec.code_px)
    code = printed_code(facts.code)
    width = min(px(TEXT_MAX_MM), TAPE_MAX_LENGTH_PX - 2 * spec.margin_px)
    name = draw.ellipsize(draw.printable(facts.name, name_face), name_face, width)
    code_w = draw.text_width(code, code_face)
    third = draw.third_text(facts, low_face, width - code_w - spec.gap_px)
    low_w = code_w + (draw.text_width(third, low_face) + spec.gap_px if third else 0)
    length = min(
        spec.margin_px * 2 + max(draw.text_width(name, name_face), low_w), TAPE_MAX_LENGTH_PX
    )
    canvas = Image.new("L", (length, height), 255)
    pen = ImageDraw.Draw(canvas)
    top_h, low_h = draw.line_height(name_face), draw.line_height(code_face)
    overlap = top_h + low_h - height
    y = max(0, (height - (top_h + low_h - max(overlap, 0))) // 2)
    draw.text_line(pen, (spec.margin_px, y), name, name_face)
    y += top_h - max(overlap, 0)
    x = spec.margin_px
    if third:
        draw.text_line(pen, (x, y), third, low_face)
        x += draw.text_width(third, low_face) + spec.gap_px
    draw.text_line(pen, (x, y), code, code_face)
    return draw.finish(canvas)


def render_tape(facts: KeptFacts, qr_payload: str, variant: Variant, tape_mm: int) -> Image.Image:
    """The strip ``variant`` on P-touch ``tape_mm`` as the backend takes it.

    ``qr_payload`` is the address (the 24, 18 and 12 mm variants); the 9 and 6 mm codes hold the
    bare short code of ``facts``. Raises ``UnsupportedTapeError`` for a variant the width does
    not carry and ``QrPayloadTooLongError`` for an address that needs more than version 3.
    """
    if tape_mm not in TAPE_VARIANTS.get(variant.id, ()):
        raise UnsupportedTapeError(tape_mm=tape_mm, layout=variant.id)
    height = TAPE_GEOMETRY[tape_mm].printable_px
    if variant.id == "kept_tape":
        qr = draw.build_tape_qr(qr_payload, _ADDRESS_DOTS[tape_mm])
        return _strip(facts, qr, SPEC_24 if tape_mm == 24 else SPEC_18, height, variant.lines)
    if variant.id == "kept_tape_12":
        qr = draw.build_tape_qr(qr_payload, _ADDRESS_DOTS[12])
        return _strip(facts, qr, SPEC_12, height, variant.lines)
    if variant.id == "kept_tape_9_short":
        code_qr = draw.build_code_qr(facts.code, 2).image
        return _strip(facts, code_qr, SPEC_9, height, variant.lines)
    if variant.id == "one_line_short_6":
        code_qr = draw.build_code_qr(facts.code, 1).image
        return _one_line(facts, code_qr, SPEC_6, height, name_first=True)
    if variant.id == "text_only_9":
        return _text_only_9(facts, height)
    return _one_line(facts, None, SPEC_ONE_LINE, height, name_first=False)  # 3.5 mm
