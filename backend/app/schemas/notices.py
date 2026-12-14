# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Schema of ``GET /api/v1/notices``: one-time notes the hub leaves for the notification centre."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.schemas._datetime import serialize_datetime_utc


class SheetTypeNotice(BaseModel):
    """A shipped sheet type was marked verified or got new dimensions (spec 10i, R-334-4).

    Information only: it carries no secret and no write path. ``code`` is the type's product
    code without its pack-size suffix, as it stood when the notice was written.

    ``catalog_migration_failed`` (#335, ADR 0060): the one-time step that links the installed
    sheet types to the catalog failed and runs again on the next start; ``key`` and ``code``
    are empty, the notice names no type.

    ``inbox_expired`` (P3, M14): the print inbox removed ``count`` labels (copies included) that
    stayed unprinted until their expiry; ``key`` and ``code`` are empty. An older image skips
    the kind (its ``_parse`` rejects the unknown literal), so the kind is additive.
    """

    model_config = ConfigDict(frozen=True)

    id: str = Field(description="Stable id of the notice; a browser keeps its read state under it.")
    kind: Literal[
        "sheet_type_verified", "sheet_type_updated", "catalog_migration_failed", "inbox_expired"
    ]
    key: str = Field(description="Key of the sheet type the notice is about.")
    code: str = Field(description="Product code of the type, or its key when it has none.")
    at: datetime
    count: int | None = Field(
        default=None,
        description=(
            "Labels the notice counts (``inbox_expired``: labels removed unprinted,"
            " copies included)."
        ),
    )

    @field_serializer("at")
    def _serialise_at(self, dt: datetime, _info: object) -> str:
        return serialize_datetime_utc(dt, _info)
