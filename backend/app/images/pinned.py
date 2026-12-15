# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Resolve a host once, judge the answers, and connect to the validated address only.

DNS rebinding works by answering a harmless address to the check and a different one to the
connection. Here the name is resolved exactly once per fetch, every answer is judged, and
the connection goes to the address that was judged (``PinnedTransport``); the host name stays
in the ``Host`` header and as the TLS server name, so virtual hosts and certificates work.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import ssl
from collections.abc import Awaitable, Callable, Sequence

import httpx

from app.images.errors import (
    ImageRefused,
    ImageRefusedReason,
    ImageUpstreamFailed,
    ImageUpstreamUnreachable,
)

Resolver = Callable[[str], Awaitable[Sequence[str]]]


async def system_resolver(host: str) -> list[str]:
    """Resolve ``host`` with the system resolver; a failed lookup is an upstream failure."""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        raise ImageUpstreamUnreachable from None
    except UnicodeError:
        raise ImageUpstreamFailed from None
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def _embedded_v4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 address carries (mapped, compatible or NAT64), if any."""
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    value = int(address)
    if value >> 32 == 0 and value > 1:  # ::a.b.c.d (IPv4-compatible); :: and ::1 stay IPv6
        return ipaddress.IPv4Address(value & 0xFFFFFFFF)
    if value >> 32 == 0x0064FF9B << 64:  # 64:ff9b::/96 (NAT64)
        return ipaddress.IPv4Address(value & 0xFFFFFFFF)
    return None


def parse_address(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The address ``text`` spells (zone id and brackets dropped), or ``None`` for a name."""
    try:
        return ipaddress.ip_address(text.strip("[]").split("%", 1)[0])
    except ValueError:
        return None


def is_forbidden_target(text: str) -> bool:
    """Loopback, link-local, unspecified or multicast, judged by the IPv4 inside an IPv6.

    Private ranges (10/8, 172.16/12, 192.168/16) stay allowed: the apps live on the LAN.
    A text that is no address at all is forbidden (fail closed).
    """
    parsed = parse_address(text)
    if parsed is None:
        return True
    if isinstance(parsed, ipaddress.IPv6Address):
        inner = _embedded_v4(parsed)
        if inner is not None:
            parsed = inner
    return (
        parsed.is_loopback or parsed.is_link_local or parsed.is_unspecified or parsed.is_multicast
    )


def is_loopback_target(text: str) -> bool:
    """Whether ``text`` is a loopback address (an IPv6 form judged by the IPv4 inside)."""
    parsed = parse_address(text)
    if parsed is None:
        return False
    if isinstance(parsed, ipaddress.IPv6Address):
        inner = _embedded_v4(parsed)
        if inner is not None:
            parsed = inner
    return parsed.is_loopback


def base_host_is_private(host: str) -> bool:
    """Whether the configured base address itself is a loopback-class target.

    A self-hosted app on the same machine is a legitimate setup; the rule is "no more than
    the admin configured". ``localhost`` and ``*.localhost`` name the loopback by definition.
    """
    lowered = host.rstrip(".").lower()
    if lowered == "localhost" or lowered.endswith(".localhost"):
        return True
    return parse_address(host) is not None and is_forbidden_target(host)


async def validated_address(host: str, *, base_host_is_private: bool, resolver: Resolver) -> str:
    """Resolve ``host`` once, judge every answer and return the one to connect to.

    One refused answer refuses the whole set (a name with a public and a private address is
    a rebinding setup). An address literal needs no resolver.
    """
    if parse_address(host) is not None:
        answers: Sequence[str] = [host.strip("[]")]
    else:
        answers = await resolver(host)
    if not answers:
        raise ImageUpstreamUnreachable
    if not base_host_is_private:
        if any(is_forbidden_target(a) for a in answers):
            raise ImageRefused(ImageRefusedReason.PRIVATE_ADDRESS)
    elif parse_address(host) is None and not all(is_loopback_target(a) for a in answers):
        # A loopback *name* (``localhost``, ``*.localhost``) is no licence for whatever DNS
        # answers: only an address literal in the configuration lifts the policy entirely.
        raise ImageRefused(ImageRefusedReason.PRIVATE_ADDRESS)
    return str(answers[0]).split("%", 1)[0]


class PinnedTransport(httpx.AsyncBaseTransport):
    """Send every request to one validated address, keeping the original name.

    The request URL is rewritten to the address just before it goes out; the ``Host``
    header (built from the original URL) is untouched and ``sni_hostname`` makes TLS use and
    verify the original name. A request for any other host is refused, not forwarded.
    """

    def __init__(
        self,
        address: str,
        *,
        host: str,
        inner: httpx.AsyncBaseTransport | None = None,
        verify: ssl.SSLContext | bool = True,
    ) -> None:
        self._address = address
        self._host = host
        self._inner: httpx.AsyncBaseTransport = (
            inner if inner is not None else httpx.AsyncHTTPTransport(verify=verify)
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != self._host:
            # An internal invariant, not a policy refusal: the redirect rule has already
            # turned every foreign hop into ``foreign_redirect`` before a request is built.
            raise ImageUpstreamFailed
        request.url = request.url.copy_with(host=self._address)
        request.extensions = {**request.extensions, "sni_hostname": self._host}
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()
