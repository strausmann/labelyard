# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""An app a test built is gone when the test is over (1.9.0 P4, #151).

The CI runner was lost three times in the middle of the Python test step: each of the four xdist
workers grew from 190 MB to 4.5 GB, because FastAPI keeps the callables of every app it ever built
in three process-wide ``lru_cache`` functions, and the callables of ``create_app`` hold their app
(``tests/helpers/fastapi_callable_cache.py`` has the whole chain). These tests count live objects
with weak references, never megabytes: an app of an ended round must not be alive, however big the
process is. ``tests/integration/test_rounds_leave_nothing_alive.py`` does the same for a real
lifespan with everything it starts.
"""

from __future__ import annotations

import gc
import weakref
from typing import Any

import pytest
from app.main import create_app
from fastapi import FastAPI

from tests.helpers import fastapi_callable_cache as caches

ROUNDS = 6


def _build_apps(rounds: int) -> list[weakref.ReferenceType[FastAPI]]:
    """Build ``rounds`` apps and keep nothing but a weak reference to each."""
    return [weakref.ref(create_app()._app) for _ in range(rounds)]


def _alive(refs: list[weakref.ReferenceType[Any]]) -> int:
    gc.collect()
    return sum(1 for ref in refs if ref() is not None)


@pytest.fixture(autouse=True)
def _start_empty() -> None:
    """Whatever the tests before left in the caches is not this test's subject."""
    caches.release_callable_caches()


def test_the_library_still_holds_every_app_without_the_release() -> None:
    """The mechanism, pinned: with no release, FastAPI keeps each app a test built.

    Fails on the first FastAPI that does not hold the callables of an app strongly any more. Then
    remove ``tests/helpers/fastapi_callable_cache.py``, the autouse fixture in ``tests/conftest.py``
    and this file: the workaround has done its job.
    """
    refs = _build_apps(ROUNDS)

    assert _alive(refs) == ROUNDS, (
        "FastAPI no longer keeps the apps alive; remove the release in tests/conftest.py"
    )
    caches.release_callable_caches()  # leave nothing behind for the next test


def test_the_release_frees_every_app_of_ended_rounds() -> None:
    refs = _build_apps(ROUNDS)

    dropped = caches.release_callable_caches()

    assert dropped > 0, "the caches held nothing: the helper no longer finds FastAPI's caches"
    assert _alive(refs) == 0, f"{_alive(refs)} of {ROUNDS} apps are alive after the release"


def test_the_release_is_repeatable_round_after_round() -> None:
    """Many rounds, one release each: the number of live apps stays at zero, not at a plateau."""
    for _ in range(ROUNDS):
        refs = _build_apps(3)
        caches.release_callable_caches()
        assert _alive(refs) == 0


def test_the_release_runs_after_every_test(request: pytest.FixtureRequest) -> None:
    """The wiring: the autouse fixture of ``tests/conftest.py`` is part of every test."""
    assert "_release_fastapi_callable_caches" in request.fixturenames
