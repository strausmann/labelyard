# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one bounds step and the conversions of a stored snapshot (P3 spec 6.1, 10)."""

from __future__ import annotations

from app.inbox.snapshot import snapshot_hash, snapshot_to_label, snapshot_to_sheet_data, to_snapshot
from app.schemas.label_data import LabelData
from app.schemas.label_data_item import LabelDataItem
from app.schemas.print_request import (
    QR_PAYLOAD_MAX,
    RAW_LISTING_MAX,
    RAW_SECONDARY_MAX,
    RAW_TEXT_MAX,
    RawLabelData,
)
from app.schemas.sheet_print import SheetRawLabelData


def _oversized() -> LabelData:
    return LabelData(
        source_app="grocy",
        title="T" * 600,
        primary_id="P" * 513,
        qr_payload="https://x.example.invalid/" + "q" * 600,
        secondary=tuple(f"line {i} " + "s" * 600 for i in range(12)),
        items=tuple(
            LabelDataItem(item=f"row {i} " + "r" * 600, qr_payload="c" * 700) for i in range(150)
        ),
    )


def test_lookup_over_the_bounds_is_clipped_not_a_500() -> None:
    snap = to_snapshot(_oversized())
    assert isinstance(snap, RawLabelData)
    assert len(snap.title or "") == RAW_TEXT_MAX
    assert len(snap.primary_id or "") == RAW_TEXT_MAX
    assert len(snap.qr_payload or "") == QR_PAYLOAD_MAX
    assert len(snap.secondary) == RAW_SECONDARY_MAX
    assert all(len(s) <= RAW_TEXT_MAX for s in snap.secondary)
    assert len(snap.items) == RAW_LISTING_MAX
    assert all(len(i.item) <= RAW_TEXT_MAX for i in snap.items)
    assert all(len(i.qr_payload or "") <= QR_PAYLOAD_MAX for i in snap.items)
    assert snap.secondary[0].startswith("line 0 ")  # the first lines survive, the tail goes


def test_mapping_input_is_clipped_the_same_way_and_unknown_keys_are_ignored() -> None:
    snap = to_snapshot(
        {
            "source_app": "kept",
            "title": "x" * 700,
            "secondary": ["a"] * 11,
            "items": [{"item": "i" * 600}] * 101,
            "unrelated": 1,
        }
    )
    assert len(snap.title or "") == RAW_TEXT_MAX
    assert len(snap.secondary) == RAW_SECONDARY_MAX
    assert len(snap.items) == RAW_LISTING_MAX
    assert len(snap.items[0].item) == RAW_TEXT_MAX


def test_wrong_typed_upstream_values_are_coerced_or_dropped_not_raised() -> None:
    snap = to_snapshot(
        {
            "title": 4711,
            "primary_id": ["not", "text"],
            "secondary": ["kept", None, 3, {"x": 1}],
            "items": [{"item": "ok"}, {"item": None}, {"item": 7, "qr_payload": 8}, "stray"],
        }
    )
    assert snap.title == "4711" and snap.primary_id is None
    assert snap.secondary == ("kept", "3")
    assert [(i.item, i.qr_payload) for i in snap.items] == [("ok", None), ("7", "8")]
    assert to_snapshot({"secondary": "one line"}).secondary == ("one line",)
    assert to_snapshot({"secondary": 5, "items": "abc"}).secondary == ()
    assert to_snapshot({"title": True}).title is None


def test_small_label_is_unchanged() -> None:
    label = LabelData(source_app="grocy", title="Milk", primary_id="12", qr_payload="grcy:p:12")
    snap = to_snapshot(label)
    assert (snap.title, snap.primary_id, snap.qr_payload) == ("Milk", "12", "grcy:p:12")
    assert snap.secondary == () and snap.items == ()


def test_snapshot_hash_is_stable_and_follows_content() -> None:
    a = to_snapshot(LabelData(source_app="grocy", title="Milk", secondary=("a", "b")))
    b = to_snapshot({"title": "Milk", "secondary": ["a", "b"]})
    assert snapshot_hash(a) == snapshot_hash(b)
    assert len(snapshot_hash(a)) == 64
    assert snapshot_hash(to_snapshot({"title": "Milk", "secondary": ["b", "a"]})) != snapshot_hash(
        a
    )
    assert snapshot_hash(to_snapshot({"title": "Milk 2"})) != snapshot_hash(a)
    # the source_app tag is not part of the snapshot
    assert snapshot_hash(to_snapshot(LabelData(source_app="x", title="Milk"))) == snapshot_hash(
        to_snapshot(LabelData(source_app="y", title="Milk"))
    )


def test_snapshot_to_label_carries_every_field() -> None:
    snap = to_snapshot(
        {
            "title": "Milk",
            "primary_id": "12",
            "qr_payload": "grcy:p:12",
            "secondary": ["best before"],
            "items": [{"item": "row", "qr_payload": "r1"}],
        }
    )
    label = snapshot_to_label(snap, source_app="grocy")
    assert isinstance(label, LabelData)
    assert label.source_app == "grocy"
    assert (label.title, label.primary_id, label.qr_payload) == ("Milk", "12", "grcy:p:12")
    assert label.secondary == ("best before",)
    assert (label.items[0].item, label.items[0].qr_payload) == ("row", "r1")
    assert to_snapshot(label) == snap  # a round trip is lossless


def test_snapshot_to_sheet_data_keeps_the_content() -> None:
    snap = to_snapshot({"title": "Milk", "secondary": ["a"], "items": [{"item": "row"}]})
    sheet = snapshot_to_sheet_data(snap)
    assert isinstance(sheet, SheetRawLabelData)
    assert sheet.title == "Milk" and sheet.secondary == ("a",)
    assert sheet.items[0].item == "row"
