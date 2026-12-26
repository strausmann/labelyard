# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The statement caches of the mappers, which keep the dialect of every engine a test built.

The unit of work of SQLAlchemy's ORM compiles the INSERT, UPDATE and DELETE statements of a flush
once and keeps them in ``Mapper._compiled_cache``, an ``LRUCache`` of 100 entries (kept until 150)
per mapped class. The cache key starts with the **dialect**, and a dialect belongs to one engine:
every test that builds its own engine adds its own entries to every mapper it flushes through, and
the cache holds that dialect, its type compiler, its type memos and every compiled statement until
the entry is pushed out by the 100th later one. The mappers live as long as the process (module
level ``SQLModel`` classes), so a worker kept the dialects of the last few hundred engines, about
0.4 MB each (1.9.0 P4, #151). The hub has one engine and one dialect: nothing grows there.

``release_mapper_caches`` empties those caches. The autouse fixture in ``tests/conftest.py`` runs it
after every test; the next flush compiles its statements again, which a test does not notice.
Because every test starts with empty caches, a test does not see an app that made a new dialect
per request either; 100 entries per mapper would cap that at a plateau.

Both names used here are private to SQLAlchemy. A version that renames ``Mapper._compiled_cache``
leaves the helper with nothing to empty, and ``tests/unit/test_apps_are_released.py`` fails on
that. A version that renames ``_all_registries`` makes the import below fail while
``tests/conftest.py`` is loaded: no test runs, and the error names the symbol.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm.mapper import _all_registries


def mapper_caches() -> list[Any]:
    """The statement caches the mappers of every registry of the process hold right now."""
    caches: list[Any] = []
    for registry in _all_registries():
        for mapper in registry.mappers:
            cache = mapper.__dict__.get("_compiled_cache")
            if cache is not None:
                caches.append(cache)
    return caches


def release_mapper_caches() -> int:
    """Empty the mappers' statement caches; returns how many entries were dropped."""
    dropped = 0
    for cache in mapper_caches():
        dropped += len(cache)
        cache.clear()
    return dropped
