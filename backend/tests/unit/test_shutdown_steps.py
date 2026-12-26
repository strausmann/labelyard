# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Every step of the shutdown has a bound, a name in the log, and never stops the later ones (#151).

Before: ``runtime.stop()`` could wait the full queue timeout (30 s by default) for a print in
flight, and a step that raised skipped ``engine.dispose()`` and the plugin closes. Now each step
is cut when it runs out of time, a failure is logged with the step's name, and the next step runs.
"""

from __future__ import annotations

import ast
import asyncio
import logging
from pathlib import Path

import app.main
import pytest
from app import shutdown
from app.shutdown import ShutdownSteps

BOUND_S = 10.0


async def _ok() -> None:
    return None


async def _hang() -> None:
    await asyncio.Event().wait()


async def _boom() -> None:
    raise RuntimeError("the step failed")


@pytest.fixture
def small_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(shutdown.STEP_CAPS_S, "step", 0.1)


async def test_a_step_that_completes_returns_true_and_logs_nothing(
    small_caps: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        assert await ShutdownSteps().run("step", _ok) is True
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_a_step_that_raises_is_logged_by_name_and_does_not_raise(
    small_caps: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR):
        assert await ShutdownSteps().run("step", _boom) is False
    message = " ".join(r.getMessage() for r in caplog.records)
    assert "step" in message and "failed" in message
    assert any(r.exc_info for r in caplog.records), "the traceback is logged"


async def test_a_step_that_runs_out_of_time_is_cut_and_logged_by_name(
    small_caps: None, caplog: pytest.LogCaptureFixture
) -> None:
    cancelled = asyncio.Event()

    async def _hang_and_note() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    with caplog.at_level(logging.ERROR):
        async with asyncio.timeout(BOUND_S):  # the cap is 0.1 s: a hang would fail here
            assert await ShutdownSteps().run("step", _hang_and_note) is False

    assert cancelled.is_set(), "the cut step was cancelled, not abandoned"
    assert any(
        "step" in r.getMessage() and "ran out of time" in r.getMessage() for r in caplog.records
    )


async def test_the_later_steps_run_after_a_failed_and_after_a_hanging_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("first", "second", "third"):
        monkeypatch.setitem(shutdown.STEP_CAPS_S, name, 0.1)
    ran: list[str] = []

    async def _record() -> None:
        ran.append("third")

    steps = ShutdownSteps()
    async with asyncio.timeout(BOUND_S):
        await steps.run("first", _boom)
        await steps.run("second", _hang)
        await steps.run("third", _record)

    assert ran == ["third"]


async def test_a_cancel_of_the_whole_shutdown_still_lets_the_later_steps_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second SIGINT cancels the lifespan task: ``engine.dispose()`` must run all the same, and
    the cancel is passed on once the steps are done."""
    for name in ("first", "second"):
        monkeypatch.setitem(shutdown.STEP_CAPS_S, name, 5.0)
    entered = asyncio.Event()
    ran: list[str] = []

    async def _wait() -> None:
        entered.set()
        await asyncio.Event().wait()

    async def _record() -> None:
        ran.append("second")

    async def _shutdown() -> None:
        steps = ShutdownSteps()
        await steps.run("first", _wait)
        await steps.run("second", _record)
        steps.finish()

    task = asyncio.create_task(_shutdown())
    await entered.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        async with asyncio.timeout(BOUND_S):
            await task
    assert ran == ["second"]


async def test_finish_does_nothing_when_nothing_was_cancelled() -> None:
    ShutdownSteps().finish()


# ----------------------------------------------------------------------------- the lifespan


def _lifespan_finally() -> tuple[list[ast.stmt], Path]:
    path = Path(app.main.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_serve":
            tries = [n for n in node.body if isinstance(n, ast.Try) and n.finalbody]
            assert tries, "the lifespan has no try/finally any more"
            return tries[-1].finalbody, path
    raise AssertionError("no _serve function (the body of the lifespan) in app/main.py")


def _is_steps_run(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "run"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "steps"
    )


def _awaits_outside_steps(statements: list[ast.stmt]) -> list[int]:
    """Line numbers of the ``await`` expressions that are not an argument of ``steps.run(...)``."""
    found: list[int] = []

    def visit(node: ast.AST) -> None:
        if _is_steps_run(node):
            return  # whatever is awaited inside is bounded by the step
        if isinstance(node, ast.Await):
            if _is_steps_run(node.value):
                return  # ``await steps.run(...)`` itself
            found.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child)

    for statement in statements:
        visit(statement)
    return found


def _step_names(statements: list[ast.stmt]) -> list[str]:
    names: list[str] = []
    for statement in statements:
        for node in ast.walk(statement):
            if _is_steps_run(node) and isinstance(node, ast.Call):
                first = node.args[0] if node.args else None
                if isinstance(first, ast.Constant):
                    names.append(str(first.value))
    return names


def test_no_await_of_the_lifespan_shutdown_runs_outside_a_bounded_step() -> None:
    """GUARD (a source scan: it sees text, not behaviour). It cannot tell a comment from code, so
    keep ``steps.run`` out of comments; a failure names the file and the line. A behavioural test
    of "every await is bounded" does not exist: the awaits are different objects with no common
    entry point to put a hanging double behind."""
    finalbody, path = _lifespan_finally()

    lines = _awaits_outside_steps(finalbody)

    assert not lines, f"{path}:{lines}: an await in the lifespan shutdown without a bounded step"


def test_every_step_of_the_lifespan_shutdown_has_a_cap_and_every_cap_a_step() -> None:
    finalbody, _ = _lifespan_finally()

    names = _step_names(finalbody)

    assert sorted(names) == sorted(shutdown.STEP_CAPS_S), (
        "steps.run names in app/main.py and shutdown.STEP_CAPS_S differ"
    )
    assert len(names) == len(set(names)), "a step name is used twice"


def test_the_steps_run_in_the_order_the_budget_counts_them() -> None:
    """The budget treats the steps before the runtime as part of the print's window and the ones
    after it as extra time: the order in ``app/main.py`` is what makes that true."""
    finalbody, _ = _lifespan_finally()

    names = _step_names(finalbody)

    expected = [
        *shutdown.STEPS_BEFORE_RUNTIME,
        shutdown.RUNTIME_STEP,
        *shutdown.STEPS_AFTER_RUNTIME,
    ]
    assert names == expected


# ----------------------------------------------------------------------------- N-1: whose timeout


async def test_a_timeout_raised_by_the_step_itself_is_a_failure_not_a_cap(
    small_caps: None, caplog: pytest.LogCaptureFixture
) -> None:
    """A pool timeout inside ``engine.dispose`` is the step failing, not the step running out of
    its cap: the log must not say the cap was hit (and hide the traceback)."""

    async def _own_timeout() -> None:
        raise TimeoutError("pool timed out")

    with caplog.at_level(logging.ERROR):
        assert await ShutdownSteps().run("step", _own_timeout) is False

    messages = [r.getMessage() for r in caplog.records]
    assert any("failed" in m for m in messages), messages
    assert not any("ran out of time" in m for m in messages), messages
    assert any(r.exc_info for r in caplog.records), "the traceback is logged"


async def test_a_step_cut_by_its_cap_is_still_reported_as_out_of_time(
    small_caps: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR):
        assert await ShutdownSteps().run("step", _hang) is False

    assert any("ran out of time" in r.getMessage() for r in caplog.records)


async def test_a_step_may_pass_its_own_cap(caplog: pytest.LogCaptureFixture) -> None:
    """The printer runtime's cap follows the deadline, so the lifespan passes it in."""
    with caplog.at_level(logging.ERROR):
        assert await ShutdownSteps().run("step", _hang, cap_s=0.2) is False

    assert any("after 0.2 s" in r.getMessage() for r in caplog.records)
