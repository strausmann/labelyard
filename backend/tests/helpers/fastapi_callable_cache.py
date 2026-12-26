# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The FastAPI caches that keep every app a test built alive until the process ends.

FastAPI (0.168) classifies each dependency and endpoint callable as generator, async generator or
coroutine function, and caches the answer in three module-level ``functools.lru_cache`` functions
of ``fastapi.dependencies.models`` (4096 entries each, keyed by a ``_CallIdentity`` that holds the
callable itself). ``create_app`` defines callables of its own for every app (``healthz``,
``readiness``, and the ``openapi`` route FastAPI builds inside ``FastAPI.setup``); their closures
hold the app, the app holds its state (the printer runtime, the shutdown watch, the Paperless
connections, the engine, the event loop). The cache therefore keeps the last few hundred apps of
a test process alive, about 8 MB each, and a worker of the suite grew to 4.5 GB before the runner
was lost (1.9.0 P4, #151). One app per process (the hub) is not affected: the cache holds the
callables of that one app, and nothing is built per request.

``release_callable_caches`` empties those caches. The autouse fixture in ``tests/conftest.py`` runs
it after every test; a later app classifies its callables again, which costs microseconds.
``tests/unit/test_apps_are_released.py`` pins the mechanism (an app is kept without the release),
``tests/unit/test_release_is_wired.py`` that the fixture calls it. Because every test starts with
empty caches, neither would notice an app that defined a new callable per request; the library's
limit of 4096 entries would cap that at a plateau, not let it grow for ever.

Remove this module, the call in the fixture and the FastAPI tests of those two files when the
installed FastAPI no longer holds the callables strongly: the first test of
``test_apps_are_released.py`` fails on the first version that does not need it. The fixture itself
stays for the mappers' caches.
"""

from __future__ import annotations

import functools
from typing import Any

from fastapi.dependencies import models as dependency_models


def callable_caches() -> list[Any]:
    """The ``lru_cache`` functions of ``fastapi.dependencies.models`` (none in older FastAPIs)."""
    return [
        value
        for value in vars(dependency_models).values()
        if isinstance(value, functools._lru_cache_wrapper)
    ]


def release_callable_caches() -> int:
    """Empty the callable classification caches; returns how many entries were dropped."""
    dropped = 0
    for cache in callable_caches():
        dropped += int(cache.cache_info().currsize)
        cache.cache_clear()
    return dropped
