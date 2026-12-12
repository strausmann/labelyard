# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A short-lived cache of the integrations' probe results (one entry per integration)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any


class StatusCache:
    """``name -> value`` for ``ttl`` seconds; the clock is injected so tests need no sleep."""

    def __init__(self, ttl: float = 60.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = ttl
        self._clock = clock
        self._entries: dict[str, tuple[float, Any]] = {}

    def get(self, name: str) -> Any | None:
        entry = self._entries.get(name)
        if entry is None:
            return None
        stored_at, value = entry
        if self._clock() - stored_at >= self.ttl:
            del self._entries[name]
            return None
        return value

    def put(self, name: str, value: Any) -> None:
        self._entries[name] = (self._clock(), value)

    def invalidate(self, name: str) -> None:
        self._entries.pop(name, None)
