# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The autouse release of ``tests/conftest.py`` really frees what a test leaves (1.9.0 P4, #151).

These tests release nothing themselves, and this module has no fixture that does: what they build
is left to ``_release_process_caches``. The module scoped fixtures are torn down after the function
scoped teardown of their tests and check there that the objects are gone, so dropping one of the
two release calls turns the matching teardown red. ``test_apps_are_released.py`` pins the
mechanisms themselves.
"""

from __future__ import annotations

import gc
import weakref
from collections.abc import Iterator
from typing import Any

import pytest
from app.main import create_app

from tests.helpers.orm_engines import flush_through_new_engines


def _check_all_freed(refs: list[weakref.ReferenceType[Any]], release: str) -> None:
    gc.collect()
    alive = [type(ref()).__name__ for ref in refs if ref() is not None]
    assert refs and not alive, f"the autouse fixture did not call {release}: {alive} alive"


@pytest.fixture(scope="module")
def apps_left_to_the_fixture() -> Iterator[list[weakref.ReferenceType[Any]]]:
    refs: list[weakref.ReferenceType[Any]] = []
    yield refs
    _check_all_freed(refs, "release_callable_caches()")


@pytest.fixture(scope="module")
def dialects_left_to_the_fixture() -> Iterator[list[weakref.ReferenceType[Any]]]:
    refs: list[weakref.ReferenceType[Any]] = []
    yield refs
    _check_all_freed(refs, "release_mapper_caches()")


def test_leave_an_app_to_the_fixture(
    apps_left_to_the_fixture: list[weakref.ReferenceType[Any]],
) -> None:
    apps_left_to_the_fixture.append(weakref.ref(create_app()._app))


def test_leave_a_dialect_to_the_fixture(
    dialects_left_to_the_fixture: list[weakref.ReferenceType[Any]],
) -> None:
    dialects_left_to_the_fixture.extend(flush_through_new_engines(1))
