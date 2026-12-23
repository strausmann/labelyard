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


def test_a_relative_dump_directory_is_resolved_when_the_watch_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A test that changes the working directory must not take the dump with it (M6)."""
    start, elsewhere = tmp_path / "start", tmp_path / "elsewhere"
    start.mkdir()
    elsewhere.mkdir()
    monkeypatch.chdir(start)
    monkeypatch.setenv(hang_dump.DUMP_DIR_ENV, "dumps")  # relative
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw3")
    pause = threading.Event()
    with hang_dump.watch("tests/x.py::test_chdir", after_s=0.3):
        monkeypatch.chdir(elsewhere)  # what four tests of the suite do, for their own duration
        for _ in range(400):
            if (start / "dumps" / "hang-gw3.txt").exists():
                break
            pause.wait(0.05)
    assert (start / "dumps" / "hang-gw3.txt").exists()
    assert not (elsewhere / "dumps").exists()


def test_a_task_listing_that_fails_still_leaves_the_thread_stacks(tmp_path: Path) -> None:
    """The asyncio registry is a private name; a Python that renames it must not eat the dump."""
    path = tmp_path / "dump.txt"
    broken = type("Registry", (), {"__iter__": lambda _self: 1 / 0})()  # iterating raises
    original = asyncio.tasks._scheduled_tasks  # type: ignore[attr-defined]
    asyncio.tasks._scheduled_tasks = broken  # type: ignore[attr-defined]
    try:
        with path.open("w", encoding="utf-8") as out:
            hang_dump.write_dump(out, "tests/x.py::test_broken_registry", 5.0)
    finally:
        asyncio.tasks._scheduled_tasks = original  # type: ignore[attr-defined]
    text = path.read_text()
    assert "Current thread" in text or "Thread 0x" in text
    assert "pending asyncio tasks could not be listed (ZeroDivisionError)" in text


def test_a_dump_directory_that_cannot_be_made_says_so_and_the_stacks_go_to_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """N-2: ``mkdir`` raising in the watchdog thread was an unhandled, unlogged thread error, and
    the stacks of the hung test were lost. The reason and the stacks are written to stderr."""
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, so nothing can be made below it", encoding="utf-8")
    monkeypatch.setenv(hang_dump.DUMP_DIR_ENV, str(blocker / "dumps"))
    pause = threading.Event()
    seen = ""
    with hang_dump.watch("tests/x.py::test_no_directory", after_s=0.05):
        for _ in range(400):  # bounded: 20 s
            seen += capfd.readouterr().err
            if "pending asyncio tasks" in seen:
                break
            pause.wait(0.05)
    assert "could not be written" in seen and "tests/x.py::test_no_directory" in seen, seen
    assert "NotADirectoryError" in seen or "FileExistsError" in seen, seen
    assert "tests/x.py::test_no_directory has run for" in seen, "the stacks were lost"


@pytest.mark.parametrize("value", ["soon", "", "-5", "nan"])
def test_a_malformed_dump_delay_does_not_break_the_test_run(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wrapper runs around every test: a bad value must fall back, not raise (M7)."""
    monkeypatch.setenv(hang_dump.DUMP_AFTER_ENV, value)
    assert hang_dump.dump_delay_s() == hang_dump.DEFAULT_AFTER_S
    with hang_dump.watch("tests/x.py::test_bad_delay"):
        pass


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
