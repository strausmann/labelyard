# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The production call sites of the aiosqlite workaround are guarded (1.9.0 P4, #151).

``tests/conftest.py`` installs ``aiosqlite_stop_once`` for every test engine of the suite, so no
test *inside* the suite can tell whether the application itself does: removing the call from
``app/db/engine.py`` or ``alembic/env.py`` left the db tests green (found by mutation in the
re-review). These tests start a fresh interpreter, which never loads the conftest, and ask it
whether the ``Pool`` listener is there after the application's own code ran:

* importing ``app.db.engine`` (what the hub does) installs it;
* running Alembic through ``alembic.command`` (``alembic upgrade``, which does not import the
  engine module) installs it for Alembic's own engine;
* the control: importing the models alone does not (so the probe can say no).

The guards of the workaround itself are in ``test_aiosqlite_stop_once.py``.
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.conftest import SETTINGS_ENV_PREFIXES

BACKEND = Path(__file__).resolve().parents[2]

_PROBE = """
from sqlalchemy import event
from sqlalchemy.pool import Pool
from app.compat.aiosqlite_stop_once import _stop_once
print("INSTALLED" if event.contains(Pool, "connect", _stop_once) else "MISSING")
"""


def _interpreter(code: str, database: Path) -> str:
    """Run ``code`` in a fresh interpreter in ``backend/`` and return its last line of output."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(SETTINGS_ENV_PREFIXES)}
    env["LABELYARD_DATABASE_URL"] = f"sqlite+aiosqlite:///{database}"
    # Obviously fake, derived at runtime from readable text (no high-entropy literal), as in the
    # conftest: the settings and the sealing migration need a key to start.
    env["LABELYARD_SECRET_KEY"] = base64.urlsafe_b64encode(
        b"test-secret-key-0123456789abcdef"
    ).decode()
    env["LABELYARD_PUBLIC_URL"] = "http://localhost:8000"
    done = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code) + _PROBE],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, f"the interpreter failed:\n{done.stderr[-3000:]}"
    return done.stdout.strip().splitlines()[-1]


def test_the_application_installs_the_workaround_itself(tmp_path: Path) -> None:
    """``app/db/engine.py`` calls ``install()`` before its engine opens a connection."""
    assert _interpreter("import app.db.engine", tmp_path / "app.db") == "INSTALLED"


def test_alembic_installs_the_workaround_for_its_own_engine(tmp_path: Path) -> None:
    """``alembic/env.py`` builds an engine of its own and never imports ``app.db.engine``."""
    database = tmp_path / "alembic.db"
    code = f"""
        from alembic import command
        from alembic.config import Config

        cfg = Config("alembic.ini")
        cfg.set_main_option("sqlalchemy.url", "sqlite+aiosqlite:///{database}")
        cfg.attributes["configure_logger"] = False
        command.upgrade(cfg, "head")
    """
    assert _interpreter(code, database) == "INSTALLED"


def test_the_probe_can_say_no(tmp_path: Path) -> None:
    """Control: a process that only loads the models has not installed it, so the two tests above
    are not green for the wrong reason (a probe that always says yes, a conftest that leaks in)."""
    assert _interpreter("import app.models", tmp_path / "control.db") == "MISSING"


@pytest.mark.parametrize("path", ["app/db/engine.py", "alembic/env.py"])
def test_each_call_site_still_names_the_workaround(path: str) -> None:
    """GUARD (a source scan: it sees text, not behaviour; the subprocess tests above are the
    behaviour). It fails with the file named when somebody moves the call into a comment or a
    branch the subprocess does not reach."""
    text = (BACKEND / path).read_text(encoding="utf-8")
    code_lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]

    assert any("aiosqlite_stop_once.install()" in line for line in code_lines), path
