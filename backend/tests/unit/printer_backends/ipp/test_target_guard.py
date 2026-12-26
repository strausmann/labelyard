# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The address rule of the hub's IPP client (#353): no loopback, link-local, multicast or
unspecified target, judged on the resolved address that is then connected to.

Addresses are from the documentation ranges, host names are ``*.example.invalid``; no test
opens a socket: the inner transport records what would be connected to.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import httpx
import pytest
from app.printer_backends.ipp.client import IppClient
from app.printer_backends.ipp.errors import (
    IppBadResponseError,
    IppForbiddenTargetError,
    IppUnreachableError,
)
from app.printer_backends.ipp.transport import GuardedTransport


class _Inner(httpx.AsyncBaseTransport):
    """Records every request; answers 302 to a loopback address unless told to fail."""

    def __init__(self, unreachable: Sequence[str] = ()) -> None:
        self.seen: list[tuple[str, str, object]] = []
        self.unreachable = set(unreachable)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(
            (request.url.host, request.headers["host"], request.extensions.get("sni_hostname"))
        )
        if request.url.host in self.unreachable:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(302, headers={"location": "http://127.0.0.1:631/x"})


class _Resolver:
    """Answers per call from a list; the last answer repeats."""

    def __init__(self, *answers: list[str]) -> None:
        self.answers = list(answers)
        self.calls: list[str] = []

    async def __call__(self, host: str) -> list[str]:
        self.calls.append(host)
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def _client(uri: str, inner: _Inner, resolver: _Resolver) -> IppClient:
    return IppClient(uri, transport=GuardedTransport(inner=inner, resolver=resolver))


async def _ask(client: IppClient) -> None:
    async with client:
        await client.get_printer_attributes(["printer-state"])


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "127.200.3.4",
        "[::1]",
        "169.254.10.20",
        "[fe80::1]",
        "[fe80::1%25eth0]",
        "224.0.0.251",
        "[ff02::fb]",
        "0.0.0.0",
        "0.1.2.3",
        "[::]",
        "[::ffff:127.0.0.1]",
        "[::ffff:169.254.169.254]",
        "[::127.0.0.1]",
        "[64:ff9b::7f00:1]",
        "[2002:7f00:1::1]",
    ],
)
async def test_a_forbidden_address_literal_is_never_connected_to(host: str) -> None:
    inner = _Inner()
    with pytest.raises(IppForbiddenTargetError):
        await _ask(_client(f"ipp://{host}/ipp/print", inner, _Resolver(["192.0.2.9"])))
    assert inner.seen == []


@pytest.mark.parametrize("host", ["127.1", "2130706433", "0x7f000001", "017700000001"])
async def test_odd_ipv4_spellings_are_judged_by_the_address_they_resolve_to(host: str) -> None:
    """The system resolver reads these as 127.0.0.1; the rule sees its answer."""
    inner = _Inner()
    client = IppClient(f"ipp://{host}/ipp/print", transport=GuardedTransport(inner=inner))
    with pytest.raises(IppForbiddenTargetError):
        await _ask(client)
    assert inner.seen == []


@pytest.mark.parametrize(
    "answers",
    [["127.0.0.1"], ["::1"], ["fe80::5"], ["::ffff:127.0.0.1"], ["127.0.0.1", "169.254.1.1"]],
)
async def test_a_name_with_only_forbidden_answers_is_refused(answers: list[str]) -> None:
    inner = _Inner()
    with pytest.raises(IppForbiddenTargetError):
        await _ask(_client("ipp://evil.example.invalid/p", inner, _Resolver(answers)))
    assert inner.seen == []


@pytest.mark.parametrize(
    "answers",
    [
        ["fe80::21b:a9ff:fe01:203", "192.0.2.9"],
        ["127.0.0.1", "192.0.2.9"],
        ["192.0.2.9", "169.254.1.1"],
    ],
)
async def test_a_forbidden_answer_is_dropped_and_an_allowed_one_is_used(
    answers: list[str],
) -> None:
    inner = _Inner(unreachable=["192.0.2.9"])  # no falling back to a dropped answer
    with pytest.raises(IppUnreachableError):
        await _ask(_client("ipp://printer.example.invalid/p", inner, _Resolver(answers)))
    assert [seen[0] for seen in inner.seen] == ["192.0.2.9"]


async def test_a_rebinding_answer_never_reaches_a_forbidden_address() -> None:
    inner = _Inner()
    resolver = _Resolver(["192.0.2.9"], ["127.0.0.1", "192.0.2.10"])
    async with _client("ipp://printer.example.invalid/p", inner, resolver) as client:
        for _ in range(2):
            with pytest.raises(IppBadResponseError):
                await client.get_printer_attributes(["printer-state"])
    assert [seen[0] for seen in inner.seen] == ["192.0.2.9", "192.0.2.10"]


@pytest.mark.parametrize("answer", ["192.168.1.40", "10.1.2.3", "172.18.0.7", "fd00::7"])
async def test_a_private_lan_address_is_connected_to_with_the_name_kept(answer: str) -> None:
    inner = _Inner()
    with pytest.raises(IppBadResponseError):  # the fake answers 302: it was reached
        await _ask(_client("ipps://printer.example.invalid/p", inner, _Resolver([answer])))
    assert inner.seen == [(answer, "printer.example.invalid:631", "printer.example.invalid")]


async def test_the_judged_address_is_the_connected_one_on_every_request() -> None:
    """Rebinding: the name is resolved once per request and only that answer is used."""
    inner = _Inner()
    resolver = _Resolver(["192.0.2.9"], ["127.0.0.1"])
    client = _client("ipp://printer.example.invalid/p", inner, resolver)
    async with client:
        with pytest.raises(IppBadResponseError):
            await client.get_printer_attributes(["printer-state"])
        with pytest.raises(IppForbiddenTargetError):
            await client.get_printer_attributes(["printer-state"])
    assert [seen[0] for seen in inner.seen] == ["192.0.2.9"]
    assert resolver.calls == ["printer.example.invalid"] * 2


async def test_a_redirect_is_not_followed() -> None:
    inner = _Inner()
    with pytest.raises(IppBadResponseError, match="http_status_302"):
        await _ask(_client("http://192.0.2.9/p", inner, _Resolver(["192.0.2.9"])))
    assert len(inner.seen) == 1


async def test_the_next_judged_address_is_tried_when_one_refuses_the_connection() -> None:
    inner = _Inner(unreachable=["2001:db8::9"])
    resolver = _Resolver(["2001:db8::9", "192.0.2.9"])
    with pytest.raises(IppBadResponseError):
        await _ask(_client("ipp://printer.example.invalid/p", inner, resolver))
    assert [seen[0] for seen in inner.seen] == ["2001:db8::9", "192.0.2.9"]


async def test_no_reachable_address_is_unreachable() -> None:
    inner = _Inner(unreachable=["192.0.2.9"])
    with pytest.raises(IppUnreachableError):
        await _ask(_client("ipp://192.0.2.9/p", inner, _Resolver(["192.0.2.9"])))


class _Silent(httpx.AsyncBaseTransport):
    """No address answers: each attempt takes the whole connect timeout it was given."""

    def __init__(self) -> None:
        self.given: list[float] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        connect = request.extensions["timeout"]["connect"]
        self.given.append(connect)
        await asyncio.sleep(connect)
        raise httpx.ConnectTimeout("no answer", request=request)


async def test_several_dead_addresses_share_one_connect_budget() -> None:
    """Nothing was sent, so the answer is "unreachable", not "may have reached the printer"."""
    inner = _Silent()
    client = IppClient(
        "ipp://printer.example.invalid/p",
        query_timeout_s=1.0,
        transport=GuardedTransport(
            inner=inner, resolver=_Resolver(["192.0.2.9", "192.0.2.10", "192.0.2.11"])
        ),
    )
    with pytest.raises(IppUnreachableError):
        await _ask(client)
    assert len(inner.given) == 3  # every address is still tried
    assert sum(inner.given) <= 0.45  # CONNECT_SHARE of the timeout, over all of them


@pytest.mark.parametrize("error", [OSError("no such host"), UnicodeError("label too long")])
async def test_a_failed_lookup_is_unreachable(error: Exception) -> None:
    async def resolver(host: str) -> list[str]:
        raise error

    client = IppClient(
        "ipp://gone.example.invalid/p", transport=GuardedTransport(resolver=resolver)
    )
    with pytest.raises(IppUnreachableError) as caught:
        await _ask(client)
    assert not isinstance(caught.value, IppForbiddenTargetError)


async def test_a_name_without_an_answer_is_unreachable() -> None:
    with pytest.raises(IppUnreachableError):
        await _ask(_client("ipp://empty.example.invalid/p", _Inner(), _Resolver([])))


async def test_a_slow_lookup_counts_as_nothing_sent() -> None:
    """The queue must not read a slow DNS server as "the job may have arrived"."""

    async def resolver(host: str) -> list[str]:
        await asyncio.sleep(5)
        return ["192.0.2.9"]

    client = IppClient(
        "ipp://slow.example.invalid/p",
        query_timeout_s=0.2,
        transport=GuardedTransport(resolver=resolver),
    )
    with pytest.raises(IppUnreachableError):
        await _ask(client)


@pytest.mark.parametrize("tls_verify", [True, False])
async def test_the_production_client_is_guarded(tls_verify: bool) -> None:
    client = IppClient("ipp://127.0.0.1/p", tls_verify=tls_verify)
    with pytest.raises(IppForbiddenTargetError):
        await _ask(client)
