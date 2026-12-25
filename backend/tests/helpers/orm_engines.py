# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Engines that live for one ORM flush, to see what outlives them (1.9.0 P4, #151)."""

from __future__ import annotations

import weakref
from typing import Any

from app.models.app_setting import AppSetting
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel


def flush_through_new_engines(rounds: int) -> list[weakref.ReferenceType[Any]]:
    """Flush one row through the ORM of ``rounds`` engines of their own; keep only the dialects."""
    refs: list[weakref.ReferenceType[Any]] = []
    for n in range(rounds):
        engine = create_engine("sqlite://")
        SQLModel.metadata.create_all(engine, tables=[AppSetting.__table__])  # type: ignore[attr-defined]
        with Session(engine) as session:
            session.add(AppSetting(key=f"k{n}", value_json="1"))
            session.commit()
        refs.append(weakref.ref(engine.dialect))
        engine.dispose()
    return refs
