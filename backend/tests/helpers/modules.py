# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Rebinding a name in a module, for tests that replace a module global."""

from __future__ import annotations

from types import ModuleType
from typing import Any


def rebind(module: ModuleType, name: str, value: Any) -> None:
    """``module.name = value`` for a name the module only imports.

    mypy rejects the plain assignment (the name is not re-exported), and ``monkeypatch`` is not
    at hand in module-level fixtures and plain functions.
    """
    setattr(module, name, value)
