# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The HTTP client libraries must not write upstream URLs into the log (ADR 0068, ADR 0078)."""

from __future__ import annotations

import logging
import subprocess
import sys

import pytest
from app.observability.client_log_quiet import install_client_log_quiet

NAMES = ("httpx", "httpcore")


@pytest.fixture
def restore_levels() -> object:
    saved = {n: logging.getLogger(n).level for n in NAMES}
    yield
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)


def test_install_holds_both_loggers_at_warning(restore_levels: object) -> None:
    for name in NAMES:
        logging.getLogger(name).setLevel(logging.NOTSET)
    install_client_log_quiet()
    assert [logging.getLogger(n).level for n in NAMES] == [logging.WARNING] * 2


def test_importing_the_image_fetch_changes_no_logger_level() -> None:
    code = (
        "import logging, app.images.fetch;"
        "print([logging.getLogger(n).level for n in ('httpx','httpcore')])"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    assert out.strip() == "[0, 0]"


def test_the_app_factory_installs_it() -> None:
    import inspect

    from app import main

    assert "install_client_log_quiet()" in inspect.getsource(main)
