# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The address policy and the pinned transport (ADR 0078)."""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence

import httpx
import pytest
from app.images.errors import ImageRefused, ImageRefusedReason, ImageUpstreamFailed
from app.images.pinned import (
    PinnedTransport,
    base_host_is_private,
    validated_address,
)
from app.net_guard import is_forbidden_target, is_unroutable_target, routable_targets


class CountingResolver:
    """Answers the given lists in turn (the last one repeats) and counts the calls."""

    def __init__(self, *answers: Sequence[str]) -> None:
        self._answers = list(answers)
        self.calls = 0

    async def __call__(self, host: str) -> Sequence[str]:
        index = min(self.calls, len(self._answers) - 1)
        self.calls += 1
        return self._answers[index]


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "127.8.9.10",
        "::1",
        "::ffff:127.0.0.1",
        "::ffff:7f00:1",
        "169.254.169.254",
        "::ffff:169.254.169.254",
        "fe80::1",
        "fe80::1%eth0",
        "0.0.0.0",
        "::",
        "224.0.0.1",
        "ff02::1",
        "::127.0.0.1",
        "64:ff9b::7f00:1",
        "64:ff9b:1::7f00:1",  # the local-use NAT64 prefix (RFC 8215)
        "64:ff9b:1::a9fe:a9fe",
        "not-an-address",
    ],
)
def test_forbidden_targets(address: str) -> None:
    assert is_forbidden_target(address)


def _private(first: int, second: int, tail: int) -> str:
    """An RFC 1918 address built from its octets at runtime (no literal in the source)."""
    return str(ipaddress.IPv4Address((first << 24) | (second << 16) | tail))


@pytest.mark.parametrize(
    "address",
    [
        "203.0.113.5",
        _private(10, 1, 515),
        _private(172, 16, 9),
        _private(192, 168, 276),
        "2001:db8::5",
    ],
)
def test_lan_and_public_targets_are_allowed(address: str) -> None:
    # The apps live on the LAN: private ranges stay reachable, only loopback-class is refused.
    assert not is_forbidden_target(address)


def _local_nat64(v4: str) -> str:
    """``v4`` in the /96 form of the local-use NAT64 prefix (RFC 8215)."""
    prefix = int(ipaddress.IPv6Address("64:ff9b:1::"))
    return str(ipaddress.IPv6Address(prefix | int(ipaddress.IPv4Address(v4))))


@pytest.mark.parametrize("v4", [_private(10, 1, 515), _private(192, 168, 276), "8.8.8.8"])
def test_the_plain_local_nat64_form_is_judged_by_its_ipv4(v4: str) -> None:
    address = _local_nat64(v4)
    assert not is_forbidden_target(address)
    assert not is_unroutable_target(address)


@pytest.mark.parametrize("v4", ["127.0.0.1", "169.254.169.254"])
def test_the_plain_local_nat64_form_of_loopback_or_link_local_is_refused(v4: str) -> None:
    assert is_forbidden_target(_local_nat64(v4))


@pytest.mark.parametrize(
    "address",
    [
        # RFC 6052 layouts that carry 169.254.169.254 while the last 32 bits read as public.
        "64:ff9b:1:a9fe:a9:fe00:808:808",  # /48
        "64:ff9b:1:a9:fe:a9fe:808:808",  # /56
        "64:ff9b:1:0:a9:fea9:fe08:808",  # /64
        "64:ff9b:1:1::808:808",  # a /96 below the /48 that is not the plain one
    ],
)
def test_any_other_local_nat64_address_is_refused_for_every_caller(address: str) -> None:
    assert is_forbidden_target(address)
    assert is_unroutable_target(address)
    assert routable_targets([address]) == []


@pytest.mark.parametrize("v4", ["127.0.0.1", "169.254.169.254", "0.0.0.0", "224.0.0.1"])
def test_the_translated_form_of_a_forbidden_ipv4_is_refused(v4: str) -> None:
    """``::ffff:0:a.b.c.d`` (RFC 2765) reaches its IPv4 behind a translator."""
    assert is_forbidden_target(f"::ffff:0:{v4}")


@pytest.mark.parametrize("v4", [_private(10, 1, 515), _private(192, 168, 276), "8.8.8.8"])
def test_the_translated_form_is_judged_by_its_ipv4(v4: str) -> None:
    assert not is_forbidden_target(f"::ffff:0:{v4}")
    assert not is_unroutable_target(f"::ffff:0:{v4}")


def test_the_well_known_nat64_prefix_is_judged_by_its_ipv4_as_before() -> None:
    assert not is_forbidden_target("64:ff9b::808:808")
    assert is_forbidden_target("64:ff9b::a9fe:a9fe")


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", True),
        ("[::1]", True),
        ("localhost", True),
        ("snipe.localhost", True),
        ("snipe.example.invalid", False),
        (_private(10, 1, 515), False),
        ("203.0.113.5", False),
    ],
)
def test_base_host_is_private(host: str, expected: bool) -> None:
    assert base_host_is_private(host) is expected


async def test_validated_address_returns_the_first_answer_and_resolves_once() -> None:
    resolver = CountingResolver(["203.0.113.5", "203.0.113.6"])
    address = await validated_address(
        "snipe.example.invalid", base_host_is_private=False, resolver=resolver
    )
    assert address == "203.0.113.5"
    assert resolver.calls == 1


async def test_one_private_answer_refuses_the_whole_set() -> None:
    resolver = CountingResolver(["203.0.113.5", "127.0.0.1"])
    with pytest.raises(ImageRefused) as caught:
        await validated_address(
            "snipe.example.invalid", base_host_is_private=False, resolver=resolver
        )
    assert caught.value.reason is ImageRefusedReason.PRIVATE_ADDRESS


async def test_private_answers_pass_when_the_base_is_private() -> None:
    resolver = CountingResolver(["127.0.0.1"])
    assert (
        await validated_address("snipe.localhost", base_host_is_private=True, resolver=resolver)
        == "127.0.0.1"
    )


async def test_an_address_literal_needs_no_resolver() -> None:
    resolver = CountingResolver(["203.0.113.5"])
    assert await validated_address("[::1]", base_host_is_private=True, resolver=resolver) == "::1"
    assert resolver.calls == 0


async def test_empty_answer_is_an_upstream_failure_not_a_refusal() -> None:
    with pytest.raises(ImageUpstreamFailed):
        await validated_address(
            "snipe.example.invalid", base_host_is_private=False, resolver=CountingResolver([])
        )


class _Recorder(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        return httpx.Response(200, content=b"ok")


async def test_pinned_transport_connects_to_the_address_and_keeps_name_and_sni() -> None:
    recorder = _Recorder()
    transport = PinnedTransport("203.0.113.5", host="snipe.example.invalid", inner=recorder)
    async with httpx.AsyncClient(transport=transport) as client:
        await client.get("https://snipe.example.invalid:8443/uploads/a.jpg")
    (request,) = recorder.seen
    assert request.url.host == "203.0.113.5"
    assert request.url.port == 8443
    assert request.url.path == "/uploads/a.jpg"
    assert request.headers["host"] == "snipe.example.invalid:8443"
    assert request.extensions["sni_hostname"] == "snipe.example.invalid"


async def test_pinned_transport_refuses_any_other_host() -> None:
    recorder = _Recorder()
    transport = PinnedTransport("203.0.113.5", host="snipe.example.invalid", inner=recorder)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ImageUpstreamFailed):
            await client.get("https://other.example.invalid/x.jpg")
    assert recorder.seen == []
