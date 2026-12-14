# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Expanding inbox lines into sheet items and splitting the overflow (P3 Task 11, spec 8.4)."""

from __future__ import annotations

from uuid import UUID, uuid4

from app.inbox.claims import ClaimedLine
from app.inbox.resolve import ResolvedLine
from app.inbox.sheet_plan import expand, expand_lines, next_sheet, placed_counts
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData

LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}


def _line(
    title: str,
    copies: int,
    *,
    source_app: str = "manual",
    item_ref: str | None = None,
    refreshable: bool = False,
    data_source: str = "stored",
    item_id: UUID | None = None,
    qr: str = "https://qr.example.invalid/x",
) -> ResolvedLine:
    line = ClaimedLine(
        id=item_id or uuid4(),
        version=2,
        kind="label",
        source_app=source_app,
        item_ref=item_ref,
        layout=dict(LAYOUT),
        copies=copies,
        snapshot={"title": title},
        refreshable=refreshable,
        snapshot_complete=True,
        image_id=None,
        medium_key=None,
    )
    label = LabelData(source_app=source_app, title=title, primary_id="P-1", qr_payload=qr)
    return ResolvedLine(line, label, data_source)  # type: ignore[arg-type]


def test_expand_makes_one_item_per_copy_in_order() -> None:
    a = _line("Milk", 2, source_app="grocy", item_ref="grcy:p:1", refreshable=True)
    b = _line("Bread", 1)

    items = expand_lines([a, b])

    assert [i.data.title for i in items if i.data] == ["Milk", "Milk", "Bread"]
    assert all(i.content_type is ContentType.QR_TWO_LINES for i in items)
    assert [i.source for i in items] == ["grocy", "grocy", "manual"]
    assert [i.ref for i in items] == ["grcy:p:1", "grcy:p:1", None]
    assert [i.purpose for i in items] == ["Milk", "Milk", "Bread"]
    assert all(i.lookup is None for i in items)  # raw data only: the lookup is the inbox's own
    expansion = expand([a, b])
    assert [(o.line_index, o.copy) for o in expansion.owners] == [(0, 1), (0, 2), (1, 1)]
    assert [h.from_lookup for h in expansion.hints] == [True, True, False]
    assert [h.data_source for h in expansion.hints] == ["stored"] * 3


def test_expand_clips_long_text_instead_of_failing() -> None:
    long = "T" * 900
    (item,) = expand_lines([_line(long, 1)])
    assert item.data is not None and item.data.title is not None
    assert len(item.data.title) <= 512
    assert item.purpose is not None and len(item.purpose) <= 120


def test_split_line_reports_n_of_m_copies() -> None:
    a = _line("Milk", 3)
    b = _line("Bread", 2)
    c = _line("Tea", 1)
    expansion = expand([a, b, c])

    # The sheet took four of the six copies: Milk fully, Bread one of two, Tea none.
    assert placed_counts(expansion, 4) == {a.line.id: 3, b.line.id: 1}
    assert [
        (n.inbox_item_id, n.copies_placed, n.copies_total) for n in next_sheet(expansion, 4)
    ] == [
        (b.line.id, 1, 2),
        (c.line.id, 0, 1),
    ]
    assert next_sheet(expansion, 6) == []
