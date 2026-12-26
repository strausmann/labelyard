# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one rule for which addresses the hub may contact (#353, #232; ADR 0078 for images).

Refused: loopback, link-local, multicast and unspecified (including ``0.0.0.0/8``), judged
by the IPv4 address an IPv6 form carries. Private LAN ranges stay allowed: the printers and
apps live there. The rule judges *addresses*; a caller resolves a name once and connects to
what it judged, so a second DNS answer is never used.

In the local-use NAT64 prefix ``64:ff9b:1::/48`` only ``64:ff9b:1::a.b.c.d`` is judged by its
IPv4 and every other address is refused: an operator may lay the IPv4 out in several ways there
(RFC 6052), so the address does not tell which one it reaches.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Sequence

Address = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str], Awaitable[Sequence[str]]]

_THIS_NETWORK = ipaddress.IPv4Network("0.0.0.0/8")
_LOCAL_NAT64 = ipaddress.IPv6Network("64:ff9b:1::/48")  # RFC 8215


async def system_resolver(host: str) -> list[str]:
    """Every address the system resolver gives for ``host`` (``OSError`` when it fails)."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def parse_address(text: str) -> Address | None:
    """The address ``text`` spells (zone id and brackets dropped), or ``None`` for a name."""
    try:
        return ipaddress.ip_address(text.strip("[]").split("%", 1)[0])
    except ValueError:
        return None


def _embedded_v4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 address carries (mapped, translated, compatible, NAT64 or 6to4)."""
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address.sixtofour is not None:
        return address.sixtofour
    value = int(address)
    if value >> 32 == 0xFFFF_0000:  # ::ffff:0:a.b.c.d (IPv4-translated, RFC 2765)
        return ipaddress.IPv4Address(value & 0xFFFFFFFF)
    if value >> 32 == 0 and value > 1:  # ::a.b.c.d (IPv4-compatible); :: and ::1 stay IPv6
        return ipaddress.IPv4Address(value & 0xFFFFFFFF)
    # 64:ff9b::/96 (NAT64), and the plain /96 form of the local-use prefix (bits 48 to 95 zero).
    if value >> 32 in (0x0064FF9B << 64, 0x0064_FF9B_0001 << 48):
        return ipaddress.IPv4Address(value & 0xFFFFFFFF)
    return None


def _effective(text: str) -> Address | None:
    """The address ``text`` really reaches: the carried IPv4 where there is one."""
    parsed = parse_address(text)
    if isinstance(parsed, ipaddress.IPv6Address):
        return _embedded_v4(parsed) or parsed
    return parsed


def _is_unroutable(address: Address) -> bool:
    """Link-local, multicast or unspecified: never a target, loopback aside."""
    if isinstance(address, ipaddress.IPv4Address) and address in _THIS_NETWORK:
        return True
    if address in _LOCAL_NAT64:  # not the plain form, which arrives here as its IPv4
        return True
    return address.is_link_local or address.is_unspecified or address.is_multicast


def is_loopback_target(text: str) -> bool:
    """Whether ``text`` is a loopback address (an IPv6 form judged by the IPv4 inside)."""
    address = _effective(text)
    return address is not None and address.is_loopback


def is_unroutable_target(text: str) -> bool:
    """Link-local, multicast or unspecified; a text that is no address is not judged here."""
    address = _effective(text)
    return address is not None and _is_unroutable(address)


def routable_targets(answers: Sequence[str]) -> list[str]:
    """The answers a tape connection may use: the unroutable ones dropped (#353)."""
    return [a for a in answers if not is_unroutable_target(a)]


def allowed_targets(answers: Sequence[str]) -> list[str]:
    """The answers that may be contacted: every forbidden one dropped (#353). Dropping is as safe
    as refusing the whole set, because a connection only ever goes to a judged address."""
    return [a for a in answers if not is_forbidden_target(a)]


def is_forbidden_target(text: str) -> bool:
    """Loopback, link-local, multicast or unspecified. A text that is no address at all is
    forbidden (fail closed)."""
    address = _effective(text)
    return address is None or address.is_loopback or _is_unroutable(address)
