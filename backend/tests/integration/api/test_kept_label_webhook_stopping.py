# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept's label webhook while the hub stops (1.9.0 P4, #151).

From the stop signal on the delivery is refused at the door: 503 ``hub_stopping`` with
``Retry-After``, nothing stored, nothing printed, no delivery remembered. Kept's own contract has
no retry of its own (a person presses Try again), so the answer says "not now" and the call log
says why. Every name, code and id is invented.
"""

from __future__ import annotations

import pytest
from app.inbox import kept_execute
from app.services.errors import HUB_STOPPING_RETRY_AFTER_S

from tests.helpers.kept_rig import _tape_backend
from tests.integration.api.test_kept_label_webhook_routing import (
    CARRIER,
    COPIES5,
    body,
    calls,
    code_of,
    items,
    jobs,
    kept_rows,
    now_t,
    rig_with_web,
    set_rules,
)

pytestmark = pytest.mark.asyncio

__all__ = ["_tape_backend"]


@pytest.fixture(autouse=True)
def _fresh_cap() -> None:
    kept_execute.cap_limiter.clear()
    CARRIER.clear()


async def test_a_delivery_is_refused_with_503_and_leaves_nothing_behind(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(None, COPIES5)
        rig.app.state.print_queue.begin_drain()

        resp = await rig.send(
            body(code="K7D2QX", name="Stop item", copies=1, target_id="stop-1"),
            t=now_t(),
            delivery="stop-1",
        )

        assert resp.status_code == 503, resp.text
        assert code_of(resp) == "hub_stopping"
        assert resp.headers["Retry-After"] == str(HUB_STOPPING_RETRY_AFTER_S)
        assert "stopping" in resp.json()["detail"]["error_message"]
        assert [c.reason for c in await calls()] == ["hub_stopping"]
        assert await jobs() == []
        assert await items() == []
        assert await kept_rows() == [], (
            "the refused delivery was remembered: a retry would be a duplicate"
        )


async def test_a_delivery_past_the_door_when_the_signal_arrives_is_refused_the_same_way(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The delivery was admitted and then waited; the queue refuses its print
    (``HubStoppingError``). That is the door's answer, not a failure of storage."""
    original = kept_execute._form_of

    def signal_then_form(request, *args):
        form = original(request, *args)
        request.app.state.print_queue.begin_drain()
        return form

    monkeypatch.setattr(kept_execute, "_form_of", signal_then_form)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(None, COPIES5)

        resp = await rig.send(
            body(code="K7D2QX", name="Late stop item", copies=1, target_id="stop-2"),
            t=now_t(),
            delivery="stop-2",
        )

        assert resp.status_code == 503, resp.text
        assert code_of(resp) == "hub_stopping"
        assert resp.headers["Retry-After"] == str(HUB_STOPPING_RETRY_AFTER_S)
        assert [c.reason for c in await calls()] == ["hub_stopping"]
        assert await jobs() == []
        assert await items() == []
        assert await kept_rows() == [], (
            "the refused delivery was remembered: a retry would be a duplicate"
        )


async def test_a_delivery_is_accepted_as_before_until_the_signal(_tape_backend) -> None:
    """The gate is the signal, nothing else: before it the same delivery is accepted."""
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(None, COPIES5)

        resp = await rig.send(
            body(code="K7D2QX", name="Go item", copies=1, target_id="go-1"),
            t=now_t(),
            delivery="go-1",
        )

        assert resp.status_code == 202, resp.text
