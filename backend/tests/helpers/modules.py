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

    Unlike ``monkeypatch.setattr`` this does NOT restore the previous value; the rebinding lasts
    for the rest of the process. Prefer ``monkeypatch`` (a string target such as
    ``"pkg.mod.name"``) whenever the test has it, and use ``rebind`` only where the rebinding is
    meant to stay or where there is no ``monkeypatch`` fixture.
    """
    setattr(module, name, value)
