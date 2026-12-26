# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the process held before a test, and whether it still does (1.9.0 P4, #151).

An xdist worker is one process: a test that empties a registry, leaves a handler in one or
changes ``os.environ`` and does not put back what was there breaks a later, unrelated test, and
only when the two happen to share a worker.

The two discovery registries must be exactly as before, contents and "already discovered" flag:
a flag left ``True`` over an emptied list makes ``ensure_discovered`` a no-op for good. So must
the page job registries, with one exception: the renderers ``import app.main`` registers, which
may happen inside a test. The settings the print paths read (``links.bind_settings``) must be
the same object: a stopped app's settings left there give a later test a web address it did not
set. The environment must be the same too; the report names the variables
and never a value.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Generator
from dataclasses import dataclass, field
from typing import Any

import pytest
from app.integrations import links
from app.printer_backends import BackendRegistry
from app.printer_models.registry import ModelRegistry
from app.services import page_jobs

_PAGE_REGISTRIES = ("_RENDERERS", "_HANDLERS", "_RECOVERY_CHECKS", "_MEDIA_SOURCE_LISTENERS")
#: pytest writes these itself around every phase of a test.
_OWN_VARIABLES = frozenset({"PYTEST_CURRENT_TEST"})


@dataclass(frozen=True)
class Snapshot:
    models: tuple[Any, ...]
    models_discovered: bool
    backends: dict[str, type]
    backends_discovered: bool
    pages: dict[str, dict[str, Any]]
    # Never in a ``repr``: settings hold addresses and secrets.
    link_settings: object = field(repr=False)
    # Never in a ``repr``: a failure report must not show a value of the environment.
    environment: dict[str, str] = field(repr=False)


def _environment() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name not in _OWN_VARIABLES}


def snapshot_registries() -> Snapshot:
    return Snapshot(
        models=tuple(ModelRegistry._models),
        models_discovered=ModelRegistry._discovered,
        backends=dict(BackendRegistry._factories),
        backends_discovered=BackendRegistry._discovered,
        pages={name: dict(getattr(page_jobs, name)) for name in _PAGE_REGISTRIES},
        link_settings=links.bound_settings(),
        environment=_environment(),
    )


def _from_app_import(registry: str, kind: str, value: object) -> bool:
    """Whether the entry is one ``import app.main`` registers: its renderer of that kind."""
    main = sys.modules.get("app.main")
    return (
        registry == "_RENDERERS"
        and main is not None
        and value is getattr(main, f"render_{kind}", None)
    )


def _changed_pages(before: Snapshot) -> list[str]:
    changed: list[str] = []
    for name, held in before.pages.items():
        registry = getattr(page_jobs, name)
        added = [
            kind
            for kind, value in registry.items()
            if kind not in held and not _from_app_import(name, kind, value)
        ]
        if added or any(registry.get(kind) is not value for kind, value in held.items()):
            changed.append(f"page_jobs.{name}")
            for kind in added:
                del registry[kind]
            registry.update(held)
    return changed


def _changed_environment(before: Snapshot) -> list[str]:
    now = _environment()
    held = before.environment
    names = sorted(n for n in held.keys() | now.keys() if held.get(n) != now.get(n))
    for name in names:
        if name in held:
            os.environ[name] = held[name]
        else:
            del os.environ[name]
    return [f"os.environ ({', '.join(names)})"] if names else []


def changed_registries(before: Snapshot) -> list[str]:
    """What no longer is as *before* said; each of it is put back, so that only the test that
    changed it fails and not the ones after it."""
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
    if links.bound_settings() is not before.link_settings:
        changed.append("links.bind_settings")
        links.bind_settings(before.link_settings)  # type: ignore[arg-type]
    return [*changed, *_changed_pages(before), *_changed_environment(before)]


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
