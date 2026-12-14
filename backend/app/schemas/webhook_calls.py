# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Response models of the webhook call log admin API (P3 Task 16b, spec 9.3).

Only what the recorder stored is returned: the projected and redacted payload, never a key
value (a key is named by id and name) and never a QR payload or any value re-derived from raw
data. ``produced`` is the live join of the lines and jobs the call made; ``settlements`` is the
final status noted when a line left the inbox (B47).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

LineStatus = Literal["parked", "claimed", "printed", "removed", "expired", "gone"]


class FinalStatus(BaseModel):
    """What became of a call, read live: the state of each produced line and of each produced job.

    The list carries this so a page needs no detail request per row. It uses the same merge as
    ``produced`` of the detail (the live line first, then the noted final status, else ``gone``).
    """

    items: list[LineStatus]
    jobs: list[str]


class WebhookCallSummary(BaseModel):
    """One row of the list (no payload)."""

    id: UUID
    received_at: datetime
    route: str
    integration: str | None
    authenticated: bool
    key_id: UUID | None
    key_name: str | None
    http_status: int
    outcome: str | None
    reason: str | None
    duration_ms: int
    inbox_item_count: int
    job_count: int
    replay_of: UUID | None
    final_status: FinalStatus


class ProducedItem(BaseModel):
    id: str
    state: LineStatus


class ProducedJob(BaseModel):
    id: str
    state: str
    # Only for a sheet job, read from the job's stored payload (the detail only).
    sheet_code: str | None = None
    cells: list[int] | None = None


class Produced(BaseModel):
    items: list[ProducedItem]
    jobs: list[ProducedJob]


class Settlement(BaseModel):
    item_id: str
    state: Literal["printed", "removed", "expired"]
    job_ids: list[str]
    at: datetime


class WebhookCallDetail(WebhookCallSummary):
    """One call with its stored payload and what it produced."""

    source_ip: str | None
    user_agent: str | None
    content_type: str | None
    body_bytes: int | None
    body_size_class: str | None
    query: str | None
    payload: Any
    payload_truncated: bool
    dropped_fields: int
    redacted_paths: list[str]
    response_body: str | None
    rule_id: UUID | None
    # The current name of the rule that decided; null when the rule was deleted or has no name.
    rule_name: str | None
    settlements: list[Settlement]
    produced: Produced
    # The newest replay of this call that went through (an answer below 400); null when none.
    replayed_by: UUID | None = None
