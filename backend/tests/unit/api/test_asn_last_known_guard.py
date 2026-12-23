# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The memory of the last known numbers is for display only (1.9.0 P4, #151, Task 28a).

``PaperlessConnections.last_known`` holds the assigned numbers of a series' range as one complete
read of Paperless answered them. It exists so that the numbers page can show them, with their
time, while Paperless is down (mockup p4-07b). A preview, a job, a retry, a mark lost and a
release must never act on it: a number is picked, printed or freed on the word of Paperless asked
right now, and a memory that may be hours old is not that.

**What the guard checks.** In the syntax tree of every module of ``app``, every use of the store
(``.last_known.<method>(...)``) must sit in the function that is listed for that method, and a
call named ``recall`` anywhere else, or a use of the attribute that is not a direct method call (an
alias that would hide the next call), fails with file, line and function. Adding a use is a
deliberate edit of ``ALLOWED`` here, which is the point: it is where a reviewer is made to look.

**What it cannot see.** A call through ``getattr``, a name built from strings, a store handed in as
a parameter under another name and called ``recall`` through a function that is itself named in
``ALLOWED`` (the guard trusts the listed functions). The behaviour test
(``test_the_other_routes_stay_at_502_with_no_numbers_and_change_nothing``) shows that mark lost,
release and the summary answer 502 with a memory present, and that is all a behaviour test can
show for a function that does not exist yet (the preview and the job of Task 28b).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).parents[3] / "app"

#: method -> the ``(file below app, function)`` pairs that may call it, and why.
ALLOWED: dict[str, dict[tuple[str, str], str]] = {
    "recall": {
        (
            "asn/service.py",
            "numbers_of_series",
        ): "the numbers page, after a read of Paperless failed",
    },
    "remember": {
        ("asn/service.py", "numbers_of_series"): "a complete read of the range, for the page",
        ("asn/service.py", "summary_of_connection"): "the same read, made for the series picker",
    },
    "forget_connection": {
        ("asn/connections.py", "_invalidate"): "the client is swapped or the connection removed",
    },
    "forget_series": {
        ("asn/series.py", "delete_series"): "the series is gone",
    },
}
#: The module that makes the store; the holder alone builds it.
STORE_MODULE = "asn/last_known.py"
HOLDER = "asn/connections.py"


def _is_store_call(node: ast.AST) -> bool:
    """``<anything>.last_known.<method>(...)``."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "last_known"
    )


def scan(source: str, file: str) -> list[str]:
    """Every use of the memory in ``source`` (a module at ``file`` below ``app``) that is not
    listed in ``ALLOWED``, as ``file:line: what``. Comments and strings are not code."""
    if file == STORE_MODULE:
        return []
    tree = ast.parse(source)
    receivers = {
        id(node.func.value)  # type: ignore[attr-defined]
        for node in ast.walk(tree)
        if _is_store_call(node)
    }
    found: list[str] = []

    def check(node: ast.AST, function: str) -> None:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            method = node.func.attr
            # other modules have a ``recall`` of their own: ours takes ``client=`` and ``rng=``
            ours = {"client", "rng"} <= {kw.arg for kw in node.keywords}
            listed = (file, function) in ALLOWED.get(method, {})
            if (_is_store_call(node) or (method == "recall" and ours)) and not listed:
                found.append(f"{file}:{node.lineno}: {method}() in {function}")
        elif (
            isinstance(node, ast.Attribute)
            and node.attr == "last_known"
            and id(node) not in receivers
            and isinstance(node.ctx, ast.Load)
        ):
            # a direct method call is judged by its Call node; anything else is an alias
            # (``store = holder.last_known``): a store that the next line may call unseen
            found.append(f"{file}:{node.lineno}: last_known used other than as a receiver")
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module == "app.asn.last_known"
            and "LastKnown" in {alias.name for alias in node.names}
            and file != HOLDER
        ):
            found.append(f"{file}:{node.lineno}: LastKnown() is built by the holder only")

    def visit(node: ast.AST, function: str) -> None:
        for child in ast.iter_child_nodes(node):
            check(child, function)
            visit(
                child,
                child.name
                if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef)
                else function,
            )

    visit(tree, "<module>")
    return found


def _app_modules() -> list[tuple[str, str]]:
    return [
        (path.relative_to(APP).as_posix(), path.read_text(encoding="utf-8"))
        for path in sorted(APP.rglob("*.py"))
    ]


def test_only_the_listed_functions_use_the_last_known_numbers() -> None:
    bad = [p for file, source in _app_modules() for p in scan(source, file)]
    assert not bad, (
        "the last known numbers are for the numbers page alone (display only, never to act on): "
        + "; ".join(bad)
    )


def test_the_guard_reads_the_source_it_is_meant_to_read() -> None:
    """The scan would pass vacuously on an empty tree: every listed use must exist."""
    seen: set[tuple[str, str, str]] = set()
    for file, source in _app_modules():
        for fn in ast.walk(ast.parse(source)):
            if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                for node in ast.walk(fn):
                    if _is_store_call(node):
                        seen.add((node.func.attr, file, fn.name))  # type: ignore[attr-defined]
    listed = {(m, f, fn) for m, uses in ALLOWED.items() for f, fn in uses}
    assert listed <= seen, sorted(listed - seen)


# ---------------------------------------------------------------- the guard's own tests
@pytest.mark.parametrize(
    ("source", "file"),
    [
        ("async def preview(c):\n    c.last_known.recall(a, b, client=x, rng=r)", "asn/job.py"),
        (
            "async def change_number(c):\n    c.last_known.recall(a, b, client=x, rng=r)",
            "asn/service.py",
        ),
        ("async def other(c):\n    store = c.last_known\n    store.recall(a, b)", "asn/job.py"),
        ("async def other(store):\n    store.recall(a, b, client=x, rng=r)", "asn/job.py"),
        ("def f(c):\n    return c.last_known", "asn/job.py"),
        ("async def f(c):\n    c.last_known.remember(a, b)", "asn/job.py"),
        ("from app.asn.last_known import LastKnown", "asn/job.py"),
    ],
)
def test_the_scanner_catches_what_it_must(source: str, file: str) -> None:
    assert scan(source, file)


@pytest.mark.parametrize(
    ("source", "file"),
    [
        ("async def numbers_of_series(c):\n    c.last_known.recall(a, b)", "asn/service.py"),
        ("def _invalidate(self):\n    self.last_known.forget_connection(a)", "asn/connections.py"),
        ("from app.asn.last_known import LastKnown", "asn/connections.py"),
        ("# c.last_known.recall(a, b)", "asn/job.py"),
        ("x = 'c.last_known.recall(a, b)'", "asn/job.py"),
        ("async def f(c):\n    c.last_known_text()", "asn/job.py"),
    ],
)
def test_the_scanner_stays_quiet_on_what_is_allowed(source: str, file: str) -> None:
    assert scan(source, file) == []


def test_the_scanner_names_file_line_and_function() -> None:
    (problem,) = scan("x = 1\nasync def job(c):\n    c.last_known.recall(a, b)\n", "asn/job.py")
    assert problem == "asn/job.py:3: recall() in job"
