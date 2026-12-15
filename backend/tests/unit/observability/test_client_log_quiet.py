# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The HTTP client libraries must not write upstream URLs into the log (ADR 0068, ADR 0078)."""

from __future__ import annotations

import logging
import subprocess
import sys

from app import cli
from app.observability.client_log_quiet import install_client_log_quiet

NAMES = ("httpx", "httpcore")

_RESET = "import logging;[logging.getLogger(n).setLevel(0) for n in ('httpx','httpcore')];"
_SHOW = "print([logging.getLogger(n).level for n in ('httpx','httpcore')])"


def _levels_after(code: str) -> str:
    return subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()


def test_install_holds_both_loggers_at_warning(restore_client_log_levels: None) -> None:
    for name in NAMES:
        logging.getLogger(name).setLevel(logging.NOTSET)
    install_client_log_quiet()
    assert [logging.getLogger(n).level for n in NAMES] == [logging.WARNING] * 2


def test_importing_the_image_fetch_changes_no_logger_level() -> None:
    assert _levels_after("import logging, app.images.fetch;" + _SHOW) == "[0, 0]"


def test_importing_the_app_installs_it() -> None:
    """``app.main`` builds the app at import, so a process that serves it is quieted.

    Limit: this proves the app as imported (uvicorn, the integration tests). It says nothing
    about another entry point; the command line has its own test.
    """
    code = "import logging;" + _RESET + "import app.main;" + _SHOW
    assert _levels_after(code) == "[30, 30]"


def test_the_command_line_installs_it(restore_client_log_levels: None) -> None:
    for name in NAMES:
        logging.getLogger(name).setLevel(logging.NOTSET)
    assert cli.main(["--help"]) == 0
    assert [logging.getLogger(n).level for n in NAMES] == [logging.WARNING] * 2
