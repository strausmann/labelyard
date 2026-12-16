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

from pydantic import ValidationError

from app.schemas.label_data import KeptFacts, LabelData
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


def _text(value: object) -> str | None:
    """An upstream text field: a string stays, a number is written out, anything else drops."""
    if isinstance(value, str):
        return value
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)
    return None


def _clip(value: object, limit: int) -> str | None:
    text = _text(value)
    return None if text is None else text[:limit]


def _clip_item(entry: Any) -> dict[str, Any] | None:
    if isinstance(entry, Mapping):
        text, payload = entry.get("item"), entry.get("qr_payload")
    else:
        text, payload = getattr(entry, "item", None), getattr(entry, "qr_payload", None)
    item = _clip(text, RAW_TEXT_MAX)
    if item is None:
        return None  # a listing entry without text carries nothing
    return {"item": item, "qr_payload": _clip(payload, QR_PAYLOAD_MAX)}


def _secondary(value: object) -> list[str]:
    """Secondary lines: one string is one line, ``None`` and non-text entries are dropped."""
    if isinstance(value, str):
        entries: list[object] = [value]
    elif isinstance(value, list | tuple):
        entries = list(value)
    else:
        return []
    lines = (_clip(entry, RAW_TEXT_MAX) for entry in entries)
    return [line for line in lines if line is not None][:RAW_SECONDARY_MAX]


def _kept(value: object) -> KeptFacts | None:
    """The Kept facts of an upstream label: bounded by the model itself, ``None`` when unreadable.

    ``KeptFacts`` cuts every text to its bound, so a long path is stored shortened; a value that
    is no facts at all (an unknown field, a bad code, the wrong type) is dropped, not raised on,
    like every other field here.
    """
    if value is None or isinstance(value, KeptFacts):
        return value
    if not isinstance(value, Mapping):
        return None
    try:
        return KeptFacts.model_validate(value)
    except ValidationError:
        return None


def to_snapshot(label: LabelData | RawLabelData | Mapping[str, Any]) -> RawLabelData:
    """Clip ``label`` to the ``RawLabelData`` bounds; unknown keys (``source_app``) are dropped.

    A value of the wrong type from an upstream answer is coerced or dropped, never raised on: a
    number becomes its text, a lone string is one secondary line, ``None`` and other types in a
    text position are left out.
    """
    raw_items = _field(label, "items")
    entries = list(raw_items) if isinstance(raw_items, list | tuple) else []
    items = [i for i in map(_clip_item, entries) if i is not None][:RAW_LISTING_MAX]
    return RawLabelData.model_validate(
        {
            "title": _clip(_field(label, "title"), RAW_TEXT_MAX),
            "primary_id": _clip(_field(label, "primary_id"), RAW_TEXT_MAX),
            "qr_payload": _clip(_field(label, "qr_payload"), QR_PAYLOAD_MAX),
            "secondary": _secondary(_field(label, "secondary")),
            "items": items,
            "swatch": _field(label, "swatch"),
            "kept": _kept(_field(label, "kept")),
        }
    )


def normalised_json(snapshot: RawLabelData) -> str:
    """The stored form: absent and ``None`` fields are the same, keys sorted."""
    dumped = snapshot.model_dump(mode="json", exclude_none=True)
    return json.dumps(dumped, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def snapshot_hash(snapshot: RawLabelData) -> str:
    """The hash of the label's content. The ``kept`` facts are left out (decided, 1.9.0 P5b):

    the lines they come from are in the hash already, so identical items still merge, and a hash
    stored before the facts existed stays valid (no migration). The facts are in the stored form
    (:func:`normalised_json`), only not in this hash.
    """
    dumped = snapshot.model_dump(mode="json", exclude_none=True, exclude={"kept"})
    text = json.dumps(dumped, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def snapshot_to_label(snapshot: RawLabelData, *, source_app: str) -> LabelData:
    return LabelData(
        source_app=source_app,
        title=snapshot.title,
        primary_id=snapshot.primary_id,
        qr_payload=snapshot.qr_payload,
        secondary=snapshot.secondary,
        items=tuple(LabelDataItem(item=i.item, qr_payload=i.qr_payload) for i in snapshot.items),
        swatch=snapshot.swatch,
        kept=snapshot.kept,
    )


def snapshot_to_sheet_data(snapshot: RawLabelData) -> SheetRawLabelData:
    return SheetRawLabelData.model_validate(snapshot.model_dump())
