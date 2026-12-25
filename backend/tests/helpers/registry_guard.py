# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the process-wide registries held before a test, and whether they still do (1.9.0 P4, #151).

An xdist worker is one process: a test that empties a registry and does not put back what was
there breaks a later, unrelated test, and only when the two happen to share a worker.

The two discovery registries must be exactly as before, contents and "already discovered" flag:
a flag left ``True`` over an emptied list makes ``ensure_discovered`` a no-op for good. The page
job registries are filled by ``import app.main``, which may happen inside a test, so only an
entry that was removed or replaced counts there.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass
from typing import Any

import pytest
from app.printer_backends import BackendRegistry
from app.printer_models.registry import ModelRegistry
from app.services import page_jobs

_PAGE_REGISTRIES = ("_RENDERERS", "_HANDLERS", "_RECOVERY_CHECKS", "_MEDIA_SOURCE_LISTENERS")


@dataclass(frozen=True)
class Snapshot:
    models: tuple[Any, ...]
    models_discovered: bool
    backends: dict[str, type]
    backends_discovered: bool
    pages: dict[str, dict[str, Any]]


def snapshot_registries() -> Snapshot:
    return Snapshot(
        models=tuple(ModelRegistry._models),
        models_discovered=ModelRegistry._discovered,
        backends=dict(BackendRegistry._factories),
        backends_discovered=BackendRegistry._discovered,
        pages={name: dict(getattr(page_jobs, name)) for name in _PAGE_REGISTRIES},
    )


def changed_registries(before: Snapshot) -> list[str]:
    """The registries that no longer hold what *before* did; each of them is put back, so that
    only the test that changed it fails and not the ones after it."""
    changed: list[str] = []
    models = tuple(ModelRegistry._models)
    if (models, ModelRegistry._discovered) != (before.models, before.models_discovered):
        changed.append("ModelRegistry")
        ModelRegistry._models[:] = before.models
        ModelRegistry._discovered = before.models_discovered
    backends = (dict(BackendRegistry._factories), BackendRegistry._discovered)
    if backends != (before.backends, before.backends_discovered):
        changed.append("BackendRegistry")
        BackendRegistry._factories.clear()
        BackendRegistry._factories.update(before.backends)
        BackendRegistry._discovered = before.backends_discovered
    for name, held in before.pages.items():
        registry = getattr(page_jobs, name)
        if any(registry.get(kind) is not value for kind, value in held.items()):
            changed.append(f"page_jobs.{name}")
            registry.update(held)
    return changed


# The check runs as hooks around setup and teardown, not as a fixture: it has to see the state
# after every fixture of the test, ``monkeypatch`` included, has been torn down, and pytest
# orders autouse fixtures by name.

_BEFORE = pytest.StashKey[Snapshot]()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, object, object]:
    item.stash[_BEFORE] = snapshot_registries()
    return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item) -> Generator[None, object, object]:
    result = yield
    changed = changed_registries(item.stash[_BEFORE])
    if changed:
        pytest.fail(
            f"{item.nodeid} left process-wide registries changed: {', '.join(changed)}; put back"
            " exactly what was there (tests/helpers/registry_guard.py)",
            pytrace=False,
        )
    return result
