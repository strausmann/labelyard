# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A Kept label without a web address, per medium (1.9.0 P5b, #551, ADR 0090).

The web address is needed only where the variant that prints carries it: the bare short code on
9 and 6 mm tape and the text-only 3.5 mm tape print without one. The webhook reads the loaded
tape while it prepares and answers before it reserves; a tape it cannot read leaves the decision
to the deferred job. A sheet asks the variant of its cell. Every host, code and name is invented.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from app.printer_backends.exceptions import PrinterOfflineError
from app.printer_backends.mock_backend import MockPrinterBackend
from app.schemas.content_type import ContentType
from app.services.layout_engine import LayoutEngine
from app.services.print_service import PrintService

from tests.helpers.kept_rig import (
    _page_polls_at_once,
    _tape_backend,
    frozen_cap,
    kept_rig,
)
from tests.integration.api.test_kept_label_webhook_routing import (
    WEB_SETTING,
    body,
    calls,
    code_of,
    items,
    jobs,
    kept_rows,
    now_t,
    outcome,
    print_now,
    rig_with_web,
    set_rules,
    until,
)

pytestmark = pytest.mark.asyncio

__all__ = ["_page_polls_at_once", "_tape_backend", "frozen_cap"]


NO_LAYOUT = {"target": "inbox"}
"""A default without a layout: a decision that names none prints in the kind's own style."""


def _print_kept(printer: str = "tape-1", **over: Any) -> dict[str, Any]:
    """A print-now decision that names no layout: the kind's own style prints the Kept label."""
    return print_now(printer, **{"layout": None, **over})


# --- loaded_tape_mm ------------------------------------------------------------------------------


def _service(backend: Any, *, enabled: bool = True) -> PrintService:
    return PrintService(
        printer_id=uuid4(),
        printer_enabled=enabled,
        backend=backend,
        queue=None,
        store=None,
        engine=LayoutEngine(),
    )


class _Status:
    def __init__(self, loaded: int | None, media_raw: str | None = None) -> None:
        self.loaded_tape_mm = loaded
        self.media_raw = media_raw


class _Backend:
    def __init__(self, *, status: Any = None, error: Exception | None = None) -> None:
        self._status, self._error = status, error

    async def preflight_check(self) -> Any:
        if self._error is not None:
            raise self._error
        return self._status


async def test_loaded_tape_mm_returns_the_loaded_width() -> None:
    assert await _service(MockPrinterBackend(loaded_tape_mm=9)).loaded_tape_mm() == 9


async def test_loaded_tape_mm_returns_none_when_the_printer_is_offline() -> None:
    assert await _service(MockPrinterBackend(offline=True)).loaded_tape_mm() is None


async def test_loaded_tape_mm_returns_none_when_the_printer_is_disabled() -> None:
    assert await _service(MockPrinterBackend(), enabled=False).loaded_tape_mm() is None


async def test_loaded_tape_mm_returns_none_when_the_status_cannot_be_read() -> None:
    backend = _Backend(error=PrinterOfflineError("snmp did not answer"))
    assert await _service(backend).loaded_tape_mm() is None


async def test_loaded_tape_mm_returns_none_when_no_tape_is_loaded() -> None:
    assert await _service(_Backend(status=_Status(None))).loaded_tape_mm() is None


async def test_loaded_tape_mm_returns_none_for_a_die_cut_roll() -> None:
    backend = _Backend(status=_Status(62, "62mm x 100mm"))
    assert await _service(backend).loaded_tape_mm() is None


# --- the webhook ---------------------------------------------------------------------------------


async def test_9_mm_tape_prints_without_a_web_address(_tape_backend: MockPrinterBackend) -> None:
    _tape_backend._loaded_tape_mm = 9
    async with kept_rig(_tape_backend) as rig:  # no web address
        await set_rules(NO_LAYOUT, [([], outcome(_print_kept()))])
        resp = await rig.send(body(), t=now_t(), delivery="d-9mm")
        assert resp.status_code == 202, resp.text
        assert len(await jobs()) == 1
        await until(lambda: _printed(_tape_backend))
    assert len(_tape_backend.printed_images) == 1


async def _printed(backend: MockPrinterBackend) -> bool:
    return len(backend.printed_images) >= 1


async def test_the_webhook_accepts_on_9_mm_without_an_address(
    _tape_backend: MockPrinterBackend,
) -> None:
    _tape_backend._loaded_tape_mm = 9
    async with kept_rig(_tape_backend) as rig:
        await set_rules(NO_LAYOUT, [([], outcome(_print_kept()))])
        resp = await rig.send(body("container", code="B7D2QX"), t=now_t(), delivery="d-box")
    assert resp.status_code == 202, resp.text
    assert (await calls())[-1].outcome != "rejected"


async def test_12_mm_tape_without_a_web_address_answers_422_web_address_required(
    _tape_backend: MockPrinterBackend,
) -> None:
    _tape_backend._loaded_tape_mm = 12
    async with kept_rig(_tape_backend) as rig:
        await set_rules(NO_LAYOUT, [([], outcome(_print_kept()))])
        resp = await rig.send(body(), t=now_t(), delivery="d-12mm")
    assert resp.status_code == 422, resp.text
    assert code_of(resp) == "web_address_required"


async def test_the_webhook_answers_422_before_it_reserves_when_the_loaded_tape_needs_the_address(
    _tape_backend: MockPrinterBackend,
) -> None:
    _tape_backend._loaded_tape_mm = 24
    async with kept_rig(_tape_backend) as rig:
        await set_rules(NO_LAYOUT, [([], outcome(_print_kept()))])
        resp = await rig.send(body(), t=now_t(), delivery="d-24mm")
        assert resp.status_code == 422, resp.text
        assert code_of(resp) == "web_address_required"
        # nothing was reserved or stored: no state row, no alias, no job, no inbox line
        assert await kept_rows() == []
        assert await jobs() == [] and await items() == []
        assert (await calls())[-1].reason == "web_address_required"


async def test_the_webhook_with_a_web_address_prints_on_12_mm(
    _tape_backend: MockPrinterBackend,
) -> None:
    _tape_backend._loaded_tape_mm = 12
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(NO_LAYOUT, [([], outcome(_print_kept()))])
        resp = await rig.send(body(), t=now_t(), delivery="d-web")
    assert resp.status_code == 202, resp.text
    assert WEB_SETTING  # the address is set: nothing to refuse


async def _failed_with(rig: Any, job_id: str) -> Any:
    from tests.helpers.kept_rig import _job

    async def failed() -> bool:
        return (await _job(job_id)).state == "failed"

    await until(failed)
    return await _job(job_id)


async def test_the_webhook_then_accepts_and_the_deferred_job_decides(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tape that cannot be read when the delivery arrives skips the check; the deferred job
    then reads it (9 mm: the bare code) and prints without an address."""

    async def unreadable(_self: PrintService) -> None:
        return None

    monkeypatch.setattr(PrintService, "loaded_tape_mm", unreadable)
    _tape_backend._loaded_tape_mm = 9
    async with kept_rig(_tape_backend) as rig:
        await set_rules(NO_LAYOUT, [([], outcome(_print_kept()))])
        resp = await rig.send(body(), t=now_t(), delivery="d-unreadable")
        assert resp.status_code == 202, resp.text
        await until(lambda: _printed(_tape_backend))


async def test_a_tape_change_after_accepting_fails_the_deferred_job_with_web_address_required(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """9 mm tape when the delivery arrives, 12 mm when the job completes: the variant that then
    prints carries the address and there is none. The job fails with the fixed sentence."""

    async def nine_then_change(_self: PrintService) -> int:
        _tape_backend._loaded_tape_mm = 12  # the operator swaps the tape right after the read
        return 9

    monkeypatch.setattr(PrintService, "loaded_tape_mm", nine_then_change)
    _tape_backend._loaded_tape_mm = 9
    async with kept_rig(_tape_backend) as rig:
        await set_rules(NO_LAYOUT, [([], outcome(_print_kept()))])
        resp = await rig.send(body(), t=now_t(), delivery="d-change")
        assert resp.status_code == 202, resp.text
        row = await _failed_with(rig, resp.json()["job_ids"][0])
    assert row.error == "web_address_required: A web address is required for this label."
    assert _tape_backend.printed_images == []


# --- the print service, per tape (the lookup path of a print) -------------------------------


class _Lookups:
    """A lookup that answers one Kept label with the given facts and no web address."""

    def __init__(self, facts: Any) -> None:
        self._facts = facts

    async def lookup(self, _app: str, _identifier: str) -> Any:
        from app.schemas.label_data import LabelData

        return LabelData(source_app="kept", kept=self._facts, qr_payload=None)


def _print_service(tape_mm: int, facts: Any) -> PrintService:
    from unittest.mock import AsyncMock, MagicMock

    queue = MagicMock()
    queue.submit_with_id = AsyncMock()
    queue.check_label_lengths = MagicMock()
    return PrintService(
        printer_id=uuid4(),
        backend=MockPrinterBackend(loaded_tape_mm=tape_mm),
        queue=queue,
        store=MagicMock(save_queued=AsyncMock()),
        engine=LayoutEngine(),
        lookup_service=_Lookups(facts),
    )


def _request() -> Any:
    from app.schemas.print_request import PrintLookupRequest, PrintRequest

    return PrintRequest(
        content_type=ContentType.KEPT_LABEL,
        lookup=PrintLookupRequest(app="kept", identifier="K7D2QX"),
    )


def _classic() -> Any:
    from app.schemas.kept_style import KeptStyle
    from app.schemas.label_data import ClassicLayout, KeptFacts

    return KeptFacts(
        kind="thing",
        code="K7D2QX",
        name="Cordless drill",
        place_path=("Basement", "Shelf 2"),
        style=KeptStyle.CLASSIC,
        orientation=None,
        classic=ClassicLayout(content_type="qr_three_lines"),
    )


@pytest.mark.parametrize("tape_mm", [102, 62, 24, 18, 12])
async def test_classic_on_ql_102_and_on_a_p_touch_tape_without_a_web_address_answers_web_address_required(  # noqa: E501
    tape_mm: int,
) -> None:
    from app.services.errors import WebAddressRequiredError

    service = _print_service(tape_mm, _classic())
    with pytest.raises(WebAddressRequiredError):
        await service.submit_print_job(_request())
    service._queue.submit_with_id.assert_not_called()


@pytest.mark.parametrize("tape_mm", [9, 6])
async def test_classic_on_9_and_6_mm_tape_prints_without_a_web_address(tape_mm: int) -> None:
    """The fallback is the Kept style, whose variant carries the bare code."""
    service = _print_service(tape_mm, _classic())
    await service.submit_print_job(_request())
    assert service._store.save_queued.await_count == 1


async def test_classic_on_12_mm_tape_never_uses_the_bare_code_in_a_print() -> None:
    """12 mm keeps the address: with none, the print is refused, not drawn with the bare code."""
    from app.services.errors import WebAddressRequiredError

    service = _print_service(12, _classic())
    with pytest.raises(WebAddressRequiredError):
        await service.submit_print_job(_request())
    assert service._store.save_queued.await_count == 0


# --- the early read does not hold the admission slot (whole-branch review I3) ------------


async def test_a_silent_printer_neither_holds_the_admission_slot_nor_is_read_per_decision(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No web address, a printer that does not answer its status query, a rule with two tape
    decisions, three deliveries at once. The address check is an early hint (a tape that cannot
    be read leaves the decision to the deferred job, ADR 0090), so it may not keep the one
    admission place while the printer is silent: every delivery answers 202 while the status
    query is still unanswered, none gets a 429 that the tape read caused, the silent printer is
    asked once and not again by the next deliveries or the second decision, and the jobs still
    fail ``web_address_required`` on the 12 mm tape they then find.

    There is no wall-clock bound on purpose: the status query is gated until the end of the
    test, so a delivery that waited for it could never answer (a hang the 30 s guard catches,
    or a 429 for the deliveries queued behind it). How fast a loaded runner works is no part of
    the claim."""
    import asyncio

    from tests.helpers.kept_rig import _job, gate_preflight

    _tape_backend._loaded_tape_mm = 12
    release = gate_preflight(_tape_backend)
    early_reads = 0
    real = PrintService.loaded_tape_mm

    async def counted(self: PrintService) -> int | None:
        nonlocal early_reads
        early_reads += 1
        return await real(self)

    monkeypatch.setattr(PrintService, "loaded_tape_mm", counted)

    async def send(i: int) -> Any:
        return await rig.send(
            body(code=f"K7D{i}2Q", name=f"Silent {i}"),
            t=now_t(),
            delivery=f"silent-{i}",
        )

    async with kept_rig(_tape_backend) as rig:  # no web address
        try:
            await set_rules(NO_LAYOUT, [([], outcome(_print_kept(), _print_kept()))])
            async with asyncio.timeout(30):  # a hang guard, not a speed claim
                answers = await asyncio.gather(*(send(i) for i in range(1, 4)))
            assert [a.status_code for a in answers] == [202, 202, 202], [a.text for a in answers]
            assert not release.is_set()  # they answered with the status query still unanswered
            # one read in all: the first delivery's read ran out of time and the printer is
            # remembered as silent, so neither the next deliveries nor the second decision ask
            assert early_reads == 1
            job_ids = [j for a in answers for j in a.json()["job_ids"]]
            assert len(job_ids) == 6
        finally:
            release.set()

        async def all_failed() -> bool:
            return [(await _job(j)).state for j in job_ids] == ["failed"] * len(job_ids)

        await until(all_failed, timeout=30.0)
        errors = [(await _job(j)).error or "" for j in job_ids]
    assert all("web_address_required" in e for e in errors), errors
