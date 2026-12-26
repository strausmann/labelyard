# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The real lifespan, settled: it returns after the cleanup run at start has ended.

The lifespan's cleanup task runs the inbox expiry at start: six write transactions in a row,
each taking the database write lock first. A test that writes while the run is still going
competes with it for that lock, and SQLite does not queue its waiters, so one of them can run
into the 5 s busy timeout on a loaded runner ("database is locked"). Every fixture that starts
the real lifespan gets this one behaviour from ``settle_cleanup_at_start``; a test whose subject
is the run at start opts out with ``@pytest.mark.cleanup_at_start``.
"""

from __future__ import annotations

import asyncio

import pytest
from app.services.cleanup_task import CleanupTask

HANG_GUARD_S = 30.0
"""A guard against a hang, not a speed claim: the run ends in well under a second."""


class SettledCleanupTask(CleanupTask):
    """The lifespan's cleanup task whose ``start`` returns once the run at start has ended."""

    async def start(self) -> None:
        await super().start()
        async with asyncio.timeout(HANG_GUARD_S):
            await self.first_run_done.wait()


def settle_cleanup_at_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every lifespan of this test start after the cleanup run at start has ended."""
    monkeypatch.setattr("app.main.CleanupTask", SettledCleanupTask)
