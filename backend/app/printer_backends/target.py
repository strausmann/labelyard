# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The address a tape printer connection goes to (#353).

Every connection to a tape printer (TCP 9100 print and status, SNMP) resolves the stored host
here, once per operation, and connects to the judged address, so a second DNS answer is never
used. Link-local, multicast and unspecified answers are dropped; the host is refused only when
no other answer is left. Loopback stays allowed: a host-networked hub reaches a USB bridge on
its own machine that way.
Nothing is cached, so a printer whose address changes (DHCP) is followed.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

from app import net_guard
from app.printer_backends.exceptions import (
    PrinterOfflineError,
    PrinterTargetRefusedError,
    refused_before_sending,
)

LOOKUP_TIMEOUT_S = 3.0


async def resolve_printer_host(host: str, *, timeout_s: float = LOOKUP_TIMEOUT_S) -> str:
    """The address to connect to for ``host``.

    Raises ``PrinterTargetRefusedError`` for a forbidden address; ``TimeoutError`` or
    ``OSError`` when the lookup fails, like a connection that fails.
    """
    answers: Sequence[str] = [host]
    if net_guard.parse_address(host) is None:
        try:
            async with asyncio.timeout(timeout_s):
                answers = await net_guard.system_resolver(host)
        except UnicodeError as exc:
            raise OSError("the printer's host name is not valid") from exc
        if not answers:
            raise OSError("the printer's host name has no address")
    # A forbidden answer is dropped: mDNS or a router can give a link-local one beside the
    # printer's address, and only a judged address is ever connected to.
    allowed = net_guard.routable_targets(answers)
    if not allowed:
        raise PrinterTargetRefusedError()
    # IPv4 first: the SNMP reads and the ptouch driver speak only IPv4. An IPv4-mapped answer
    # is used as the IPv4 address it carries.
    for answer in allowed:
        address = net_guard.parse_address(answer)
        if address is None:
            continue
        if address.version == 4:
            return str(address)
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
    return str(allowed[0]).strip("[]")


async def printer_address(host: str) -> str:
    """``resolve_printer_host`` for a print send: a failed lookup is an unreachable printer,
    with nothing sent."""
    try:
        return await resolve_printer_host(host)
    except (OSError, TimeoutError) as exc:
        raise refused_before_sending(
            PrinterOfflineError("the printer's host name could not be looked up")
        ) from exc
