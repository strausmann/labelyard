# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The real hub as a child process, started the way the Dockerfile starts it (1.9.0 P4, #151).

``start_hub`` reads the ``CMD`` of ``backend/Dockerfile`` and runs exactly that command with
``sh -c`` (``exec`` keeps the PID, so a signal reaches uvicorn itself): the same uvicorn flags, the
same port expansion, a temporary database. Only the address is changed (``--host 127.0.0.1``). A
test that signals this process measures what Docker's ``stop`` measures, minus tini.

Nothing here is a secret: the key of the hub is derived from readable text at run time, the API key
is made for the temporary database and lives only in the test.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx

from tests.conftest import SETTINGS_ENV_PREFIXES

BACKEND = Path(__file__).resolve().parents[2]
DOCKERFILE = BACKEND / "Dockerfile"


def dockerfile_command() -> str:
    """The shell command of the image's ``CMD`` (``sh -c <this>``), line continuations joined."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    start = text.rindex("\nCMD ") + 1
    joined = re.sub(r"\\\s*\n\s*", "", text[start:])
    exec_form = json.loads(joined.removeprefix("CMD ").split("\n", 1)[0])
    assert exec_form[:2] == ["sh", "-c"], exec_form
    return str(exec_form[2])


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@dataclass
class Hub:
    """A running hub: the process, where it listens, its database and its log."""

    process: subprocess.Popen[bytes]
    port: int
    database: Path
    log: Path

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def database_url(self) -> str:
        return f"sqlite+aiosqlite:///{self.database}"

    def log_text(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    signalled_at: float = 0.0

    def terminate(self) -> None:
        """SIGTERM, as ``docker stop`` sends it."""
        self.signalled_at = time.monotonic()
        self.process.send_signal(signal.SIGTERM)

    def seconds_to_end(self, timeout_s: float) -> float | None:
        """Seconds from the signal until the process ended; ``None`` when it still runs after
        ``timeout_s`` (the caller decides what a generous bound is, never this helper)."""
        try:
            self.process.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return None
        return time.monotonic() - self.signalled_at


@contextmanager
def running_hub(
    tmp_path: Path, *, command: str | None = None, env: dict[str, str] | None = None
) -> Iterator[Hub]:
    """Start the hub on a free loopback port; whatever is left of it is killed on exit."""
    port = _free_port()
    log = tmp_path / "hub.log"
    # The migrations read ``sqlalchemy.url`` of alembic.ini (``./data/hub.db``, relative to the
    # working directory), the app reads LABELYARD_DATABASE_URL: the same relative path in a
    # temporary working directory makes them one file.
    workdir = tmp_path / "work"
    (workdir / "data").mkdir(parents=True)
    database = workdir / "data" / "hub.db"
    child_env = {
        k: v for k, v in os.environ.items() if not k.upper().startswith(SETTINGS_ENV_PREFIXES)
    }
    child_env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{child_env.get('PATH', '')}"
    child_env["PYTHONPATH"] = str(BACKEND)
    child_env.update(
        LABELYARD_SECRET_KEY=base64.urlsafe_b64encode(b"hub-process-key-0123456789abcdef").decode(),
        LABELYARD_PUBLIC_URL=f"http://127.0.0.1:{port}",
        LABELYARD_DATABASE_URL="sqlite+aiosqlite:///./data/hub.db",
        LABELYARD_SERVER_PORT=str(port),
        FORWARDED_ALLOW_IPS="127.0.0.1",
        PYTHONUNBUFFERED="1",
    )
    child_env.update(env or {})
    shell = (command or dockerfile_command()).replace("--host 0.0.0.0", "--host 127.0.0.1")
    with log.open("wb") as sink:
        process = subprocess.Popen(
            ["sh", "-c", shell],
            cwd=workdir,
            env=child_env,
            stdout=sink,
            stderr=subprocess.STDOUT,
        )
    hub = Hub(process, port, database, log)
    try:
        yield hub
    finally:
        if process.poll() is None:
            process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=30)


def wait_until_healthy(hub: Hub, timeout_s: float = 90.0) -> None:
    """Block until ``/healthz`` answers (the migrations run first); fail with the log's tail."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if hub.process.poll() is not None:
            raise AssertionError(f"the hub ended while starting:\n{hub.log_text()[-3000:]}")
        with contextlib.suppress(httpx.HTTPError):
            if httpx.get(f"{hub.base_url}/healthz", timeout=2.0).status_code == 200:
                return
        time.sleep(0.2)
    raise AssertionError(f"the hub did not become healthy:\n{hub.log_text()[-3000:]}")
