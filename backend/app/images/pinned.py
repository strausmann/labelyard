# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Resolve a host once, judge the answers, and connect to the validated address only.

DNS rebinding works by answering a harmless address to the check and a different one to the
connection. Here the name is resolved exactly once per fetch, every answer is judged, and
the connection goes to the address that was judged (``PinnedTransport``); the host name stays
in the ``Host`` header and as the TLS server name, so virtual hosts and certificates work.
"""

from __future__ import annotations

import ssl
from collections.abc import Sequence

import httpx

from app import net_guard
from app.images.errors import (
    ImageRefused,
    ImageRefusedReason,
    ImageUpstreamFailed,
    ImageUpstreamUnreachable,
)
from app.net_guard import Resolver, is_forbidden_target, is_loopback_target, parse_address


async def system_resolver(host: str) -> list[str]:
    """Resolve ``host`` with the system resolver; a failed lookup is an upstream failure."""
    try:
        return await net_guard.system_resolver(host)
    except OSError:
        raise ImageUpstreamUnreachable from None
    except UnicodeError:
        raise ImageUpstreamFailed from None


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
