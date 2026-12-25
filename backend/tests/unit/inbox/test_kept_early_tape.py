# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The webhook's early tape read is bounded, once per printer and delivery, and remembers a silent
printer (1.9.0 P5b, #551, whole-branch review I3). The webhook as a whole: ``tests/integration/
test_kept_print_without_web_address.py``."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from app.inbox import kept_execute
from app.inbox.kept_execute import early_tape_mm

pytestmark = pytest.mark.asyncio


class _Service:
    def __init__(self, tape_mm: int | None, *, silent: bool = False) -> None:
        self._printer_id = object()
        self._tape_mm, self._silent, self.reads = tape_mm, silent, 0

    async def loaded_tape_mm(self) -> int | None:
        self.reads += 1
        if self._silent:
            await asyncio.sleep(30)
        return self._tape_mm


def _request() -> Any:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))


async def test_a_printer_is_read_once_per_delivery_however_many_decisions_use_it() -> None:
    request, service = _request(), _Service(12)
    seen: dict[int, int | None] = {}
    assert [await early_tape_mm(request, service, seen) for _ in range(3)] == [12, 12, 12]
    assert service.reads == 1


async def test_a_silent_printer_is_cut_off_and_not_asked_again_for_a_while(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(kept_execute, "EARLY_TAPE_READ_S", 0.05)
    request, service = _request(), _Service(12, silent=True)
    assert await early_tape_mm(request, service, {}) is None
    assert service.reads == 1
    assert await early_tape_mm(request, service, {}) is None  # the next delivery
    assert service.reads == 1


async def test_a_printer_that_answered_is_asked_again_by_the_next_delivery() -> None:
    request, service = _request(), _Service(9)
    assert await early_tape_mm(request, service, {}) == 9
    assert await early_tape_mm(request, service, {}) == 9
    assert service.reads == 2


async def test_a_printer_that_answers_nothing_fast_is_not_remembered_as_silent() -> None:
    """Only a read that ran out of time is remembered: an offline printer answers at once, and the
    next delivery looks again (a tape loaded since must count)."""
    request, service = _request(), _Service(None)
    assert await early_tape_mm(request, service, {}) is None
    service._tape_mm = 12
    assert await early_tape_mm(request, service, {}) == 12


async def test_the_memory_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kept_execute, "EARLY_TAPE_READ_S", 0.05)
    monkeypatch.setattr(kept_execute, "EARLY_TAPE_MEMORY_S", 0.0)
    request, service = _request(), _Service(12, silent=True)
    await early_tape_mm(request, service, {})
    await early_tape_mm(request, service, {})
    assert service.reads == 2
