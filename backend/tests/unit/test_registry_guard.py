# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The guard of the process-wide registries names what a test left changed, and puts it back."""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys
from collections.abc import Iterator

import pytest
from app.integrations import links
from app.printer_backends import BackendRegistry
from app.printer_models.registry import ModelRegistry
from app.services import page_jobs

from tests.helpers import registry_guard
from tests.helpers.registry_guard import changed_registries, snapshot_registries


@pytest.fixture
def put_back() -> Iterator[None]:
    """This module changes the real registries on purpose; the guard under test repairs them."""
    before = snapshot_registries()
    yield
    changed_registries(before)


def test_an_untouched_process_reports_nothing(put_back: None) -> None:
    assert changed_registries(snapshot_registries()) == []


def test_an_emptied_model_registry_is_named_and_put_back(put_back: None) -> None:
    held = ModelRegistry.all()
    before = snapshot_registries()
    ModelRegistry._models.clear()

    assert changed_registries(before) == ["ModelRegistry"]

    assert ModelRegistry.all() == held != []


@pytest.mark.parametrize(
    ("name", "registry"),
    [("ModelRegistry", ModelRegistry), ("BackendRegistry", BackendRegistry)],
)
def test_a_discovery_flag_left_behind_is_named_and_put_back(
    put_back: None, name: str, registry: type[ModelRegistry] | type[BackendRegistry]
) -> None:
    before = snapshot_registries()
    was = registry._discovered
    registry._discovered = not was

    assert changed_registries(before) == [name]

    assert registry._discovered is was


def test_a_removed_page_renderer_is_named_and_put_back(put_back: None) -> None:
    page_jobs.register_page_renderer("test_page", lambda _p: b"")
    before = snapshot_registries()
    held = page_jobs._RENDERERS.pop("test_page")

    assert changed_registries(before) == ["page_jobs._RENDERERS"]

    assert page_jobs._RENDERERS["test_page"] is held


def test_what_the_import_of_app_main_registers_is_not_a_change(put_back: None) -> None:
    import app.main  # noqa: F401 - the import that registers the renderers
    from app.page_render.test_page import render_test_page

    page_jobs._RENDERERS.pop("test_page", None)
    before = snapshot_registries()
    page_jobs.register_page_renderer("test_page", render_test_page)

    assert changed_registries(before) == []


@pytest.mark.parametrize(
    "name", ["_RENDERERS", "_HANDLERS", "_RECOVERY_CHECKS", "_MEDIA_SOURCE_LISTENERS"]
)
def test_an_added_page_entry_is_named_and_removed(put_back: None, name: str) -> None:
    registry = getattr(page_jobs, name)
    registry.pop("probe_page", None)
    before = snapshot_registries()
    registry["probe_page"] = object()

    assert changed_registries(before) == [f"page_jobs.{name}"]

    assert "probe_page" not in registry


#: Invented names and values: nothing here reads or prints a variable of the real environment.
_ADDED, _CHANGED, _REMOVED = ("GUARD_PROBE_ADDED", "GUARD_PROBE_CHANGED", "GUARD_PROBE_REMOVED")


def test_a_changed_environment_is_named_without_values_and_put_back(
    put_back: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_CHANGED, "old-value")
    monkeypatch.setenv(_REMOVED, "kept-value")
    monkeypatch.delenv(_ADDED, raising=False)
    before = snapshot_registries()
    os.environ[_ADDED] = "added-value"
    os.environ[_CHANGED] = "new-value"
    del os.environ[_REMOVED]

    assert changed_registries(before) == [f"os.environ ({_ADDED}, {_CHANGED}, {_REMOVED})"]

    added = _ADDED in os.environ
    assert added is False
    assert (os.environ[_CHANGED], os.environ[_REMOVED]) == ("old-value", "kept-value")


def test_link_settings_left_behind_are_named_and_put_back() -> None:
    before = snapshot_registries()
    links.bind_settings(object())  # type: ignore[arg-type]  # a stopped app's settings

    assert changed_registries(before) == ["links.bind_settings"]
    assert links.bound_settings() is before.link_settings
    assert changed_registries(before) == []


def test_a_snapshot_never_shows_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_ADDED, "value-that-must-not-be-shown")
    shown = "value-that-must-not-be-shown" in repr(snapshot_registries())
    assert shown is False


def test_every_test_runs_under_the_guard(request: pytest.FixtureRequest) -> None:
    """The check above guards nothing unless the root conftest registers its hooks."""
    root = request.config.rootpath / "tests" / "conftest.py"
    conftest = request.config.pluginmanager.get_plugin(str(root))

    assert conftest is not None, f"{root} is not loaded"
    assert conftest.pytest_runtest_setup is registry_guard.pytest_runtest_setup
    assert conftest.pytest_runtest_teardown is registry_guard.pytest_runtest_teardown


def test_the_guard_fails_the_test_that_emptied_the_registry(tmp_path: pathlib.Path) -> None:
    """End to end, in a process of its own: the culprit is named and the next test is unharmed."""
    (tmp_path / "test_culprit.py").write_text(
        "from app.printer_models.registry import ModelRegistry\n"
        "ModelRegistry.ensure_discovered()\n"
        "def test_culprit():\n"
        "    ModelRegistry._models.clear()\n"
        "def test_neighbour():\n"
        "    ModelRegistry.find_by_model_id('PT-P750W')\n"
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "tests.helpers.registry_guard",
            "-p",
            "no:cacheprovider",
            "-c",
            "/dev/null",
            "--rootdir",
            str(tmp_path),
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**os.environ, "PYTHONPATH": str(pathlib.Path(__file__).parents[2])},
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "test_culprit.py::test_culprit left process-wide registries changed" in result.stdout
    assert "2 passed, 1 error" in result.stdout


def test_the_guard_names_the_variable_a_test_left_behind(tmp_path: pathlib.Path) -> None:
    """End to end: the culprit is named, the value is not, and the next test does not see it."""
    (tmp_path / "test_culprit.py").write_text(
        "import os\n"
        "def test_culprit():\n"
        "    os.environ['GUARD_PROBE_LEAK'] = 'value-' + 'not-to-be-shown'\n"
        "def test_neighbour():\n"
        "    present = 'GUARD_PROBE_LEAK' in os.environ\n"
        "    assert present is False\n"
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "tests.helpers.registry_guard",
            "-p",
            "no:cacheprovider",
            "-c",
            "/dev/null",
            "--rootdir",
            str(tmp_path),
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**os.environ, "PYTHONPATH": str(pathlib.Path(__file__).parents[2])},
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "os.environ (GUARD_PROBE_LEAK)" in result.stdout
    assert "not-to-be-shown" not in result.stdout.split("left process-wide")[-1]
    assert "2 passed, 1 error" in result.stdout
