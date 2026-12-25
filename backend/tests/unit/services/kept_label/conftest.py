# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Invented items for the Kept renderer tests: the mockup page's, and the worst-case names.

Every name, code and host is invented (``*.example.invalid``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

import pytest
import zxingcpp
from app.integrations.kept.glyphs import PATH_SEPARATOR
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import KeptFacts, LabelData
from app.schemas.label_layout import LabelOrientation
from app.services.kept_label import draw
from PIL import Image

#: The pinned address: 37 characters, QR version 3 (29 modules): the box the variants are sized for.
ADDRESS: Final = "https://kept.example.invalid/l/K7D2QX"
CODE: Final = "K7D2QX"
PRINTED: Final = "K7D-2QX"
PATH_TEXT: Final = PATH_SEPARATOR.join(("Basement", "Workshop", "Shelf 2"))

LONG_WORD: Final = "Donaudampfschifffahrtsgesellschaftskapitaenskajuete"[:50]
WORST_NAMES: Final = {
    "wide_letters": "W" * 60,
    "one_long_word": LONG_WORD,
    "emoji": "Tool box \N{TOOLBOX} " * 6,
    "right_to_left": "صندوق الأدوات " * 4,
}


def facts(**changes: Any) -> KeptFacts:
    """A thing in a shelf, in Kept's style; ``changes`` replace any field."""
    fields: dict[str, Any] = {
        "kind": "thing",
        "code": CODE,
        "name": "Cordless drill",
        "place_path": ("Basement", "Workshop", "Shelf 2"),
        "style": KeptStyle.KEPT,
        "orientation": None,
    }
    fields.update(changes)
    return KeptFacts(**fields)


def data(kept: KeptFacts | None = None, **changes: Any) -> LabelData:
    """The label data of a Kept label: the facts and the address."""
    fields: dict[str, Any] = {
        "source_app": "kept",
        "kept": kept if kept is not None else facts(),
        "qr_payload": ADDRESS,
    }
    fields.update(changes)
    return LabelData(**fields)


def no_facts(**changes: Any) -> LabelData:
    """Label data without the facts of a Kept label."""
    return LabelData(source_app="kept", qr_payload=ADDRESS, **changes)


def decode(image: Image.Image) -> list[str]:
    """What a phone would read from the rendered bitmap (a white frame is added)."""
    gray = image.convert("L")
    framed = Image.new("L", (gray.width + 40, gray.height + 40), 255)
    framed.paste(gray, (20, 20))
    found = zxingcpp.read_barcodes(framed, formats=zxingcpp.barcode_formats_from_str("QRCode"))
    return [r.text for r in found]


def ink_box(
    image: Image.Image, area: tuple[int, int, int, int] | None = None
) -> tuple[int, int, int, int]:
    """The bounding box (left, top, right, bottom) of the ink in ``area`` of ``image``."""
    gray = image.convert("L")
    if area is not None:
        gray = gray.crop(area)
    box = gray.point(lambda v: 255 if v < 128 else 0).getbbox()
    assert box is not None, "no ink"
    left, top = (area[0], area[1]) if area is not None else (0, 0)
    return (box[0] + left, box[1] + top, box[2] + left, box[3] + top)


def qr_ink(image: Image.Image, dots: int) -> tuple[int, int, int, int]:
    """The ink box of the QR symbol, found by decoding and cropped with its quiet zone (two
    modules) so that any text near the code shows up as ink beyond the symbol."""
    gray = image.convert("L")
    framed = Image.new("L", (gray.width + 40, gray.height + 40), 255)
    framed.paste(gray, (20, 20))
    found = zxingcpp.read_barcodes(framed, formats=zxingcpp.barcode_formats_from_str("QRCode"))
    assert len(found) == 1, "the QR code does not decode"
    corners = found[0].position
    xs = [corners.top_left.x, corners.bottom_right.x, corners.top_right.x, corners.bottom_left.x]
    ys = [corners.top_left.y, corners.bottom_right.y, corners.top_right.y, corners.bottom_left.y]
    cx, cy = (min(xs) + max(xs)) // 2 - 20, (min(ys) + max(ys)) // 2 - 20
    half = 29 * dots // 2 + 2 * dots
    area = (
        max(cx - half, 0),
        max(cy - half, 0),
        min(cx + half, image.width),
        min(cy + half, image.height),
    )
    return ink_box(image, area)


def assert_whole_dots(image: Image.Image, box: tuple[int, int, int, int], dots: int) -> None:
    """Every module of the symbol in ``box`` is a uniform ``dots`` x ``dots`` square."""
    left, top, right, bottom = box
    assert (right - left) % dots == 0 and (bottom - top) % dots == 0, "not a whole number of dots"
    symbol = image.convert("L").crop(box)
    modules = ((right - left) // dots, (bottom - top) // dots)
    small = symbol.resize(modules, Image.Resampling.NEAREST)
    assert small.resize(symbol.size, Image.Resampling.NEAREST).tobytes() == symbol.tobytes()


@pytest.fixture
def make_facts() -> Callable[..., KeptFacts]:
    return facts


@pytest.fixture
def make_data() -> Callable[..., LabelData]:
    return data


ALONG: Final = LabelOrientation.ALONG
ACROSS: Final = LabelOrientation.ACROSS


@dataclass(frozen=True)
class Drawn:
    """One text drawn through ``draw.text_line``: what, how large (em in dots), where (top-left)
    and in which colour (0 black, 255 white on a bar)."""

    text: str
    size: int
    xy: tuple[int, int]
    fill: int


@pytest.fixture
def text_spy(monkeypatch: pytest.MonkeyPatch) -> list[Drawn]:
    """Every text a render draws, in drawing order."""
    calls: list[Drawn] = []
    real = draw.text_line

    def spy(pen: Any, xy: tuple[int, int], text: str, face: Any, fill: int = 0) -> None:
        calls.append(Drawn(text, int(face.size), xy, fill))
        real(pen, xy, text, face, fill)

    monkeypatch.setattr(draw, "text_line", spy)
    return calls
