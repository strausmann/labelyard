# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one bounds step of the print inbox and the conversions of a stored snapshot.

Every path that turns a looked-up or posted label into stored or printed data goes through
``to_snapshot``: it clips to the ``RawLabelData`` bounds instead of raising, so a lookup with a
long title or a big listing is stored shortened, not answered with a 500.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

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


def _field(source: LabelData | RawLabelData | Mapping[str, Any], name: str) -> Any:
    return source.get(name) if isinstance(source, Mapping) else getattr(source, name, None)


def _clip(value: str | None, limit: int) -> str | None:
    return None if value is None else value[:limit]


def _clip_item(entry: Any) -> dict[str, Any]:
    if isinstance(entry, Mapping):
        text, payload = entry.get("item"), entry.get("qr_payload")
    else:
        text, payload = entry.item, entry.qr_payload
    return {"item": _clip(text, RAW_TEXT_MAX), "qr_payload": _clip(payload, QR_PAYLOAD_MAX)}


def to_snapshot(label: LabelData | RawLabelData | Mapping[str, Any]) -> RawLabelData:
    """Clip ``label`` to the ``RawLabelData`` bounds; unknown keys (``source_app``) are dropped."""
    secondary = _field(label, "secondary") or ()
    items = _field(label, "items") or ()
    return RawLabelData.model_validate(
        {
            "title": _clip(_field(label, "title"), RAW_TEXT_MAX),
            "primary_id": _clip(_field(label, "primary_id"), RAW_TEXT_MAX),
            "qr_payload": _clip(_field(label, "qr_payload"), QR_PAYLOAD_MAX),
            "secondary": [_clip(s, RAW_TEXT_MAX) for s in list(secondary)[:RAW_SECONDARY_MAX]],
            "items": [_clip_item(i) for i in list(items)[:RAW_LISTING_MAX]],
            "swatch": _field(label, "swatch"),
        }
    )


def normalised_json(snapshot: RawLabelData) -> str:
    """The stored form: absent and ``None`` fields are the same, keys sorted."""
    dumped = snapshot.model_dump(mode="json", exclude_none=True)
    return json.dumps(dumped, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def snapshot_hash(snapshot: RawLabelData) -> str:
    return hashlib.sha256(normalised_json(snapshot).encode("utf-8")).hexdigest()


def snapshot_to_label(snapshot: RawLabelData, *, source_app: str) -> LabelData:
    return LabelData(
        source_app=source_app,
        title=snapshot.title,
        primary_id=snapshot.primary_id,
        qr_payload=snapshot.qr_payload,
        secondary=snapshot.secondary,
        items=tuple(LabelDataItem(item=i.item, qr_payload=i.qr_payload) for i in snapshot.items),
        swatch=snapshot.swatch,
    )


def snapshot_to_sheet_data(snapshot: RawLabelData) -> SheetRawLabelData:
    return SheetRawLabelData.model_validate(snapshot.model_dump())
