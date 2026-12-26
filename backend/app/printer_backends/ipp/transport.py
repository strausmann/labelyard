# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The network transport of the IPP client: judge the address, then connect to it (#353).

The name of every request is resolved once, every answer is judged by ``app.net_guard``
(forbidden answers are dropped; a name with no other answer is refused) and the connection
goes to a judged address. The name
stays in the ``Host`` header and as the TLS server name. Nothing has been sent when this
transport raises, so each refusal reads as "printer unreachable" to the queue.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import httpx

from app import net_guard
from app.printer_backends.ipp.errors import IppForbiddenTargetError

MIN_ATTEMPT_S = 0.01
"""What an address still gets when the lookup or the addresses before it used the budget up."""


class GuardedTransport(httpx.AsyncBaseTransport):
    """Send each request to an address that passed the rule."""

    def __init__(
        self,
        *,
        verify: bool = True,
        resolver: net_guard.Resolver | None = None,
        inner: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._resolver = resolver
        self._inner: httpx.AsyncBaseTransport = (
            inner
            if inner is not None
            else httpx.AsyncHTTPTransport(
                verify=verify,
                trust_env=False,
                limits=httpx.Limits(max_keepalive_connections=0),
            )
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        name = url.raw_host.decode("ascii")
        timeouts: dict[str, float | None] = dict(request.extensions.get("timeout", {}))
        budget = timeouts.get("connect")
        clock = asyncio.get_running_loop().time
        deadline = None if budget is None else clock() + budget
        addresses = await self._judged(name, request)
        request.extensions = {**request.extensions, "sni_hostname": name}
        for position, address in enumerate(addresses):
            request.url = url.copy_with(host=address)
            if deadline is not None:  # the lookup and all addresses share one connect budget
                share = max((deadline - clock()) / (len(addresses) - position), MIN_ATTEMPT_S)
                request.extensions["timeout"] = {**timeouts, "connect": share}
            try:
                return await self._inner.handle_async_request(request)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if position == len(addresses) - 1:  # nothing was sent: the next is safe to try
                    raise
        raise AssertionError("unreachable: _judged answers at least one address")

    async def _judged(self, host: str, request: httpx.Request) -> list[str]:
        """The allowed addresses of ``host``, at least one."""
        answers: Sequence[str]
        if net_guard.parse_address(host) is not None:
            answers = [host]
        else:
            connect_timeout = request.extensions.get("timeout", {}).get("connect")
            try:
                async with asyncio.timeout(connect_timeout):
                    answers = await (self._resolver or net_guard.system_resolver)(host)
            except TimeoutError:
                raise httpx.ConnectTimeout("name lookup timed out", request=request) from None
            except (OSError, UnicodeError):
                raise httpx.ConnectError("name lookup failed", request=request) from None
        if not answers:
            raise httpx.ConnectError("name lookup gave no address", request=request)
        allowed = net_guard.allowed_targets(answers)
        if not allowed:
            raise IppForbiddenTargetError("the printer address is not an allowed target")
        return [str(a).split("%", 1)[0] for a in allowed]

    async def aclose(self) -> None:
        await self._inner.aclose()
