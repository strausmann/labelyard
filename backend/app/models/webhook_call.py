# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""SQLModel table of the webhook call log (P3, spec 9.3, migration M-c).

One row per call to a hub webhook, rejected calls included. ``payload`` is the *redacted* parsed
JSON body (or, when it was cut, the redacted text cut at the cap); a body that is not JSON, and
any body of a call refused before it was read, is not stored, only ``body_size_class``. Nothing
here ever holds a key, a token or an ``Authorization``/``Cookie`` header. ``inbox_item_ids`` and
``job_ids`` are plain id lists with no foreign key: a line or job may be gone by the time the
row is read, which is what ``settlements`` (B47) is for. ``replay_of`` names the record a replay
re-ran (Task 28); it has no foreign key either, so retention can drop the original.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, Index, Integer, String, Text, Uuid
from sqlmodel import Column, Field, SQLModel


def _utcnow() -> datetime:
    return datetime.now(UTC)


class WebhookCall(SQLModel, table=True):
    """One recorded webhook call."""

    __tablename__ = "webhook_calls"
    __table_args__ = (
        Index("ix_webhook_calls_received_at", "received_at"),
        Index("ix_webhook_calls_authenticated_received_at", "authenticated", "received_at"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    received_at: datetime = Field(
        default_factory=_utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    route: str = Field(sa_column=Column(String(32), nullable=False))
    integration: str | None = Field(default=None, sa_column=Column(String(32), nullable=True))
    rule_id: UUID | None = Field(default=None, sa_column=Column(Uuid(), nullable=True))
    source_ip: str | None = Field(default=None, sa_column=Column(String(64), nullable=True))
    user_agent: str | None = Field(default=None, sa_column=Column(String(200), nullable=True))
    authenticated: bool = Field(
        default=False, sa_column=Column(Boolean, nullable=False, server_default="0")
    )
    key_id: UUID | None = Field(default=None, sa_column=Column(Uuid(), nullable=True))
    key_name: str | None = Field(default=None, sa_column=Column(String(200), nullable=True))
    content_type: str | None = Field(default=None, sa_column=Column(String(128), nullable=True))
    body_bytes: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    body_size_class: str | None = Field(default=None, sa_column=Column(String(16), nullable=True))
    query: str | None = Field(default=None, sa_column=Column(String(512), nullable=True))
    payload: Any = Field(default=None, sa_column=Column(JSON, nullable=True))
    payload_truncated: bool = Field(
        default=False, sa_column=Column(Boolean, nullable=False, server_default="0")
    )
    dropped_fields: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    redacted_paths: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    http_status: int = Field(sa_column=Column(Integer, nullable=False))
    outcome: str | None = Field(default=None, sa_column=Column(String(32), nullable=True))
    reason: str | None = Field(default=None, sa_column=Column(String(200), nullable=True))
    duration_ms: int = Field(default=0, sa_column=Column(Integer, nullable=False))
    inbox_item_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    job_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    response_body: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    settlements: list[dict[str, Any]] | None = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    replay_of: UUID | None = Field(default=None, sa_column=Column(Uuid(), nullable=True))
