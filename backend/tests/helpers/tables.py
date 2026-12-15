# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The SQLAlchemy table behind a model class."""

from __future__ import annotations

from typing import cast

from sqlalchemy import Table
from sqlmodel import SQLModel


def table_of(model: type[SQLModel]) -> Table:
    """``model.__table__`` typed as the ``Table`` it is at runtime.

    SQLModel sets ``__table__`` when the class is created with ``table=True``; the type stubs
    do not declare it, so tests that read columns, indexes or constraints go through here.
    """
    return cast("Table", model.__table__)  # type: ignore[attr-defined]  # set by SQLModel, not in the stubs
