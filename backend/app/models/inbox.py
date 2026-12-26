# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""SQLModel tables of the server-side print inbox (P3, spec 6.1, 6.3, 6.5, 6.6).

``source_app`` is validated in code, not a DB enum, so later phases add sources without a
migration. ``InboxItem.image_id`` has no foreign key: the foreign key runs the other way
(``InboxImage.item_id`` -> ``inbox_items.id`` ``ON DELETE CASCADE``), so deleting a line deletes
its image without a circular reference between the two tables. Times are UTC.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Uuid,
    text,
)
from sqlmodel import Column, Field, SQLModel

INBOX_KINDS = ("label", "image")
INBOX_ORIGINS = ("ui", "webhook", "api")
INBOX_OUTCOMES = ("parked", "merged", "printed")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _tz_column(*, nullable: bool = False) -> Any:
    return Column(DateTime(timezone=True), nullable=nullable)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


class InboxItem(SQLModel, table=True):
    """One line of the print inbox (a label with a snapshot, or a finished image)."""

    __tablename__ = "inbox_items"
    __table_args__ = (
        Index("ix_inbox_items_created_at", "created_at"),
        Index("ix_inbox_items_expires_at", "expires_at"),
        Index("ix_inbox_items_source_ref", "source_app", "item_ref"),
        CheckConstraint(_in("kind", INBOX_KINDS), name="ck_inbox_items_kind"),
        CheckConstraint(_in("origin", INBOX_ORIGINS), name="ck_inbox_items_origin"),
        CheckConstraint("copies BETWEEN 1 AND 10", name="ck_inbox_items_copies"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    kind: str = Field(sa_column=Column(String(8), nullable=False))
    source_app: str = Field(sa_column=Column(String(32), nullable=False))
    item_ref: str | None = Field(default=None, sa_column=Column(String(120), nullable=True))
    refreshable: bool = Field(
        default=False, sa_column=Column(Boolean, nullable=False, server_default=text("0"))
    )
    layout: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    snapshot: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    snapshot_at: datetime = Field(default_factory=_utcnow, sa_column=_tz_column())
    snapshot_complete: bool = Field(
        default=True, sa_column=Column(Boolean, nullable=False, server_default=text("1"))
    )
    snapshot_hash: str = Field(sa_column=Column(String, nullable=False))
    image_id: UUID | None = Field(default=None)
    medium_key: str | None = Field(default=None, sa_column=Column(String(64), nullable=True))
    copies: int = Field(default=1)
    cut: str = Field(
        default="printer_default",
        sa_column=Column(String, nullable=False, server_default="printer_default"),
    )
    version: int = Field(default=1)
    origin: str = Field(sa_column=Column(String(8), nullable=False))
    origin_detail: str | None = Field(default=None, sa_column=Column(String(64), nullable=True))
    origin_rule_id: UUID | None = Field(default=None)
    intended_printer_id: UUID | None = Field(default=None)
    claim_id: UUID | None = Field(default=None)
    claimed_until: datetime | None = Field(default=None, sa_column=_tz_column(nullable=True))
    created_at: datetime = Field(default_factory=_utcnow, sa_column=_tz_column())
    updated_at: datetime = Field(default_factory=_utcnow, sa_column=_tz_column())
    expires_at: datetime = Field(sa_column=_tz_column())
    expiry_warned_at: datetime | None = Field(default=None, sa_column=_tz_column(nullable=True))
    created_by_key_id: UUID | None = Field(default=None, sa_column=Column(Uuid, nullable=True))
    """The API key that parked the line, for its share of the inbox; ``None``: no key (a person,
    a signed webhook, a line from before 1.9.0). No foreign key: a deleted key's lines stay."""


class InboxImage(SQLModel, table=True):
    """The finished image of an image line; deleted with its line (``ON DELETE CASCADE``).

    ``item_id`` is unique: a line owns at most one image, enforced by the database and not only
    by the writer in ``app.inbox.service``.
    """

    __tablename__ = "inbox_images"
    __table_args__ = (
        CheckConstraint(_in("mime", ("image/png", "image/jpeg")), name="ck_inbox_images_mime"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    item_id: UUID = Field(
        sa_column=Column(
            ForeignKey("inbox_items.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
            index=True,
        )
    )
    data: bytes = Field(sa_column=Column(LargeBinary, nullable=False))
    mime: str = Field(sa_column=Column(String(16), nullable=False))
    width_px: int
    height_px: int
    sha256: str = Field(sa_column=Column(String(64), nullable=False))
    size_bytes: int


class InboxIdempotency(SQLModel, table=True):
    """One record per idempotency key; ``settled_at``/``final_state`` are set on settlement."""

    __tablename__ = "inbox_idempotency"
    __table_args__ = (
        CheckConstraint(_in("outcome", INBOX_OUTCOMES), name="ck_inbox_idempotency_outcome"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    scope_key: str = Field(sa_column=Column(String, nullable=False, unique=True))
    request_hash: str = Field(sa_column=Column(String, nullable=False))
    item_id: UUID | None = Field(default=None)
    outcome: str = Field(sa_column=Column(String(8), nullable=False))
    job_ids: list[str] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    created_at: datetime = Field(default_factory=_utcnow, sa_column=_tz_column())
    settled_at: datetime | None = Field(default=None, sa_column=_tz_column(nullable=True))
    final_state: str | None = Field(default=None, sa_column=Column(String, nullable=True))


class InboxState(SQLModel, table=True):
    """The one-row revision counter clients compare; seeded with ``revision = 0``."""

    __tablename__ = "inbox_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_inbox_state_single_row"),)

    id: int = Field(default=1, primary_key=True)
    revision: int = Field(default=0)


REFRESH_STATUSES = ("changed", "unchanged", "unavailable", "deleted", "no_source")


class InboxRefresh(SQLModel, table=True):
    """One "Refresh data" run (spec 6.6): short-lived, deleted at ``expires_at`` (15 minutes)."""

    __tablename__ = "inbox_refreshes"
    __table_args__ = (Index("ix_inbox_refreshes_expires_at", "expires_at"),)

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    created_at: datetime = Field(default_factory=_utcnow, sa_column=_tz_column())
    expires_at: datetime = Field(sa_column=_tz_column())


class InboxRefreshItem(SQLModel, table=True):
    """One line of a refresh: the version it had, its status and, if changed, the candidate.

    ``item_id`` has no foreign key: a line may be printed or removed while the refresh lives, and
    an accept then answers from the missing line instead of failing on a constraint. ``candidate``
    is a ``RawLabelData`` dump the server built from its own lookup; an accept writes this and
    never data from the client.
    """

    __tablename__ = "inbox_refresh_items"
    __table_args__ = (
        CheckConstraint(_in("status", REFRESH_STATUSES), name="ck_inbox_refresh_items_status"),
    )

    refresh_id: UUID = Field(
        sa_column=Column(
            ForeignKey("inbox_refreshes.id", ondelete="CASCADE"), primary_key=True, nullable=False
        )
    )
    item_id: UUID = Field(sa_column=Column(Uuid, primary_key=True, nullable=False))
    item_version: int
    status: str = Field(sa_column=Column(String(16), nullable=False))
    candidate: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
