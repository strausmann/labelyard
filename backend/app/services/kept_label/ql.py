# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The side-by-side Kept style on QL rolls (1.9.0 P5b, #551, spec 5.2).

``kept_compact`` (QL 62 across, the QR geometry printed 2026-11-09), ``kept_large`` (QL 62
along) and ``kept_ql29`` (QL 29 along). The QR sits left in a fixed box at a fixed number of
dots per module; the code leads, bold, then the name and the path or brand and model. The
geometry is the mockup page's (``p5b-01``); the QR never shrinks or grows with the text.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from PIL import Image, ImageDraw

from app.schemas.label_data import KeptFacts
from app.services.kept_label import draw
from app.services.ql_layout import (
    ALONG_MAX_LENGTH_PX,
    QL29_PRINTABLE_PX,
    QL62_PRINTABLE_PX,
    QR_MODULES,
    TEXT_RIGHT_PX,
)

#: Quiet zone in modules: across the roll as the printed compact preset, along the feed.
QUIET_ACROSS_MODULES: Final = 4
QUIET_ALONG_MODULES: Final = 2


@dataclass(frozen=True)
class _Spec:
    """The numbers of one variant (mockup page, millimetres; text sizes are the em)."""

    module_dots: int
    code_mm: float
    name_mm: float
    path_mm: float
    name_lines: int
    margin_mm: float
    gap_mm: float
    line_gap_mm: float
    text_max_mm: float = 0.0
    """Along variants: the text column is at most this wide; the length follows the content."""

    @property
    def sizes_px(self) -> tuple[int, int, int]:
        return draw.mm(self.code_mm), draw.mm(self.name_mm), draw.mm(self.path_mm)


COMPACT: Final = _Spec(6, 4.4, 3.6, 2.7, 2, 1.5, 2.0, 0.4)
LARGE: Final = _Spec(14, 7.0, 5.2, 3.6, 2, 3.0, 3.5, 0.8, text_max_mm=110.0)
QL29: Final = _Spec(8, 4.2, 3.6, 2.7, 2, 2.0, 2.0, 0.4, text_max_mm=60.0)


def _paste_qr(canvas: Image.Image, qr: Image.Image, box: tuple[int, int, int, int]) -> None:
    """Centre ``qr`` in ``box`` (x, y, width, height)."""
    x, y, w, h = box
    canvas.paste(qr, (x + (w - qr.width) // 2, y + (h - qr.height) // 2))


def render_compact(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """The compact label across the 62 mm roll: 696 dots wide, the length follows the text."""
    spec = COMPACT
    dots = spec.module_dots
    qr = draw.build_qr(
        qr_payload, dots, quiet_across=QUIET_ACROSS_MODULES, quiet_along=QUIET_ALONG_MODULES
    )  # refuses before any text work
    box_w = (QR_MODULES + 2 * QUIET_ACROSS_MODULES) * dots
    box_h = (QR_MODULES + 2 * QUIET_ALONG_MODULES) * dots
    text_x = box_w + draw.mm(spec.gap_mm)
    block = draw.compose_text(
        facts,
        sizes_px=spec.sizes_px,
        width=QL62_PRINTABLE_PX - text_x - TEXT_RIGHT_PX,
        name_lines=spec.name_lines,
        lines=3,
        gap=draw.mm(spec.line_gap_mm),
    )
    margin = draw.mm(spec.margin_mm)
    height = min(max(box_h, draw.block_height(block)) + 2 * margin, ALONG_MAX_LENGTH_PX)
    canvas = Image.new("L", (QL62_PRINTABLE_PX, height), 255)
    _paste_qr(canvas, qr, (0, 0, box_w, height))
    draw.paint_block(
        ImageDraw.Draw(canvas), text_x, (height - draw.block_height(block)) // 2, block
    )
    return draw.finish(canvas)


def _render_along(facts: KeptFacts, qr_payload: str, spec: _Spec, band: int) -> Image.Image:
    qr = draw.build_qr(
        qr_payload,
        spec.module_dots,
        quiet_across=QUIET_ALONG_MODULES,
        quiet_along=QUIET_ALONG_MODULES,
    )  # refuses before any text work
    margin = draw.mm(spec.margin_mm)
    box = (QR_MODULES + 2 * QUIET_ALONG_MODULES) * spec.module_dots
    text_x = margin + box + draw.mm(spec.gap_mm)
    block = draw.compose_text(
        facts,
        sizes_px=spec.sizes_px,
        width=min(draw.mm(spec.text_max_mm), ALONG_MAX_LENGTH_PX - text_x - margin),
        name_lines=spec.name_lines,
        lines=3,
        gap=draw.mm(spec.line_gap_mm),
        room=band - 2 * margin,
    )
    length = min(text_x + draw.block_width(block) + margin, ALONG_MAX_LENGTH_PX)
    canvas = Image.new("L", (length, band), 255)
    _paste_qr(canvas, qr, (margin, (band - box) // 2, box, box))
    draw.paint_block(ImageDraw.Draw(canvas), text_x, (band - draw.block_height(block)) // 2, block)
    return draw.finish(canvas)


def render_large(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """The large label along the 62 mm roll: a band 696 dots high, the length follows the text."""
    return _render_along(facts, qr_payload, LARGE, QL62_PRINTABLE_PX)


def render_ql29(facts: KeptFacts, qr_payload: str) -> Image.Image:
    """The label along the 29 mm roll: a band 306 dots high, the length follows the text."""
    return _render_along(facts, qr_payload, QL29, QL29_PRINTABLE_PX)
