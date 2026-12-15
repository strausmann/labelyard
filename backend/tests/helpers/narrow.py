# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Narrowing helpers for tests."""

from __future__ import annotations


def present[T](value: T | None) -> T:
    """``value`` itself, failing the test if it is ``None``.

    For an expression that cannot be narrowed with ``assert x is not None`` because it is not a
    plain name, such as ``(await _row(db, key)).parsed["online"]``.
    """
    assert value is not None
    return value
