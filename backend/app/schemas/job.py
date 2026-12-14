# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""API read schema for Job entities (Phase 6a).

``JobRead`` maps the ``jobs`` DB table to a JSON-serialisable Pydantic model
for the REST API.  It intentionally exposes all fields — consumers (Phase 7 UI,
webhooks) need the full state history to render job timelines.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, computed_field, field_serializer

from app.schemas._datetime import serialize_datetime_utc


class JobRead(BaseModel):
    """Serialised view of a Job DB row."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    printer_id: UUID
    template_key: str | None
    state: str  # 'queued' | 'printing' | 'done' | 'failed' | 'cancelled' | 'failed_restart'
    payload: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    data_source: str | None = None
    """Where the label data came from: `fresh`, `stored`, `snapshot` or `snapshot_fallback`
    (a job printed from the print inbox); `null` for any other job."""

    @field_serializer("created_at", "updated_at")
    def _serialise_datetimes(self, dt: datetime, _info: object) -> str:
        return serialize_datetime_utc(dt, _info)

    @field_serializer("started_at")
    def _serialise_started_at(self, dt: datetime | None, _info: object) -> str | None:
        return serialize_datetime_utc(dt, _info) if dt is not None else None

    @field_serializer("finished_at")
    def _serialise_finished_at(self, dt: datetime | None, _info: object) -> str | None:
        return serialize_datetime_utc(dt, _info) if dt is not None else None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def printed_from_snapshot(self) -> bool:
        """True when the label was printed from the stored snapshot, also after a failed lookup."""
        return self.data_source in {"snapshot", "snapshot_fallback"}


class CellsReleased(BaseModel):
    """What ``POST /api/v1/jobs/{id}/release-cells`` changed, in cell numbers (#298)."""

    job_id: UUID
    freed: list[int]
    """Cells that certainly did not print: free again."""
    unconfirmed: list[int]
    """Cells that may have printed: to be settled on the sheet."""
    used: list[int]
    """Cells of a job that completed: used."""
