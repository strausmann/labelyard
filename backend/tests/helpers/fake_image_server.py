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
from typing import Any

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


def handle(request: ServedRequest) -> ServedResponse:
    """The answer to one request: the picture, a 304, or a 404."""
    path = request.target.split("?", 1)[0]
    extension = path.rsplit(".", 1)[-1] if path.startswith("/img/") and "." in path else ""
    if request.method != "GET" or extension not in _TYPES:
        return ServedResponse(404)
    body = invented_picture(extension)
    tag = _etag(body)
    if request.headers.get("if-none-match") == tag:
        return ServedResponse(304, {"ETag": tag})
    return ServedResponse(200, {"Content-Type": _TYPES[extension][0], "ETag": tag}, body)


def start_fake_image_server() -> tuple[str, Any]:
    """Serve on a loopback port from a daemon thread; returns (address, the running server).

    The thread has its own event loop, like the fake Kept: the address must be known when the
    fakes are built, before the hub's loop exists. The server lives until the process ends.
    """
    ready = threading.Event()
    box: dict[str, Any] = {}

    def serve() -> None:
        async def run() -> None:
            async with LoopbackHTTP(handle) as server:
                box["server"] = server
                ready.set()
                await asyncio.Event().wait()

        asyncio.run(run())

    threading.Thread(target=serve, name="e2e-fake-images", daemon=True).start()
    if not ready.wait(10):
        raise RuntimeError("the fake image server did not start")
    server = box["server"]
    return f"http://127.0.0.1:{server.port}", server
