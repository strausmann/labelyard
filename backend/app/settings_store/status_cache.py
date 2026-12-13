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
        self._generations: dict[str, int] = {}

    def generation(self, name: str) -> int:
        """Read before a probe starts; ``put`` refuses the result if ``invalidate`` ran since."""
        return self._generations.get(name, 0)

    def get(self, name: str) -> Any | None:
        entry = self._entries.get(name)
        if entry is None:
            return None
        stored_at, value = entry
        if self._clock() - stored_at >= self.ttl:
            del self._entries[name]
            return None
        return value

    def put(self, name: str, value: Any, generation: int | None = None) -> bool:
        """Store ``value``; a stale ``generation`` (a save came in since) drops the write."""
        if generation is not None and generation != self.generation(name):
            return False
        self._entries[name] = (self._clock(), value)
        return True

    def invalidate(self, name: str) -> None:
        self._generations[name] = self.generation(name) + 1
        self._entries.pop(name, None)
