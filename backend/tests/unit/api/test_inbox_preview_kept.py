# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The inbox preview draws a Kept label as the print does (1.9.0 P5b, plan Task 10, review M2).

``_tape_layout`` resolved a Kept line with ``resolve_layout``, which refuses ``across`` on QL 29
and P-touch tape where the print draws along or the band. The preview takes the print's direction.
"""

from __future__ import annotations

import io
from types import SimpleNamespace
from typing import Any

import pytest
from app.api.routes.inbox_preview import _draw_tape, _tape_layout
from app.printer_backends.exceptions import UnsupportedTapeError
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation
from app.services.kept_label import kept_label_direction
from app.services.layout_engine import LayoutEngine
from PIL import Image, ImageChops

from tests.unit.services.kept_label.conftest import ADDRESS, facts

ACROSS = LabelOrientation.ACROSS
PRINTER: Any = SimpleNamespace(layout_defaults=None)
KEPT = ContentType.KEPT_LABEL


def label(**changes: Any) -> LabelData:
    return LabelData(source_app="kept", kept=facts(**changes), qr_payload=ADDRESS)


@pytest.mark.parametrize("tape_mm", [29, 24, 12, 9])
@pytest.mark.parametrize("style", [KeptStyle.KEPT, KeptStyle.TOWER])
def test_the_preview_of_an_across_kept_line_equals_the_print(
    tape_mm: int, style: KeptStyle
) -> None:
    data = label(style=style, orientation=ACROSS)
    orientation, preset = _tape_layout(PRINTER, tape_mm, KEPT, ACROSS, None, data)
    assert (orientation, preset) == (kept_label_direction(tape_mm, data), None)
    shown = Image.open(io.BytesIO(_draw_tape(data, KEPT, tape_mm, orientation, preset)))
    printed = LayoutEngine().render(tape_mm, KEPT, data)
    assert shown.size == printed.size
    assert ImageChops.difference(shown.convert("L"), printed.convert("L")).getbbox() is None


def test_a_generic_label_across_on_p_touch_tape_is_still_refused() -> None:
    """Counter: the Kept rule must not swallow the refusal of the other labels."""
    with pytest.raises(UnsupportedTapeError):
        _tape_layout(PRINTER, 24, ContentType.QR_TWO_LINES, ACROSS, None, label())


def test_without_the_facts_the_generic_rule_applies() -> None:
    bare = LabelData(source_app="kept", qr_payload=ADDRESS)
    with pytest.raises(UnsupportedTapeError):
        _tape_layout(PRINTER, 24, KEPT, ACROSS, None, bare)


# --- the answer names the variant the drawing uses (whole-branch review I2) ---------------------


@pytest.mark.parametrize(
    ("cell", "radius"),
    [((7000, 3600), None), ((6670, 2540), None), ((2500, 1000), None), ((3810, 2120), 1000)],
    ids=["70x36", "66.7x25.4", "25x10", "rounded_38x21"],
)
def test_the_preview_and_the_check_name_the_variant_the_cell_drawing_uses(
    cell: tuple[int, int], radius: int | None
) -> None:
    """``kept_medium`` took the content box (the cell minus its inset); the drawing takes the
    cell. On a 70 x 36 cell the box is 68 x 34, a size the drawing never sees."""
    from unittest.mock import MagicMock

    from app.api.routes.inbox_preview import Medium, kept_answer
    from app.services.kept_label.cell import cell_variant
    from app.sheets.cell_render import content_box
    from app.sheets.geometry import Geometry

    w, h = cell
    g = Geometry("A4", 21000, 29700, w, h, 1, 1, w, h, 0, 0, radius, "rectangle")
    box = content_box(g, 1)
    medium = Medium(MagicMock(), cell_mm=(box.w / 100, box.h / 100), allow_qr=True, geometry=g)
    data = label(style=KeptStyle.HEADLINE)
    assert data.kept is not None
    answer = kept_answer(KEPT, data, medium)
    assert answer is not None and answer[0] is not None
    drawn = cell_variant(data.kept, None, box.w / 100, box.h / 100, g)
    assert answer[0].id == drawn.id
    assert answer[0].fallback_from == (str(drawn.fallback_from) if drawn.fallback_from else None)
