# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What a stop can know about a print it cuts off: did its send begin? (1.9.0 P4, #151)

``TapeSendState.entered`` is set when ``send`` is entered, before the first await, and cleared by
``mark_unsent`` at the start of the next print. The drivers hand the backend's answer to the queue
(``send_began``); a backend that cannot say counts as "began": when in doubt, it is unknown.
"""

from __future__ import annotations

import asyncio

import pytest
from app.printer_backends.tape_confirmation import TapeIppTransport, TapeSendState
from app.printer_models.pt import PTP750WDriver
from app.printer_models.ql import QL820NWBDriver
from app.services.tape_registry import TapeRegistry

BOUND_S = 10.0


def _entered(state: TapeSendState) -> bool:
    """Read through a call: the type checker would otherwise narrow the attribute for good."""
    return state.entered


async def test_the_send_state_is_entered_before_the_raw_send_returns() -> None:
    state = TapeSendState("192.0.2.40", TapeIppTransport("x"))
    state._probed = False  # no IPP probe: the raw send
    sending, release = asyncio.Event(), asyncio.Event()

    async def raw() -> None:
        sending.set()
        await release.wait()

    assert _entered(state) is False
    task = asyncio.create_task(state.send(b"data", 1, raw))
    await asyncio.wait_for(sending.wait(), BOUND_S)

    assert _entered(state) is True  # the bytes may be on the wire: a cut from here is unknown
    release.set()
    await asyncio.wait_for(task, BOUND_S)
    assert _entered(state) is True


async def test_a_new_print_starts_unsent() -> None:
    state = TapeSendState("192.0.2.41", TapeIppTransport("x"))
    state._probed = False

    async def raw() -> None:
        return None

    await state.send(b"data", 1, raw)
    assert state.entered is True

    state.mark_unsent()

    assert state.entered is False


async def test_the_ptouch_backend_says_its_send_began_only_from_the_send(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.printer_backends.ptouch_backend import PTouchBackend
    from app.printer_backends.snmp_helper import PreflightStatus
    from app.printer_models.registry import ModelRegistry
    from app.services.status_block import MediaType
    from PIL import Image

    ModelRegistry.ensure_discovered()  # the drivers, loaded as the app's lifespan loads them
    reading, release = asyncio.Event(), asyncio.Event()

    async def blocked_preflight(*_a: object, **_k: object) -> PreflightStatus:
        reading.set()
        await release.wait()
        return PreflightStatus(hr_printer_status="idle", loaded_tape_mm=12)

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend._ptouch_print_multi", lambda *_a, **_k: None
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    backend.preflight_check = blocked_preflight  # type: ignore[method-assign]
    backend.send_state._probed = False  # no IPP probe: the raw send
    spec = TapeRegistry.lookup_pt(12, MediaType.LAMINATED)

    first = asyncio.create_task(backend.print_images([Image.new("1", (40, 20))], spec))
    await asyncio.wait_for(reading.wait(), BOUND_S)
    assert backend.send_began() is False  # still reading the printer's status
    release.set()
    await asyncio.wait_for(first, BOUND_S)
    assert backend.send_began() is True

    reading.clear()
    release.clear()
    second = asyncio.create_task(backend.print_images([Image.new("1", (40, 20))], spec))
    await asyncio.wait_for(reading.wait(), BOUND_S)
    assert backend.send_began() is False, "the flag of the print before was not reset"
    release.set()
    await asyncio.wait_for(second, BOUND_S)


@pytest.mark.parametrize("driver", [QL820NWBDriver, PTP750WDriver])
@pytest.mark.parametrize("answer", [True, False])
def test_the_queue_printer_hands_on_what_its_backend_says(driver: type, answer: bool) -> None:
    """The queue's printer is the driver's adapter (``make_queue_printer``), not the driver."""

    class Backend:
        def send_began(self) -> bool:
            return answer

    printer = driver(backend=Backend()).make_queue_printer(TapeRegistry())

    assert printer.send_began() is answer


@pytest.mark.parametrize("driver", [QL820NWBDriver, PTP750WDriver])
def test_a_backend_that_cannot_say_counts_as_begun(driver: type) -> None:
    class Silent:
        """The mock backend: no send state, nothing to ask."""

    printer = driver(backend=Silent()).make_queue_printer(TapeRegistry())

    assert printer.send_began() is True
