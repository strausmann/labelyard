# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The client slot of ``live_config``: users, retiring, and closing after the last user.

One piece of logic for every integration that keeps a long-lived HTTP client (the plugins through
``StoreBoundPlugin`` and the Paperless client).
"""

from __future__ import annotations

import httpx
from app.integrations.live_config import ClientSlot


def slot() -> ClientSlot:
    return ClientSlot(httpx.AsyncClient())


async def test_a_new_slot_has_no_users_and_is_not_retired() -> None:
    s = slot()
    assert (s.users, s.retired) == (0, False)
    await s.client.aclose()


async def test_acquire_counts_users_and_release_of_a_live_slot_never_asks_to_close() -> None:
    s = slot()
    s.acquire()
    s.acquire()
    assert s.users == 2
    assert s.release() is False
    assert s.release() is False
    assert s.users == 0
    await s.client.aclose()


async def test_retiring_an_idle_slot_asks_to_close_at_once() -> None:
    s = slot()
    assert s.retire() is True
    assert s.retired
    await s.client.aclose()


async def test_retiring_a_busy_slot_closes_only_after_the_last_user() -> None:
    s = slot()
    s.acquire()
    s.acquire()
    assert s.retire() is False
    assert s.release() is False  # one user is left
    assert s.release() is True  # the last one closes
    await s.client.aclose()


async def test_retiring_twice_is_harmless() -> None:
    s = slot()
    s.acquire()
    assert s.retire() is False
    assert s.retire() is False
    assert s.release() is True
    await s.client.aclose()


def test_the_old_private_name_still_points_at_the_slot() -> None:
    from app.integrations import live_config

    assert live_config._ClientSlot is ClientSlot
