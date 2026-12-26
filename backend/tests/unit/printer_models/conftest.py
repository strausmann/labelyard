# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Test isolation for printer-model registry tests."""

import pytest
from app.printer_models.registry import ModelRegistry


@pytest.fixture(autouse=True)
def _clear_model_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty, undiscovered registry for each test; monkeypatch puts both back.

    The flag goes with the list: emptied but still "discovered", ``ensure_discovered`` would do
    nothing and every driver lookup would fail, depending on what ran before on the worker.
    """
    monkeypatch.setattr(ModelRegistry, "_models", [])
    monkeypatch.setattr(ModelRegistry, "_discovered", False)
