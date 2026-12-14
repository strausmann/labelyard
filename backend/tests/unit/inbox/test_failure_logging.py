# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Handlers that run after a failed print log type names only, never an error's message.

The original error (a print or payload failure) can carry request values in its message. A second
failure inside the handler chains it, so ``logger.exception`` would print it as well. Every test
raises both errors with a recognisable value and reads the whole log at DEBUG, formatted
traceback included.

Counter-test: with ``logger.exception`` back in place of ``log_failure``, each test is red because
the chained original message appears in the traceback.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Coroutine
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from app.api.routes import inbox_print, inbox_sheet
from app.inbox import grocy_execute
from app.inbox.grocy_execute import _Added, _unpark
from app.inbox.safe_log import error_chain, log_failure

SECRET = "PAYLOAD-VALUE-4711"


def _everything(caplog: pytest.LogCaptureFixture) -> str:
    """Messages and formatted tracebacks of every record on every logger."""
    parts = [caplog.text]
    for r in caplog.records:
        parts.append(r.getMessage())
        parts.append(str(r.exc_info))
        parts.append(r.exc_text or "")
    return "\n".join(parts)


async def _in_handler(
    caplog: pytest.LogCaptureFixture, run: Callable[[], Coroutine[Any, Any, object]]
) -> str:
    """Run ``run`` inside the handler of an original error that carries the payload value."""
    caplog.set_level(logging.DEBUG)
    try:
        raise ValueError(f"original print failure {SECRET}")
    except ValueError:
        await run()
    return _everything(caplog)


class _FailingTransaction:
    async def __aenter__(self) -> None:
        raise RuntimeError(f"second failure {SECRET}")

    async def __aexit__(self, *exc: object) -> None:
        return None


async def _boom(*_a: object, **_k: object) -> AsyncIterator[None]:
    raise RuntimeError(f"second failure {SECRET}")


async def test_unpark_logs_type_names_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(grocy_execute, "write_transaction", lambda _s: _FailingTransaction())
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    added = [_Added(item_id=uuid4(), outcome="parked", copies=1, version=1)]

    text = await _in_handler(
        caplog,
        lambda: _unpark(request, None, added, auth=None, body_hash="h"),  # type: ignore[arg-type]
    )

    assert SECRET not in text
    assert "could not be taken back" in text
    assert "RuntimeError" in text and "ValueError" in text


async def test_release_quietly_logs_type_names_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(inbox_print, "release_claim", _boom)

    text = await _in_handler(
        caplog,
        lambda: inbox_print.release_quietly(None, uuid4(), None),  # type: ignore[arg-type]
    )

    assert SECRET not in text
    assert "could not be released" in text
    assert "RuntimeError" in text


async def test_print_settle_logs_type_names_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(inbox_print, "finish_print", _boom)

    text = await _in_handler(
        caplog,
        lambda: inbox_print._settle(None, uuid4(), [], [], None),  # type: ignore[arg-type]
    )

    assert SECRET not in text
    assert text.count("could not be removed") >= 2  # both tries logged
    assert "RuntimeError" in text


async def test_sheet_settle_logs_type_names_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(inbox_sheet, "finish_print", _boom)

    text = await _in_handler(
        caplog,
        lambda: inbox_sheet._settle(None, uuid4(), [], [], None),  # type: ignore[arg-type]
    )

    assert SECRET not in text
    assert text.count("could not be removed") >= 2
    assert "RuntimeError" in text


async def test_sheet_unwind_count_failure_logs_type_names_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(inbox_sheet, "_queued_items", _boom)

    async def _no_release(*_a: object, **_k: object) -> None:
        return None

    monkeypatch.setattr(inbox_sheet, "release_quietly", _no_release)
    run = inbox_sheet._Run(expansion=SimpleNamespace(), queued_job_ids=["j1"])  # type: ignore[arg-type]

    text = await _in_handler(
        caplog,
        lambda: inbox_sheet._unwind(None, uuid4(), run, None),  # type: ignore[arg-type]
    )

    assert SECRET not in text
    assert "could not be counted" in text


def test_error_chain_names_the_whole_chain_and_stops_on_a_cycle() -> None:
    try:
        try:
            raise ValueError(SECRET)
        except ValueError:
            raise RuntimeError(SECRET) from None
    except RuntimeError as exc:
        chain = error_chain(exc)
    assert chain == "RuntimeError <- ValueError"
    assert SECRET not in chain

    a = ValueError("a")
    b = KeyError("b")
    a.__context__ = b
    b.__context__ = a
    assert error_chain(a) == "ValueError <- KeyError"


def test_log_failure_has_no_traceback(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    log = logging.getLogger("t")
    try:
        raise ValueError(SECRET)
    except ValueError as exc:
        log_failure(log, "step %d failed", 3, exc=exc)
    assert caplog.records[0].exc_info is None
    assert caplog.records[0].getMessage() == "step 3 failed (ValueError)"
