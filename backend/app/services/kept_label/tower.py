# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Tower (1.9.0 P5b, #551, spec 5.2): stacked by nature, the QR code on top, then the name,
the path (or brand and model) and the code, all centred.

``tower`` on QL 62 (12 dots per module, about 62 x 64 mm), ``tower_ql29`` on the 29 mm roll (8 dots
per module, the path on one line showing its last two steps) and ``tower_tape`` on 24 and 18 mm
tape (drawn upright, ``render_kept_label`` turns it into the band). The mockup page's numbers
(``p5b-01``); the QR code never shrinks.
"""

from __future__ import annotations

from typing import Final

from PIL import Image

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
    flow,
    name_lines,
    path_lines,
    qr_block,
    text_blocks,
)
from app.services.kept_label.tape import TAPE_MAX_LENGTH_PX, px
from app.services.ql_layout import (
    KEPT_ACROSS_MAX_LENGTH_PX,
    QL29_PRINTABLE_PX,
    QL62_PRINTABLE_PX,
)

#: Variants drawn on tape here and the widths that carry them.
TAPE_VARIANTS: Final = {"tower_tape": (24, 18)}
#: QL 62 (300 dpi): name 6.0 mm (two lines), path 3.0 mm, code 4.6 mm; QR 12 dots per module.
TOWER_QL: Final = StackSpec(
    draw.mm(4.6),
    draw.mm(6.0),
    draw.mm(3.0),
    2,
    draw.mm(2.5),
    draw.mm(2.5),
    draw.mm(2),
    draw.mm(0.7),
)
TOWER_DOTS: Final = 12
#: QL 29 (300 dpi): name 3.0 mm, path 2.5 mm, code 3.4 mm; QR 8 dots per module.
TOWER_QL29: Final = StackSpec(
    draw.mm(3.4),
    draw.mm(3.0),
    draw.mm(2.5),
    2,
    draw.mm(1.2),
    draw.mm(1.2),
    draw.mm(1.5),
    draw.mm(0.7),
)
TOWER_QL29_DOTS: Final = 8
#: The 29 mm roll's path shows these last steps (spec 7).
QL29_LAST_STEPS: Final = 2
#: Tape (180 dpi): name 2.6 / 2.5 mm on up to three lines, path 2.5 mm, code 3.4 / 3.2 mm.
TOWER_TAPE: Final = {
    24: StackSpec(px(3.4), px(2.6), px(2.5), 3, 4, 8, 8, 4, 2),
    18: StackSpec(px(3.2), px(2.5), px(2.5), 3, 3, 8, 7, 3, 2),
}


def _tower(
    facts: KeptFacts,
    qr: Image.Image,
    spec: StackSpec,
    width: int,
    max_length: int,
    *,
    last_steps: int | None = None,
) -> Image.Image:
    """The Tower: the QR code centred on top, then the name, the path and the code, centred."""
    text_w = width - 2 * spec.pad_x
    name_face = draw.font(draw.Face.NAME, spec.name)
    path_face = draw.font(draw.Face.PATH, spec.path)
    code_face = draw.font(draw.Face.CODE, spec.code)
    path = path_lines(facts, path_face, text_w, spec.path_lines, last_steps=last_steps)

    def build(count: int) -> list[Block]:
        return [
            qr_block(qr, width, None),
            *text_blocks(
                [
                    (name_lines(facts, name_face, text_w, count), name_face),
                    (path, path_face),
                    ([printed_code(facts.code)], code_face),
                ],
                x=0,
                width=width,
                first_gap=spec.gap,
                gap=spec.line_gap,
                centred=True,
            ),
        ]

    return flow(
        width,
        build,
        name_lines=spec.name_lines,
        top=spec.pad_y,
        bottom=spec.pad_y,
        max_length=max_length,
    )


def render_tower(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """The Tower on the 62 mm roll (across): 696 dots wide, the QR code at 12 dots per module on
    top; the length follows the content (about 64 mm), at most 200 mm."""
    qr = draw.build_qr(
        qr_payload, TOWER_DOTS, quiet_across=QUIET_MODULES, quiet_along=QUIET_MODULES
    )  # refuses before any text work
    return _tower(facts, qr, TOWER_QL, QL62_PRINTABLE_PX, KEPT_ACROSS_MAX_LENGTH_PX)


def render_tower_ql29(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """The Tower across the 29 mm roll: 306 dots wide, the QR code at 8 dots per module (box
    22.4 mm), the path on one line with its last two steps."""
    qr = draw.build_qr(
        qr_payload, TOWER_QL29_DOTS, quiet_across=QUIET_MODULES, quiet_along=QUIET_MODULES
    )
    return _tower(
        facts,
        qr,
        TOWER_QL29,
        QL29_PRINTABLE_PX,
        KEPT_ACROSS_MAX_LENGTH_PX,
        last_steps=QL29_LAST_STEPS,
    )


def render_tower_tape(facts: KeptFacts, qr_payload: str, tape_mm: int) -> Image.Image:
    """The Tower on 24 or 18 mm tape, upright: the printable dots wide, the QR code across it
    (4 / 3 dots per module, centred), then the name, the path and the code."""
    if tape_mm not in TAPE_VARIANTS["tower_tape"]:
        raise UnsupportedTapeError(tape_mm=tape_mm, layout="tower_tape")
    qr = draw.build_tape_qr(qr_payload, TAPE_DOTS[tape_mm])
    return _tower(
        facts, qr, TOWER_TAPE[tape_mm], TAPE_GEOMETRY[tape_mm].printable_px, TAPE_MAX_LENGTH_PX
    )
