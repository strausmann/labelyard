# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""SIGTERM while a browser holds an event stream open: the hub must end by itself (1.9.0 P4, #151).

The real server, as a child process, started with the command of the Dockerfile (the helper reads
it), a temporary database, one open ``/api/v1/events`` stream. ``docker stop`` sends SIGTERM and
kills after 10 s. Uvicorn waits for open connections before the lifespan shutdown starts, an
event stream is open until it idles out (300 s), and the Dockerfile set no bound: the hub never
reached its own shutdown.

The bound of these tests is generous on purpose (a slow CI machine must not turn them red): the
defect they catch is "the process stays up until the stream idles out", which is ten times the
bound. The 10 s of Docker are checked as arithmetic in ``test_shutdown_budget.py``, not by a clock.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from pathlib import Path

import httpx
from app.auth.key_generator import generate_api_key
from app.models.api_key import ApiKey
from app.repositories import api_keys as api_keys_repo
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.helpers.hub_process import Hub, dockerfile_command, running_hub, wait_until_healthy

END_BOUND_S = 30.0
STREAM_URL = "/api/v1/events"
_log = logging.getLogger(__name__)


async def _create_read_key(hub: Hub) -> str:
    engine = create_async_engine(hub.database_url, connect_args={"timeout": 30})
    try:
        plaintext, prefix, hashed = generate_api_key()
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            await api_keys_repo.create(
                db,
                ApiKey(
                    name="sigterm-test",
                    key_hash=hashed,
                    key_prefix=prefix,
                    scopes=["read"],
                    allowed_printer_ids=[],
                    enabled=True,
                    notes="test",
                ),
            )
        return plaintext
    finally:
        await engine.dispose()


async def _read_until_hello(lines: object) -> None:
    async for line in lines:  # type: ignore[attr-defined]
        if line.startswith("event: hello"):
            return
    raise AssertionError("the stream ended before its greeting")


async def _stop_with_an_open_stream(tmp_path: Path, command: str) -> tuple[float | None, bool, str]:
    """Open one stream, send SIGTERM; return (seconds to end, stream ended by itself, log)."""
    with running_hub(tmp_path, command=command) as hub:
        await asyncio.to_thread(wait_until_healthy, hub)
        key = await _create_read_key(hub)
        async with (
            httpx.AsyncClient(base_url=hub.base_url, timeout=None) as client,
            client.stream("GET", STREAM_URL, headers={"X-Label-Hub-Key": key}) as response,
        ):
            assert response.status_code == 200
            lines = response.aiter_lines()
            await asyncio.wait_for(_read_until_hello(lines), timeout=30)

            async def _drain() -> None:
                async for _ in lines:
                    pass

            drain = asyncio.create_task(_drain())
            hub.terminate()
            seconds = await asyncio.to_thread(hub.seconds_to_end, END_BOUND_S)
            _log.info("seconds from SIGTERM to the end of the process: %s", seconds)
            ended_by_itself = drain.done() and drain.exception() is None
            if not drain.done():
                drain.cancel()
            with contextlib.suppress(asyncio.CancelledError, httpx.HTTPError):
                await drain
        return seconds, ended_by_itself, hub.log_text()


async def test_sigterm_with_an_open_event_stream_ends_the_hub(tmp_path: Path) -> None:
    seconds, stream_ended, log = await _stop_with_an_open_stream(tmp_path, dockerfile_command())

    assert seconds is not None, f"the hub is still running {END_BOUND_S} s after SIGTERM"
    assert "Application shutdown complete" in log, "the lifespan shutdown never ran"
    assert stream_ended, "the client's stream was not ended in an orderly way"


async def test_the_hub_ends_without_the_uvicorn_bound_when_streams_end_themselves(
    tmp_path: Path,
) -> None:
    """Without ``--timeout-graceful-shutdown`` only the streams ending themselves can do it."""
    command = re.sub(r"--timeout-graceful-shutdown\s+\S+", "", dockerfile_command())
    assert "timeout-graceful-shutdown" not in command

    seconds, stream_ended, log = await _stop_with_an_open_stream(tmp_path, command)

    assert seconds is not None, f"the hub is still running {END_BOUND_S} s after SIGTERM"
    assert "Application shutdown complete" in log
    assert stream_ended
