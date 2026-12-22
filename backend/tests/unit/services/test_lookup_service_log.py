# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The deadline warning of the lookup service is one log record, whatever the caller typed."""

from __future__ import annotations

import asyncio
import logging

import pytest
from app.services import lookup_service
from app.services.lookup_service import AppLookupService, LookupFailedError

pytestmark = pytest.mark.asyncio


async def _never() -> None:
    await asyncio.sleep(5)


async def test_a_deadline_log_cannot_be_forged_with_line_breaks_in_the_caller_value(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(lookup_service, "LOOKUP_DEADLINE_S", 0.05)
    what = "evil\r\nFAKE record\x1b[31m lookup"
    with (
        caplog.at_level(logging.WARNING, logger=lookup_service.__name__),
        pytest.raises(LookupFailedError),
    ):
        await AppLookupService._run(_never(), what)
    records = [r for r in caplog.records if r.name == lookup_service.__name__]
    assert len(records) == 1
    message = records[0].getMessage()
    assert "\r" not in message
    assert "\n" not in message
    assert "\x1b" not in message
    assert "exceeded its deadline" in message
    assert "evil" in message


async def test_a_plain_value_is_logged_unchanged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(lookup_service, "LOOKUP_DEADLINE_S", 0.05)
    with (
        caplog.at_level(logging.WARNING, logger=lookup_service.__name__),
        pytest.raises(LookupFailedError),
    ):
        await AppLookupService._run(_never(), "grocy battery lookup")
    messages = [r.getMessage() for r in caplog.records]
    assert messages == ["grocy battery lookup exceeded its deadline"]
