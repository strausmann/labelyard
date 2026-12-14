# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""SQLModel tables of the central print rule set (P3, spec 7.2, migration M-b).

``integration_print_defaults.decision`` is nullable: a row can exist only to carry the ``version``
(the optimistic-concurrency token of the integration's whole rule list) while the preset default
still applies (preflight F14). ``print_rules`` keeps a unique ``(integration, position)``; a
reorder writes the positions in two phases (``app.inbox.rules.reorder_rules``) so the constraint
never trips. Times are UTC.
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
    Integer,
    String,
    UniqueConstraint,
)
from sqlmodel import Column, Field, SQLModel

RULE_SOURCE_KINDS = ("user", "migration", "preset")


def _utcnow() -> datetime:
    return datetime.now(UTC)


class IntegrationPrintDefault(SQLModel, table=True):
    """The default decision of one integration and the version of its whole rule list."""

    __tablename__ = "integration_print_defaults"

    integration: str = Field(sa_column=Column(String(32), primary_key=True))
    decision: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    version: int = Field(default=1, sa_column=Column(Integer, nullable=False))
    updated_at: datetime = Field(
        default_factory=_utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )


class PrintRule(SQLModel, table=True):
    """One ordered rule of an integration: AND conditions and an outcome."""

    __tablename__ = "print_rules"
    __table_args__ = (
        UniqueConstraint("integration", "position", name="uq_print_rules_integration_position"),
        CheckConstraint("position >= 0", name="ck_print_rules_position"),
        CheckConstraint("source IN ('user','migration','preset')", name="ck_print_rules_source"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    integration: str = Field(sa_column=Column(String(32), nullable=False))
    position: int = Field(sa_column=Column(Integer, nullable=False))
    name: str | None = Field(default=None, sa_column=Column(String(80), nullable=True))
    enabled: bool = Field(
        default=True, sa_column=Column(Boolean, nullable=False, server_default="1")
    )
    conditions: list[dict[str, Any]] = Field(sa_column=Column(JSON, nullable=False))
    outcome: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    source: str = Field(default="user", sa_column=Column(String(16), nullable=False))
    version: int = Field(default=1, sa_column=Column(Integer, nullable=False))
    created_at: datetime = Field(
        default_factory=_utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    updated_at: datetime = Field(
        default_factory=_utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
