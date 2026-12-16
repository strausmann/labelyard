# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Shared builder for the fields of an item details answer.

Plugins describe what they read as ``RawField`` rows; ``build_fields`` drops empty values and
masks person rows (ADR 0080 will record the switch). The mask goes by the row's ``person`` flag,
never by its label or key, so a plugin cannot leak a person by naming a field differently.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.schemas.lookup import Fact, FactKind


@dataclass(frozen=True, slots=True)
class RawField:
    """One value as a plugin read it, before empty values and person rows are handled."""

    key: str
    label: str
    value: str | None
    kind: FactKind
    currency: str | None = None
    person: bool = False


def _is_empty(value: str | None) -> bool:
    return value is None or not value.strip()


def build_fields(rows: Sequence[RawField], *, show_person: bool) -> tuple[list[Fact], list[str]]:
    """Return the facts in input order and the keys of person facts that were masked.

    A row with an empty value is dropped, a person row included: with nothing to hide it is not
    listed in ``restricted``. A masked person row keeps its key and label but loses its value and
    its currency, so nothing about the person remains.
    """
    facts: list[Fact] = []
    restricted: list[str] = []
    for row in rows:
        if _is_empty(row.value):
            continue
        if row.person and not show_person:
            facts.append(
                Fact(
                    key=row.key,
                    label=row.label,
                    value=None,
                    kind=row.kind,
                    currency=None,
                    person=True,
                )
            )
            restricted.append(row.key)
            continue
        facts.append(
            Fact(
                key=row.key,
                label=row.label,
                value=row.value,
                kind=row.kind,
                currency=row.currency,
                person=row.person,
            )
        )
    return facts, restricted
