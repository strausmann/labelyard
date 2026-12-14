# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The 1.8.x Grocy label settings expressed as a default plus rules (P3 spec 14.2, D1).

An upgraded installation must print exactly what it printed before. ``plan`` turns the stored
label settings into the integration default and one rule per label type that behaves differently;
it is pure on a plain reader (``read(key)`` returns the stored value or ``None``), so the
migration, the tests and ``seed_rules_from_legacy_settings`` share one decision.

The migration (``20261213i2``) carries its own frozen copy of this logic and imports nothing from
``app`` (a migration must keep working when the application moves on); a test pins the two to the
same rows. The 1.8.x resolver itself is the oracle of the golden test and lives in the tests.

The old keys stay stored and registered (deprecated, hidden from the settings API) so a downgrade
to 1.8.x keeps printing. The Grocy label route reads the rule set, not these keys.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.inbox.rules import Decision, PrintOutcome
from app.models.rules import IntegrationPrintDefault, PrintRule
from app.settings_store.registry import (
    GROCY_LABEL_CONTENT_TYPES,
    GROCY_LABEL_DEFAULT_PRINTER_KEY,
    GROCY_LABEL_DEFAULT_SHEET_TYPE_KEY,
    GROCY_LABEL_TYPES,
    grocy_label_content_type_key,
    grocy_label_printer_key,
    grocy_label_sheet_type_key,
)

INTEGRATION = "grocy"
ENABLED_KEY = "integrations.grocy.label.enabled"
_DEFAULT_CONTENT_TYPE = "qr_two_lines"


@dataclass(frozen=True)
class LegacyPlan:
    """The default decision and the rules, in label type order, as ``(label_type, decision)``."""

    default: Decision
    rules: list[tuple[str, Decision]]


def _slug(read: Callable[[str], Any], key: str) -> str | None:
    value = read(key)
    return value.strip() or None if isinstance(value, str) else None


def _content_type(read: Callable[[str], Any], label_type: str) -> str:
    value = read(grocy_label_content_type_key(label_type))
    if isinstance(value, str) and value.strip() in GROCY_LABEL_CONTENT_TYPES:
        return value.strip()
    return "qr_three_lines" if label_type == "stock_entry" else _DEFAULT_CONTENT_TYPE


def _layout(content_type: str) -> dict[str, Any]:
    return {"kind": "content_type", "content_type": content_type}


def _stored_any(read: Callable[[str], Any]) -> bool:
    keys = [GROCY_LABEL_DEFAULT_PRINTER_KEY, GROCY_LABEL_DEFAULT_SHEET_TYPE_KEY]
    for label_type in GROCY_LABEL_TYPES:
        keys += [
            grocy_label_content_type_key(label_type),
            grocy_label_printer_key(label_type),
            grocy_label_sheet_type_key(label_type),
        ]
    return any(read(key) is not None for key in keys)


def plan(read: Callable[[str], Any]) -> LegacyPlan | None:
    """The migrated default and rules, or ``None`` when the installation never set Grocy up.

    "Set up" means ``integrations.grocy.label.enabled`` is stored ``true`` or any other
    ``integrations.grocy.label.*`` key is stored (B32): a webhook that was switched off again
    still migrates its mapping. A type gets a rule when its effective target (its own printer
    with its own sheet type, else the default's printer and sheet type) or its content type
    differs from the default; the rule carries the type's own printer and sheet type (``None``
    when it inherits) and its content type.
    """
    if read(ENABLED_KEY) is not True and not _stored_any(read):
        return None
    printer = _slug(read, GROCY_LABEL_DEFAULT_PRINTER_KEY)
    sheet_type = _slug(read, GROCY_LABEL_DEFAULT_SHEET_TYPE_KEY)
    default = Decision(
        target="print_now",
        printer=printer,
        sheet_type=sheet_type,
        layout=_layout(_DEFAULT_CONTENT_TYPE),
        copies=1,
    )
    rules: list[tuple[str, Decision]] = []
    for label_type in GROCY_LABEL_TYPES:
        own = _slug(read, grocy_label_printer_key(label_type))
        own_sheet = _slug(read, grocy_label_sheet_type_key(label_type)) if own else None
        target = (own, own_sheet) if own else (printer, sheet_type)
        content_type = _content_type(read, label_type)
        if target == (printer, sheet_type) and content_type == _DEFAULT_CONTENT_TYPE:
            continue
        rules.append(
            (
                label_type,
                Decision(
                    target="print_now",
                    printer=own,
                    sheet_type=own_sheet,
                    layout=_layout(content_type),
                    copies=1,
                ),
            )
        )
    return LegacyPlan(default=default, rules=rules)


class StoredSettings(Protocol):
    """What the seeding reads of the settings store: the value stored for a key, or ``None``."""

    def stored(self, key: str) -> Any: ...


async def seed_rules_from_legacy_settings(session: AsyncSession, store: StoredSettings) -> bool:
    """Write ``plan(store's stored values)`` as rule rows; ``True`` when rows were written.

    Idempotent like the migration step: nothing is written once the integration has a default
    row or any rule. Commits. The upgrade itself is the migration; this is the same decision for
    a database that was created without it (the tests of the label route use it), and has no
    caller in the running application.
    """
    legacy = plan(store.stored)
    if legacy is None:
        return False
    rule_count = (
        await session.execute(
            select(func.count()).select_from(PrintRule).where(PrintRule.integration == INTEGRATION)  # type: ignore[arg-type]
        )
    ).scalar_one()
    if rule_count or await session.get(IntegrationPrintDefault, INTEGRATION) is not None:
        return False
    now = datetime.now(UTC)
    session.add(
        IntegrationPrintDefault(
            integration=INTEGRATION,
            decision=legacy.default.model_dump(mode="json"),
            version=1,
            updated_at=now,
        )
    )
    for position, (label_type, decision) in enumerate(legacy.rules):
        session.add(
            PrintRule(
                integration=INTEGRATION,
                position=position,
                name=None,
                enabled=True,
                conditions=[{"property": "label_type", "op": "is", "value": label_type}],
                outcome=PrintOutcome(decisions=[decision]).model_dump(mode="json"),
                source="migration",
                version=1,
                created_at=now,
                updated_at=now,
            )
        )
    await session.commit()
    return True
