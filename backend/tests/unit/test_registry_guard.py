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


def test_what_a_first_import_registers_is_not_a_change(put_back: None) -> None:
    page_jobs._RENDERERS.pop("test_page", None)
    before = snapshot_registries()
    page_jobs.register_page_renderer("test_page", lambda _p: b"")

    assert changed_registries(before) == []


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
