# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The kind symbols of the Kind bar: a hexagon (thing), a box (container) and a pin (place)
(1.9.0 P5b, #551), drawn by ``ImageDraw`` in the mockup's 24 x 24 grid.

A symbol is drawn **white on the black bar**; its details (the cube edges, the lid slot, the pin's
dot) are the bar's black. Each draws into the box it gets, any size from tape (about 25 dots) up.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from PIL import ImageDraw

from app.integrations.kept.lines import Kind

Box = tuple[int, int, int, int]
Symbol = Callable[[ImageDraw.ImageDraw, Box], None]

_WHITE: Final = 255
_BAR: Final = 0
_GRID: Final = 24.0


class _Grid:
    """Maps the mockup's 24 x 24 grid into a pixel box."""

    def __init__(self, box: Box) -> None:
        left, top, right, bottom = box
        self.left, self.top = left, top
        self.w, self.h = right - left, bottom - top

    def x(self, v: float) -> float:
        return self.left + v / _GRID * self.w

    def y(self, v: float) -> float:
        return self.top + v / _GRID * self.h

    def pt(self, vx: float, vy: float) -> tuple[float, float]:
        return self.x(vx), self.y(vy)

    def rect(self, x0: float, y0: float, x1: float, y1: float) -> list[float]:
        return [self.x(x0), self.y(y0), self.x(x1) - 1, self.y(y1) - 1]

    @property
    def stroke(self) -> int:
        return max(1, round(min(self.w, self.h) / 14))


def _hexagon(pen: ImageDraw.ImageDraw, box: Box) -> None:
    """A cube seen from the corner: a white hexagon with the three edges that meet in its centre."""
    g = _Grid(box)
    corners = [(12, 1.5), (21.5, 7), (21.5, 17), (12, 22.5), (2.5, 17), (2.5, 7)]
    pen.polygon([g.pt(*c) for c in corners], fill=_WHITE)
    centre = g.pt(12, 12)
    for end in ((2.8, 7), (21.2, 7), (12, 22.2)):
        pen.line([centre, g.pt(*end)], fill=_BAR, width=g.stroke)


def _box(pen: ImageDraw.ImageDraw, box: Box) -> None:
    """A box with a lid and a slot in its front."""
    g = _Grid(box)
    pen.rectangle(g.rect(3, 8, 21, 20), fill=_WHITE)
    pen.rectangle(g.rect(1.5, 3.5, 22.5, 8.5), fill=_WHITE)
    pen.rectangle(g.rect(9, 11, 15, 13.4), fill=_BAR)


def _pin(pen: ImageDraw.ImageDraw, box: Box) -> None:
    """A map pin: a round head, a point below, a dot in the head."""
    g = _Grid(box)
    pen.ellipse([g.x(4), g.y(1.5), g.x(20) - 1, g.y(17.4) - 1], fill=_WHITE)
    pen.polygon([g.pt(4.6, 13.5), g.pt(12, 22.5), g.pt(19.4, 13.5)], fill=_WHITE)
    pen.ellipse([g.x(9), g.y(6.4), g.x(15) - 1, g.y(12.4) - 1], fill=_BAR)


_SYMBOLS: Final[dict[Kind, Symbol]] = {"thing": _hexagon, "container": _box, "place": _pin}


def symbol_for(kind: Kind) -> Symbol:
    """The drawer of the symbol of ``kind``: ``draw(pen, (left, top, right, bottom))``."""
    return _SYMBOLS[kind]
