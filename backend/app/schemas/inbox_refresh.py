# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Request and answer models of refresh and accept (P3 Task 24, spec 8.5).

An answer carries display fields only: a changed link is the flag ``link_changed`` and never a
value (ADR 0033). An accept names lines by id and version token; it has no field for data.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from app.schemas._datetime import serialize_datetime_utc
from app.schemas.inbox import InboxItemRead

MAX_REFRESH_LINES = 500


class InboxRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_ids: list[UUID] | None = Field(
        default=None,
        max_length=MAX_REFRESH_LINES,
        description="The lines to look up again; omitted: every line of the inbox.",
    )


class RefreshChange(BaseModel):
    field: str = Field(description="The key of the changed field, e.g. `title` or `secondary[1]`.")
    label: str = Field(description="The display label of the field.")
    before: str | None
    after: str | None


class RefreshItemRead(BaseModel):
    item_id: UUID
    item_version: int = Field(description="The line's version at refresh time (the token).")
    status: Literal["changed", "unchanged", "unavailable", "deleted", "no_source"]
    reason: Literal["app-lookup-ambiguous", "app-lookup-too-broad"] | None = Field(
        default=None,
        description="Why a line is `unavailable` when the hub can name it: several items in "
        "the integration have the line's identifier.",
    )
    changes: list[RefreshChange]
    link_changed: bool = Field(
        description="The link (QR code) differs; the values are never shown (ADR 0033)."
    )


class RefreshSummaryRead(BaseModel):
    total: int
    changed: int
    unchanged: int
    unavailable: int
    deleted: int
    no_source: int
    refused: int = Field(
        description="Lines counted as `unavailable` whose reference is ambiguous or too broad "
        "(`reason`): the source answered, the code needs fixing there. Not an `errors` line."
    )
    errors: int = Field(
        description="Lines counted as `unavailable` because the hub itself failed to check them."
    )


class InboxRefreshRead(BaseModel):
    refresh_id: UUID
    expires_at: datetime
    summary: RefreshSummaryRead
    items: list[RefreshItemRead]

    @field_serializer("expires_at")
    def _serialise_time(self, dt: datetime, _info: object) -> str:
        return serialize_datetime_utc(dt, _info)


class AcceptRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: UUID
    item_version: int = Field(ge=1, description="The `item_version` the refresh answered.")


class InboxAcceptRequest(BaseModel):
    """Either named lines or ``all``; never both, never data."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    items: list[AcceptRef] | None = Field(default=None, min_length=1, max_length=MAX_REFRESH_LINES)
    accept_all: bool | None = Field(
        default=None, alias="all", description="Accept exactly the `changed` lines."
    )

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if (self.items is None) == (self.accept_all is not True):
            raise ValueError("send either `items` or `all: true`")
        return self


class InboxAcceptResponse(BaseModel):
    revision: int
    items: list[InboxItemRead]
