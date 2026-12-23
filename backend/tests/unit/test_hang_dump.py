# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The hang watchdog of the test run writes its stacks to a file per worker (1.9.0 P4, #151)."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import pytest

from tests.helpers import hang_dump


def test_a_block_that_runs_too_long_leaves_the_stacks_in_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(hang_dump.DUMP_DIR_ENV, str(tmp_path))
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw7")
    dump = tmp_path / "hang-gw7.txt"
    pause = threading.Event()  # never set: only a bounded wait between two looks at the file
    with hang_dump.watch("tests/x.py::test_slow", after_s=0.05):
        # The block stays open until the dump is complete (bounded at 20 s), no sleep decides it.
        for _ in range(400):
            if dump.exists() and "pending asyncio tasks" in dump.read_text():
                break
            pause.wait(0.05)
    text = dump.read_text()
    assert "tests/x.py::test_slow has run for" in text
    assert "Current thread" in text or "Thread 0x" in text
    assert "--- pending asyncio tasks ---" in text


def test_a_block_that_ends_in_time_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(hang_dump.DUMP_DIR_ENV, str(tmp_path))
    with hang_dump.watch("tests/x.py::test_fast", after_s=30.0):
        pass
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_the_dump_names_the_coroutines_a_pending_task_waits_in(tmp_path: Path) -> None:
    gate = asyncio.Event()

    async def inner() -> None:
        await gate.wait()

    async def outer() -> None:
        await inner()

    task = asyncio.create_task(outer(), name="waits-in-inner")
    await asyncio.sleep(0)
    try:
        path = tmp_path / "dump.txt"
        with path.open("w", encoding="utf-8") as out:
            hang_dump.write_dump(out, "tests/x.py::test_waits", 12.0)
        text = path.read_text()
        assert "task waits-in-inner" in text
        assert " in outer" in text and " in inner" in text
    finally:
        gate.set()
        await task
