# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Shared helpers of the rules API tests (P3 Task 13): printers, sheet types, direct rule rows.

All names and slugs are invented.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import app.models  # noqa: F401
from app.models.printer import Printer
from app.models.rules import IntegrationPrintDefault, PrintRule
from app.models.sheet import SheetType
from sqlalchemy import func, select

LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}
TAPE = "tape-a"
PAGE = "page-a"
BASE = "/api/v1/print-rules"


def decision(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"target": "inbox", "layout": LAYOUT}
    body.update(over)
    return body


def rule_body(**over: Any) -> dict[str, Any]:
    """A valid rule: one condition, one inbox decision."""
    body: dict[str, Any] = {
        "name": "Chores",
        "conditions": [{"property": "label_type", "op": "is", "value": "chore"}],
        "outcome": {"kind": "print", "decisions": [{"target": "inbox"}]},
    }
    body.update(over)
    return body


async def add_printer(slug: str, *, backend: str = "ptouch", enabled: bool = True) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        s.add(
            Printer(
                name=f"Printer {slug}",
                slug=slug,
                model="m",
                backend=backend,
                connection={},
                enabled=enabled,
            )
        )
        await s.commit()


async def add_sheet_type(key: str, *, archived: bool = False) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        s.add(
            SheetType(
                key=key,
                prefix=key.upper()[:6],
                origin="custom",
                archived_at=datetime.now(UTC) if archived else None,
            )
        )
        await s.commit()


async def seed_rules(integration: str, count: int, *, version: int | None = None) -> list[UUID]:
    """Rule rows written straight to the table, positions 0..count-1."""
    import app.db.engine as engine_module

    ids: list[UUID] = []
    async with engine_module.async_session() as s:
        if version is not None:
            s.add(IntegrationPrintDefault(integration=integration, decision=None, version=version))
        for position in range(count):
            rule_id = uuid4()
            ids.append(rule_id)
            s.add(
                PrintRule(
                    id=rule_id,
                    integration=integration,
                    position=position,
                    name=f"rule {position}",
                    conditions=[{"property": "label_type", "op": "is", "value": "chore"}],
                    outcome={"kind": "print", "decisions": [{"target": "inbox"}]},
                )
            )
        await s.commit()
    return ids


async def table_counts() -> tuple[int, int]:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        rules = (await s.execute(select(func.count()).select_from(PrintRule))).scalar_one()
        defaults = (
            await s.execute(select(func.count()).select_from(IntegrationPrintDefault))
        ).scalar_one()
    return int(rules), int(defaults)


async def stored_default_version(integration: str) -> int | None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        row = await s.get(IntegrationPrintDefault, integration)
        return None if row is None else row.version


async def stored_positions(integration: str) -> list[tuple[str, int]]:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        rows = (
            await s.execute(
                select(PrintRule.id, PrintRule.position)
                .where(PrintRule.integration == integration)  # type: ignore[arg-type]
                .order_by(PrintRule.position)  # type: ignore[arg-type]
            )
        ).all()
    return [(str(r[0]), r[1]) for r in rows]
