# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The stacks of a test that does not end, in a file that survives a killed xdist worker.

pytest-timeout (``timeout_method = "thread"``) prints the stacks and then ends the process. Under
xdist that output goes to the worker's captured stderr and never reaches the CI log; the run only
shows "node down: Not properly terminated" (1.9.0 P4 CI run, #151). A watchdog that fires before the
pytest timeout writes the same facts to a file per worker, and CI uploads the directory when a run
fails: every thread's stack, and for the asyncio tasks of every thread's loop the chain of
coroutines they wait in. The watchdog is armed for the whole test (setup, call, teardown).

Where it writes: ``LABELYARD_HANG_DUMP_DIR`` (resolved when the test starts, so a test that changes
the working directory does not move it). With the variable unset, a local run that lasts longer
than the delay prints the dump to the terminal's stderr: that is the point when you wait for a hang,
and it is quiet for every healthy test.

The file goes to a public CI artifact: task names (``create_task(name=...)``) are written verbatim,
so they must never carry an identifier of a real person or a secret. Today they are ids of test
data and component names.
"""

from __future__ import annotations

import faulthandler
import math
import os
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO

DUMP_DIR_ENV = "LABELYARD_HANG_DUMP_DIR"
DUMP_AFTER_ENV = "LABELYARD_HANG_DUMP_AFTER_S"
DEFAULT_AFTER_S = 240.0
"""Below the 300 s of pytest-timeout (pyproject.toml), with room for the dump to be written."""


def _coroutine_chain(task: object) -> list[str]:
    lines: list[str] = []
    coro = task.get_coro()  # type: ignore[attr-defined]
    while coro is not None:
        frame = getattr(coro, "cr_frame", None) or getattr(coro, "gi_frame", None)
        if frame is not None:
            code = frame.f_code
            lines.append(f"    {code.co_filename}:{frame.f_lineno} in {code.co_name}")
        coro = getattr(coro, "cr_await", None) or getattr(coro, "gi_yieldfrom", None)
    return lines


def write_dump(out: TextIO, nodeid: str, waited_s: float) -> None:
    """Every thread's stack, then every pending asyncio task with the coroutines it waits in."""
    import asyncio

    out.write(f"\n=== {nodeid} has run for {waited_s:.0f} s; stacks follow ===\n")
    out.flush()
    faulthandler.dump_traceback(file=out, all_threads=True)
    out.write("\n--- pending asyncio tasks ---\n")
    try:
        # A private name of asyncio (3.12): a later Python may change it, and the thread stacks
        # above are already written, so a failure here costs only this part.
        for task in list(asyncio.tasks._scheduled_tasks):  # type: ignore[attr-defined]
            if task.done():
                continue
            out.write(f"task {task.get_name()}\n")
            out.write("\n".join(_coroutine_chain(task)) + "\n")
            out.write(f"    waiting on {getattr(task, '_fut_waiter', None)!r}\n")
    except Exception as exc:
        out.write(f"pending asyncio tasks could not be listed ({type(exc).__name__})\n")
    out.flush()


def dump_delay_s() -> float:
    """The delay from ``LABELYARD_HANG_DUMP_AFTER_S``; a missing or unusable value is the default.

    The watch wraps every test: a typo in the variable must not make every test error.
    """
    try:
        value = float(os.environ.get(DUMP_AFTER_ENV, DEFAULT_AFTER_S))
    except ValueError:
        return DEFAULT_AFTER_S
    return value if math.isfinite(value) and value > 0 else DEFAULT_AFTER_S


def _open_target(directory: Path | None) -> tuple[TextIO, bool]:
    if directory is None:
        return sys.__stderr__ or sys.stderr, False
    directory.mkdir(parents=True, exist_ok=True)
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    return (directory / f"hang-{worker}.txt").open("a", encoding="utf-8"), True


@contextmanager
def watch(nodeid: str, after_s: float | None = None) -> Iterator[None]:
    """Dump the stacks once when the block runs longer than ``after_s`` seconds."""
    limit = after_s if after_s is not None else dump_delay_s()
    configured = os.environ.get(DUMP_DIR_ENV)
    # Resolved now, not when the watchdog fires: a test may have changed the working directory.
    directory = Path(configured).resolve() if configured else None
    finished = threading.Event()
    started = time.monotonic()

    def watchdog() -> None:
        if finished.wait(limit):
            return
        try:
            out, owned = _open_target(directory)
        except OSError as exc:
            # A directory that cannot be made must not eat the stacks of the hung test (N-2): say
            # why, and write them to stderr like an unset directory.
            stderr = sys.__stderr__ or sys.stderr
            stderr.write(
                f"hang dump of {nodeid} could not be written to {directory} "
                f"({type(exc).__name__}); the stacks follow here\n"
            )
            out, owned = stderr, False
        try:
            write_dump(out, nodeid, time.monotonic() - started)
        finally:
            if owned:
                out.close()

    thread = threading.Thread(target=watchdog, name="hang-dump", daemon=True)
    thread.start()
    try:
        yield
    finally:
        finished.set()
