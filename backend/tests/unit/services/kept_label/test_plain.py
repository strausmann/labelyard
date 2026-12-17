# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The plain Kept label is the P4 label (1.9.0 P5b, #551, spec 5.3, plan Task 5)."""

from __future__ import annotations

from typing import Any

import pytest
from app.integrations.kept.label import kept_lines
from app.integrations.kept.lines import fit_content_type, line_map
from app.printer_backends.exceptions import UnsupportedTapeError
from app.schemas.content_type import ContentType
from app.schemas.label_data import KeptFacts, LabelData
from app.services.kept_label import render_plain
from app.services.kept_label.plain import plain_request
from app.services.layout_engine import LayoutEngine
from PIL import Image

from tests.unit.services.kept_label.conftest import ADDRESS, CODE, PATH_TEXT, data, facts

ENGINE = LayoutEngine()

KINDS: dict[str, dict[str, Any]] = {
    "thing": {},
    "place": {"kind": "place", "name": "Workshop", "place_path": ("Basement", "Workshop")},
    "container": {
        "kind": "container",
        "name": "Cable box",
        "brand_model": "Acme CB-14",
        "place_path": (),
    },
    "loose_thing": {"place_path": ()},
}


def _p4_label(tape_mm: int, kept: KeptFacts) -> Image.Image:
    """What P4 printed: the facts through the old three-line map and the generic layout."""
    lines = kept_lines(
        kept.kind,
        name=kept.name,
        brand=kept.brand_model,
        model=None,
        place_path=kept.place_path,
        code=CODE,
    )
    old = LabelData(source_app="kept", qr_payload=ADDRESS, **line_map(kept.kind).apply(lines))
    return ENGINE.render(tape_mm, ContentType(fit_content_type("qr_three_lines", lines)), old)


@pytest.mark.parametrize("changes", KINDS.values(), ids=KINDS.keys())
@pytest.mark.parametrize("tape_mm", [102, 62])
def test_the_plain_label_equals_the_p4_label(tape_mm: int, changes: dict[str, Any]) -> None:
    kept = facts(**changes)
    label = data(kept)
    plain = render_plain(
        kept, label, lambda content_type, generic: ENGINE.render(tape_mm, content_type, generic)
    )
    assert plain.tobytes() == _p4_label(tape_mm, kept).tobytes()
    assert plain.size == _p4_label(tape_mm, kept).size


def test_ql_102_prints_the_plain_label_through_the_engine() -> None:
    kept = facts()
    image = ENGINE.render(102, ContentType.KEPT_LABEL, data(kept))
    assert image.tobytes() == _p4_label(102, kept).tobytes()
    assert image.width == 1164  # the P4 across label of the 102 mm roll


@pytest.mark.parametrize("tape_mm", [38, 50, 54])
def test_the_rolls_without_a_generic_layout_answer_unsupported_tape_as_before(tape_mm: int) -> None:
    with pytest.raises(UnsupportedTapeError) as excinfo:
        ENGINE.render(tape_mm, ContentType.KEPT_LABEL, data())
    assert excinfo.value.tape_mm == tape_mm


def test_the_plain_request_carries_the_lines_and_not_the_facts() -> None:
    content_type, generic = plain_request(facts(), data())
    assert content_type is ContentType.QR_THREE_LINES
    assert generic.kept is None and generic.qr_payload == ADDRESS
    assert generic.primary_id == "Cordless drill"  # line 1: the name
    assert generic.title == PATH_TEXT  # line 2: the path
    assert generic.secondary == ("Kept K7D-2QX",)  # line 3: the code


def test_a_thing_outside_any_place_asks_for_fewer_lines() -> None:
    content_type, _ = plain_request(facts(place_path=()), data())
    assert content_type is ContentType.QR_TWO_LINES
