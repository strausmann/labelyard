# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept facts on the sheet path (1.9.0 P5b, #551, Task 4).

A sheet item carries ``kept`` as part of its raw data; the label stored on the cell is the
label data as the job draws it, and a retry or "Print again" reads it back with
``LabelData.model_validate``. ``kept`` must survive each of those steps.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from app.integrations.kept.label import build_kept_facts
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import KeptFacts, LabelData
from app.schemas.label_layout import LabelOrientation
from app.schemas.sheet_print import SheetItem, SheetRawLabelData
from app.sheets import cell_label
from app.sheets.cell_label import cell_label_record
from app.sheets.print_service import resolve_items

FACTS = build_kept_facts(
    "container",
    name="Cables",
    brand="Acme",
    model="Stackbox 14",
    place_path=[],
    code="7KQ4MZ",
    style=KeptStyle.KIND_BAR,
    orientation=LabelOrientation.ALONG,
)


def _item() -> SheetItem:
    data = SheetRawLabelData(
        title="Acme Stackbox 14",
        primary_id="Cables",
        secondary=("Kept 7KQ-4MZ",),
        kept=FACTS,
    )
    return SheetItem(content_type=ContentType.QR_TWO_LINES, data=data)


async def test_the_sheet_raw_label_keeps_kept() -> None:
    resolved = await resolve_items([_item()], MagicMock(), source_app="kept")
    assert resolved[0].label.kept == FACTS


async def test_the_stored_cell_label_round_trips_and_is_readable() -> None:
    resolved = await resolve_items([_item()], MagicMock(), source_app="kept")
    label = resolved[0].label
    record = cell_label_record(
        source="kept",
        purpose="Cables",
        ref="7KQ4MZ",
        content_type=ContentType.QR_TWO_LINES,
        label_data=label.model_dump(mode="json"),
        allow_qr=True,
    )
    assert KeptFacts.model_validate(record["label_data"]["kept"]) == FACTS
    assert cell_label.readable(record) is not None
    assert LabelData.model_validate(record["label_data"]).kept == FACTS


def test_a_sheet_item_asking_for_kept_label_is_refused_cleanly_before_any_lookup() -> None:
    """Until the Kept cell renderer (Task 9) a sheet has no way to draw it: a 422, no KeyError."""
    import pytest
    from pydantic import ValidationError

    for kwargs in (
        {"data": SheetRawLabelData(kept=FACTS)},
        {"lookup": {"app": "kept", "identifier": "7KQ4MZ"}},
    ):
        with pytest.raises(ValidationError, match="kept_label cannot be drawn on a sheet"):
            SheetItem(content_type=ContentType.KEPT_LABEL, **kwargs)
