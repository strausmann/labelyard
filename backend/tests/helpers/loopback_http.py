# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A real HTTP server on the loopback interface, for tests that must see the connection.

``respx`` replaces the transport, so it cannot tell which address a client connected to, which
``Host`` header or TLS server name it sent, or how many bytes it read before it gave up. This
server is a few lines of asyncio: it parses one request per connection, hands it to a handler
and writes the answer (optionally in slow, unbounded pieces), over plain TCP or TLS.
"""

from __future__ import annotations

import asyncio
import contextlib
import ssl
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from types import TracebackType
from typing import Self


@dataclass
class ServedRequest:
    method: str
    target: str
    headers: dict[str, str]  # lower-cased names


@dataclass
class ServedResponse:
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    # Streamed after the headers when set; the body then has no Content-Length.
    chunks: AsyncIterator[bytes] | None = None
    delay: float = 0.0  # seconds before anything is written


Handler = Callable[[ServedRequest], Awaitable[ServedResponse] | ServedResponse]


class LoopbackHTTP:
    """``async with LoopbackHTTP(handler) as server`` -> ``server.port``, ``server.requests``."""

    def __init__(self, handler: Handler, *, ssl_context: ssl.SSLContext | None = None) -> None:
        self._handler = handler
        self._ssl = ssl_context
        self._server: asyncio.Server | None = None
        self.port = 0
        self.requests: list[ServedRequest] = []
        self.bytes_sent = 0

    async def __aenter__(self) -> Self:
        self._server = await asyncio.start_server(
            self._serve, "127.0.0.1", 0, ssl=self._ssl, backlog=16
        )
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        assert self._server is not None
        self._server.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self._server.wait_closed(), 2)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            method, target, _version = lines[0].split(" ", 2)
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    name, value = line.split(":", 1)
                    headers[name.strip().lower()] = value.strip()
            request = ServedRequest(method, target, headers)
            self.requests.append(request)
            result = self._handler(request)
            response = await result if asyncio.iscoroutine(result) else result
            assert isinstance(response, ServedResponse)
            if response.delay:
                await asyncio.sleep(response.delay)
            out = {"Connection": "close", **response.headers}
            if response.chunks is None:
                out["Content-Length"] = str(len(response.body))
            head_bytes = f"HTTP/1.1 {response.status} X\r\n".encode() + b"".join(
                f"{k}: {v}\r\n".encode() for k, v in out.items()
            )
            writer.write(head_bytes + b"\r\n")
            await writer.drain()
            if response.chunks is None:
                writer.write(response.body)
                self.bytes_sent += len(response.body)
                await writer.drain()
            else:
                async for chunk in response.chunks:
                    writer.write(chunk)
                    self.bytes_sent += len(chunk)
                    await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, ssl.SSLError, OSError):
            pass
        finally:
            with contextlib.suppress(Exception):
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), 1)
