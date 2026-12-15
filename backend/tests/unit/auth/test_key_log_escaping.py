# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Rejected API keys are logged with their prefix escaped (CodeQL py/log-injection #18, #19).

The prefix comes from the request header. HTTP parsers refuse CR/LF in header values, but the
function itself must not rely on that: a control character in the prefix must not start a new
log line.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from app.auth import dependencies
from app.repositories import api_keys as repositories_api_keys
from fastapi import HTTPException as fastapi_HTTPException

_KEY = "lph_\x1b[2J\r\nFAKE\u2028LOG 0123456789abcdef"


def _messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == dependencies._log.name]


async def test_unknown_key_prefix_is_logged_escaped(monkeypatch, caplog):
    async def no_row(_session, _prefix):
        return None

    monkeypatch.setattr(repositories_api_keys, "get_by_prefix", no_row)
    caplog.set_level(logging.DEBUG, logger=dependencies._log.name)

    with pytest.raises(fastapi_HTTPException) as exc:
        await dependencies._validate_api_key(
            None,  # type: ignore[arg-type]  # the repo is patched; no session is used
            _KEY,
            "read",
            "192.0.2.1",
        )
    assert exc.value.status_code == 401

    messages = _messages(caplog)
    assert messages, "the rejected key must still be logged"
    assert not any(c in m for m in messages for c in ("\n", "\r", "\x1b", "\u2028"))
    assert any("\\x1b" in m and "\\r\\n" in m for m in messages)


async def test_bcrypt_mismatch_prefix_is_logged_escaped(monkeypatch, caplog):
    row = SimpleNamespace(enabled=True, expires_at=None, key_hash="unused")

    async def a_row(_session, _prefix):
        return row

    async def mismatch(_key, _hash):
        return False

    monkeypatch.setattr(repositories_api_keys, "get_by_prefix", a_row)
    monkeypatch.setattr(dependencies, "verify_api_key_async", mismatch)
    caplog.set_level(logging.DEBUG, logger=dependencies._log.name)

    with pytest.raises(fastapi_HTTPException) as exc:
        await dependencies._validate_api_key(
            None,  # type: ignore[arg-type]  # the repo is patched; no session is used
            _KEY,
            "read",
            "192.0.2.1",
        )
    assert exc.value.status_code == 401

    messages = _messages(caplog)
    assert messages, "the rejected key must still be logged"
    assert not any(c in m for m in messages for c in ("\n", "\r", "\x1b", "\u2028"))
    assert any("\\x1b" in m and "\\r\\n" in m for m in messages)
