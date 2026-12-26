# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""An invented image host on the loopback interface for the e2e fakes (1.9.0 P4 Task 11b).

The fakes of Snipe-IT and Grocy point their ``image_target`` here, so the hub's real fetch path
(address check, size cap, magic bytes, ETag revalidation, re-encoding) runs in the browser
tests. The address is loopback, which the hub's fetch allows. ``GET /img/<name>.<ext>`` answers
a made-up picture of that type (``jpg``, ``png``, ``webp``, ``svg``) with a strong ``ETag`` and
a 304 to a matching ``If-None-Match``; every other path is a 404.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import threading
from collections.abc import AsyncIterator
from types import TracebackType
from typing import Self

from tests.helpers.loopback_http import LoopbackHTTP, ServedRequest, ServedResponse

_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="96" height="72">'
    b'<rect width="96" height="72" fill="#3a7bd5"/></svg>'
)
_TYPES = {
    "jpg": ("image/jpeg", "JPEG"),
    "png": ("image/png", "PNG"),
    "webp": ("image/webp", "WEBP"),
    "svg": ("image/svg+xml", ""),
}


def invented_picture(extension: str) -> bytes:
    """A small made-up gradient in the format of ``extension`` (never a real photo)."""
    if extension == "svg":
        return _SVG
    from PIL import Image

    image = Image.new("RGB", (96, 72))
    image.putdata([(40 + x * 2, 90 + y * 2, 160) for y in range(72) for x in range(96)])
    out = io.BytesIO()
    image.save(out, _TYPES[extension][1], quality=80)
    return out.getvalue()


def _etag(body: bytes) -> str:
    return f'"{hashlib.sha256(body).hexdigest()[:16]}"'


async def _no_body() -> AsyncIterator[bytes]:
    for chunk in b"":  # an async generator that yields nothing
        yield bytes([chunk])


#: What an upstream that wants the hub to ask again says; the hub revalidates by ETag anyway.
_CACHE_CONTROL = "private, max-age=0, must-revalidate"


def handle(request: ServedRequest) -> ServedResponse:
    """The answer to one request: the picture (HEAD: its headers only), a 304, or a 404."""
    path = request.target.split("?", 1)[0]
    extension = path.rsplit(".", 1)[-1] if path.startswith("/img/") and "." in path else ""
    if request.method not in ("GET", "HEAD") or extension not in _TYPES:
        return ServedResponse(404)
    body = invented_picture(extension)
    tag = _etag(body)
    headers = {"ETag": tag, "Cache-Control": _CACHE_CONTROL}
    if request.headers.get("if-none-match") == tag:
        return ServedResponse(304, headers)
    headers["Content-Type"] = _TYPES[extension][0]
    if request.method == "HEAD":  # the length of the GET, no body
        return ServedResponse(200, {**headers, "Content-Length": str(len(body))}, chunks=_no_body())
    return ServedResponse(200, headers, body)


class FakeImageServer:
    """The running server: ``base_url``, ``port``, and ``stop`` (also a context manager)."""

    def __init__(self) -> None:
        self.port = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._done: asyncio.Event | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._serve, name="e2e-fake-images", daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _serve(self) -> None:
        async def run() -> None:
            self._loop, self._done = asyncio.get_running_loop(), asyncio.Event()
            async with LoopbackHTTP(handle) as server:
                self.port = server.port
                self._ready.set()
                await self._done.wait()

        try:
            asyncio.run(run())
        finally:
            self._ready.set()

    def start(self) -> Self:
        self._thread.start()
        if not self._ready.wait(10) or not self.port:
            raise RuntimeError("the fake image server did not start")
        return self

    def stop(self) -> None:
        """Close the port and end the thread; a second call does nothing."""
        loop, done = self._loop, self._done
        if loop is not None and done is not None and self._thread.is_alive():
            loop.call_soon_threadsafe(done.set)
        if self._thread.is_alive():
            self._thread.join(10)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()


def start_fake_image_server() -> FakeImageServer:
    """Serve on a loopback port from a daemon thread with its own event loop.

    The address must be known when the fakes are built, before the hub's loop exists, so the
    server cannot share it. Call ``stop()`` (or use ``with``) to end the thread and free the port.
    """
    return FakeImageServer().start()
