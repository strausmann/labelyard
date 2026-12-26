# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A tape printer's host is judged at every connection, not only when it is saved (#353).

The name is resolved once per operation; the connection goes to the judged address. Loopback is
allowed for tape printers: a host-networked hub reaches a USB bridge on its own machine that way.
"""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import urlparse

import pytest
from app import net_guard
from app.models.tape import TapeSpec
from app.printer_backends import snmp_helper, status_query, target
from app.printer_backends.brother_ql_backend import BrotherQLBackend
from app.printer_backends.exceptions import (
    PrinterOfflineError,
    PrinterTargetRefusedError,
    SnmpDiscoveryError,
    SnmpQueryError,
)
from app.printer_backends.ptouch_backend import PTouchBackend
from app.services.status_block import MediaType
from PIL import Image
from pysnmp.hlapi.v3arch import asyncio as snmp_api

pytestmark = pytest.mark.asyncio

NAME = "printer.example.invalid"
FORBIDDEN = [
    ["169.254.169.254"],
    ["224.0.0.1"],
    ["0.0.0.0"],
    ["fe80::1"],
    ["ff02::1"],
    ["::ffff:169.254.169.254"],
    ["169.254.1.1", "fe80::1"],  # no allowed answer is left
]


def _answers(monkeypatch: pytest.MonkeyPatch, *answers: list[str]) -> list[str]:
    """Answer each lookup in turn (the last one repeats); returns the names asked for."""
    queue = list(answers)
    asked: list[str] = []

    async def resolver(host: str) -> list[str]:
        asked.append(host)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    monkeypatch.setattr(net_guard, "system_resolver", resolver)
    return asked


@pytest.mark.parametrize("answer", FORBIDDEN)
async def test_a_forbidden_answer_is_refused(
    monkeypatch: pytest.MonkeyPatch, answer: list[str]
) -> None:
    _answers(monkeypatch, answer)
    with pytest.raises(PrinterTargetRefusedError) as caught:
        await target.resolve_printer_host(NAME)
    assert caught.value.nothing_sent is True
    assert NAME not in str(caught.value)


@pytest.mark.parametrize("literal", ["169.254.1.1", "0.0.0.0", "::ffff:224.0.0.1", "[fe80::1]"])
async def test_a_forbidden_literal_is_refused(literal: str) -> None:
    with pytest.raises(PrinterTargetRefusedError):
        await target.resolve_printer_host(literal)


@pytest.mark.parametrize(
    ("answer", "judged"),
    [
        (["192.0.2.10"], "192.0.2.10"),
        (["127.0.0.1"], "127.0.0.1"),  # a bridge on the hub's own machine
        (["2001:db8::5", "192.0.2.11"], "192.0.2.11"),  # IPv4 first: the raster drivers use it
        (["::ffff:192.0.2.12"], "192.0.2.12"),
        (["2001:db8::5"], "2001:db8::5"),
        # A forbidden answer is dropped, an allowed one is used (mDNS or a router can give both).
        (["fe80::21b:a9ff:fe01:203", "192.0.2.13"], "192.0.2.13"),
        (["169.254.169.254", "192.0.2.14"], "192.0.2.14"),
        (["fe80::1", "2001:db8::6"], "2001:db8::6"),
        (["0.0.0.0", "224.0.0.1", "192.0.2.15"], "192.0.2.15"),
    ],
)
async def test_an_allowed_name_gives_the_judged_address(
    monkeypatch: pytest.MonkeyPatch, answer: list[str], judged: str
) -> None:
    _answers(monkeypatch, answer)
    assert await target.resolve_printer_host(NAME) == judged


async def test_nothing_is_cached_between_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _answers(monkeypatch, ["192.0.2.10"], ["192.0.2.20"])
    assert await target.resolve_printer_host(NAME) == "192.0.2.10"
    assert await target.resolve_printer_host(NAME) == "192.0.2.20"
    assert asked == [NAME, NAME]


async def test_a_slow_resolver_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    async def never(host: str) -> list[str]:
        await asyncio.sleep(30)
        return []

    monkeypatch.setattr(net_guard, "system_resolver", never)
    with pytest.raises(TimeoutError):
        await target.resolve_printer_host(NAME, timeout_s=0.01)


async def test_no_answer_and_bad_names_are_lookup_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    _answers(monkeypatch, [])
    with pytest.raises(OSError):
        await target.resolve_printer_host(NAME)

    async def broken(host: str) -> list[str]:
        raise UnicodeError("label too long")

    monkeypatch.setattr(net_guard, "system_resolver", broken)
    with pytest.raises(OSError):
        await target.resolve_printer_host(NAME)


async def test_the_status_query_connects_to_the_judged_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answers(monkeypatch, ["192.0.2.30"])
    seen: list[tuple[str, int]] = []

    async def open_connection(host: str, port: int) -> Any:
        seen.append((host, port))
        raise OSError("closed")

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    with pytest.raises(PrinterOfflineError):
        await status_query.query_status_over_socket(NAME)
    assert seen == [("192.0.2.30", 9100)]


async def test_a_name_that_moves_to_a_forbidden_address_is_not_connected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answers(monkeypatch, ["192.0.2.30"], ["169.254.0.9"])
    seen: list[str] = []

    async def open_connection(host: str, port: int) -> Any:
        seen.append(host)
        raise OSError("closed")

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    with pytest.raises(PrinterOfflineError):
        await status_query.query_status_over_socket(NAME)
    with pytest.raises(PrinterTargetRefusedError):
        await status_query.query_status_over_socket(NAME)
    assert seen == ["192.0.2.30"]


async def test_a_rebinding_answer_never_reaches_a_forbidden_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answers(monkeypatch, ["192.0.2.30"], ["169.254.0.9", "192.0.2.31"])
    seen: list[str] = []

    async def open_connection(host: str, port: int) -> Any:
        seen.append(host)
        raise OSError("closed")

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    for _ in range(2):
        with pytest.raises(PrinterOfflineError):
            await status_query.query_status_over_socket(NAME)
    assert seen == ["192.0.2.30", "192.0.2.31"]


async def test_a_failed_lookup_of_the_status_query_is_offline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answers(monkeypatch, [])
    with pytest.raises(PrinterOfflineError):
        await status_query.query_status_over_socket(NAME)


def _record_snmp(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []

    async def create(address: tuple[str, int], **_: Any) -> object:
        seen.append(address[0])
        return object()

    async def get_cmd(*_: Any) -> Any:
        return "timeout", 0, 0, []

    monkeypatch.setattr(snmp_api.UdpTransportTarget, "create", create)
    monkeypatch.setattr(snmp_helper, "get_cmd", get_cmd)
    return seen


async def test_snmp_reads_go_to_the_judged_address(monkeypatch: pytest.MonkeyPatch) -> None:
    _answers(monkeypatch, ["192.0.2.40"])
    seen = _record_snmp(monkeypatch)
    with pytest.raises(SnmpQueryError):
        await snmp_helper.query_preflight(NAME)
    with pytest.raises(SnmpQueryError):
        await snmp_helper.query_loaded_tape_mm(NAME)
    with pytest.raises(SnmpDiscoveryError):
        await snmp_helper.query_model_pjl(NAME)
    await snmp_helper.query_identity(NAME)
    assert seen == ["192.0.2.40"] * 4


async def test_snmp_reads_are_refused_without_a_packet(monkeypatch: pytest.MonkeyPatch) -> None:
    _answers(monkeypatch, ["169.254.169.254"])
    seen = _record_snmp(monkeypatch)
    for read in (
        snmp_helper.query_preflight,
        snmp_helper.query_loaded_tape_mm,
        snmp_helper.query_model_pjl,
    ):
        with pytest.raises(PrinterTargetRefusedError):
            await read(NAME)
    assert (await snmp_helper.query_identity(NAME)).serial is None
    assert seen == []


async def test_a_failed_lookup_of_an_snmp_read_is_an_snmp_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answers(monkeypatch, [])
    with pytest.raises(SnmpQueryError):
        await snmp_helper.query_preflight(NAME)
    with pytest.raises(SnmpDiscoveryError):
        await snmp_helper.query_model_pjl(NAME)


async def test_brother_ql_sends_to_the_judged_address(monkeypatch: pytest.MonkeyPatch) -> None:
    _answers(monkeypatch, ["192.0.2.50"], ["169.254.0.9"])
    sent: list[str] = []

    def send(data: bytes, identifier: str, **_: Any) -> dict[str, Any]:
        sent.append(identifier)
        return {"outcome": "sent"}

    monkeypatch.setattr("app.printer_backends.brother_ql_backend._helpers_send", send)
    backend = BrotherQLBackend(host=NAME, port=9100, model_id="QL-820NWB")
    await backend._send_raw(b"x")
    with pytest.raises(PrinterTargetRefusedError):
        await backend._send_raw(b"x")
    assert sent == ["tcp://192.0.2.50:9100"]


async def test_brother_ql_brackets_an_ipv6_address(monkeypatch: pytest.MonkeyPatch) -> None:
    """brother_ql reads the identifier as a URL, where an IPv6 address needs brackets."""
    _answers(monkeypatch, ["2001:db8::50"])
    sent: list[str] = []

    def send(data: bytes, identifier: str, **_: Any) -> dict[str, Any]:
        sent.append(identifier)
        return {"outcome": "sent"}

    monkeypatch.setattr("app.printer_backends.brother_ql_backend._helpers_send", send)
    await BrotherQLBackend(host=NAME, port=9100, model_id="QL-820NWB")._send_raw(b"x")
    (identifier,) = sent
    assert identifier == "tcp://[2001:db8::50]:9100"
    parsed = urlparse(identifier)  # as brother_ql's network backend reads it
    assert (parsed.hostname, parsed.port) == ("2001:db8::50", 9100)


async def test_ptouch_prints_to_the_judged_address(monkeypatch: pytest.MonkeyPatch) -> None:
    _answers(monkeypatch, ["192.0.2.60"], ["169.254.0.9"])
    sent: list[str] = []

    def fake_print(host: str, *_: Any, **__: Any) -> None:
        sent.append(host)

    async def no_check(*_: Any) -> None:
        return None

    async def no_ipp() -> bool:
        return False

    monkeypatch.setattr("app.printer_backends.ptouch_backend._ptouch_print", fake_print)
    backend = PTouchBackend(host=NAME, port=9100, model_id="PT-P750W")
    monkeypatch.setattr(backend, "_check_before_send", no_check)
    monkeypatch.setattr(backend.send_state, "use_ipp", no_ipp)
    tape = TapeSpec(
        width_mm=24,
        media_type=MediaType.LAMINATED,
        print_area_pins=128,
        print_area_dots=128,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=1000,
        cutter_min_length_mm=24.5,
    )
    image = Image.new("1", (200, 128))

    await backend.print_image(image, tape)
    with pytest.raises(PrinterTargetRefusedError):
        await backend.print_image(image, tape)
    assert sent == ["192.0.2.60"]
