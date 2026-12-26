# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Fetch one integration picture, and refuse everything that is not a plain picture (ADR 0078).

What the hub contacts is fixed by the integration's configured base address; the plugin
only names a path below it. Every layer here refuses for its own reason
(``ImageRefusedReason``), in this order: the path, the address the name resolves to (once,
then pinned), the redirects, the declared type, the size while streaming, the magic bytes,
and the declared pixel size before any decoding.
"""

from __future__ import annotations

import asyncio
import posixpath
import re
import ssl
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit

import httpx

from app.images.encode import check_dimensions
from app.images.errors import (
    ImageNotFound,
    ImageRefused,
    ImageRefusedReason,
    ImageUpstreamFailed,
    ImageUpstreamStalled,
    ImageUpstreamUnreachable,
)
from app.images.pinned import (
    PinnedTransport,
    base_host_is_private,
    system_resolver,
    validated_address,
)
from app.images.source import ImageTarget
from app.net_guard import Resolver

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 2
CONNECT_TIMEOUT = 5.0
READ_TIMEOUT = 5.0
TOTAL_TIMEOUT = 10.0
CHUNK_BYTES = 64 * 1024

_ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}
_SVG_TYPE = "image/svg+xml"
_REDIRECT_STATUS = {301, 302, 303, 307, 308}
_SCHEME_IN_FIRST_SEGMENT = re.compile(r"^[^/?#]*:")
_UNSAFE_CHARS = re.compile(r"[\x00-\x20\x7f\\#]")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# Headers the hub sets itself; a plugin's auth callable cannot override them.
_RESERVED_HEADERS = {"host", "accept", "accept-encoding", "content-length", "connection"}

CONNECT_PHASE_ERRORS: tuple[type[httpx.TransportError], ...] = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
)
"""The app cannot be reached at all: no connection came about (TLS handshake included)."""

READ_PHASE_ERRORS: tuple[type[httpx.TransportError], ...] = (
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.ReadError,
    httpx.WriteError,
    httpx.RemoteProtocolError,
    httpx.CloseError,
)
"""Connected, but this one answer did not arrive whole: one slow or broken picture can do it."""


@dataclass(frozen=True)
class FetchedImage:
    data: bytes
    content_type: str
    etag: str | None
    last_modified: str | None


class NotModified:
    """The upstream answered 304 to our ETag: the cached copy is still good."""


def _refuse_path() -> ImageRefused:
    return ImageRefused(ImageRefusedReason.BAD_PATH)


def check_path(path: str) -> str:
    """The plugin's path, or ``bad_path``: relative, no ``..``, scheme, authority or fragment."""
    if not path or _UNSAFE_CHARS.search(path):
        raise _refuse_path()
    if path.startswith("//") or _SCHEME_IN_FIRST_SEGMENT.match(path.lstrip("/")):
        raise _refuse_path()
    path_part = path.split("?", 1)[0]
    for segment in path_part.split("/"):
        decoded = unquote(unquote(segment))
        if (
            decoded in {".", ".."}
            or "/" in decoded
            or "\\" in decoded
            or _CONTROL_CHARS.search(decoded)
        ):
            raise _refuse_path()
    return path


def build_url(base_url: str, path: str) -> str:
    """Join a checked ``path`` to the sealed base address."""
    return base_url.rstrip("/") + "/" + check_path(path).lstrip("/")


def _origin(url: httpx.URL) -> tuple[str, str, int]:
    default = 443 if url.scheme == "https" else 80
    return url.scheme, (url.host or "").lower(), url.port or default


def _magic_matches(data: bytes, media_type: str) -> bool:
    if media_type == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if media_type == "image/png":
        return data.startswith(b"\x89PNG")
    if media_type == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


async def read_capped(chunks: AsyncIterator[bytes], cap: int) -> bytes:
    """Read ``chunks`` and stop as soon as more than ``cap`` bytes have arrived."""
    buffer = bytearray()
    async for chunk in chunks:
        buffer.extend(chunk)
        if len(buffer) > cap:
            raise ImageRefused(ImageRefusedReason.TOO_LARGE)
    return bytes(buffer)


def _request_headers(
    target: ImageTarget, etag: str | None, last_modified: str | None
) -> dict[str, str]:
    try:
        auth: Mapping[str, str] = target.auth_headers()
    except Exception:
        raise ImageUpstreamFailed from None
    headers = {k: v for k, v in auth.items() if k.lower() not in _RESERVED_HEADERS}
    headers["Accept"] = "image/jpeg, image/png, image/webp"
    headers["Accept-Encoding"] = "identity"
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    return headers


async def fetch_image(
    target: ImageTarget,
    path: str,
    *,
    resolver: Resolver = system_resolver,
    etag: str | None = None,
    last_modified: str | None = None,
    tls_context: ssl.SSLContext | None = None,
) -> FetchedImage | NotModified:
    """Fetch the picture at ``path`` below the target's base address, validated.

    Raises ``ImageRefused`` (own ``reason`` per layer), ``ImageNotFound`` or
    ``ImageUpstreamFailed``; none of them carries an address, path or answer. Of the latter,
    ``ImageUpstreamUnreachable`` means no connection came about (name, connect, pool) and
    ``ImageUpstreamStalled`` that this answer did not arrive (read, protocol, total time).
    The total time counts as a stall even while the name is resolved: the system resolver
    waits on the shared thread pool, so a lookup that never returns may be the hub's own queue.
    ``tls_context`` exists for the tests (a private CA); production uses the default httpx
    trust (certifi, or the file named by ``SSL_CERT_FILE``), not the operating system store.
    """
    try:
        async with asyncio.timeout(TOTAL_TIMEOUT):
            return await _fetch(target, path, resolver, etag, last_modified, tls_context)
    except TimeoutError:
        raise ImageUpstreamStalled from None


async def _fetch(
    target: ImageTarget,
    path: str,
    resolver: Resolver,
    etag: str | None,
    last_modified: str | None,
    tls_context: ssl.SSLContext | None,
) -> FetchedImage | NotModified:
    url = httpx.URL(build_url(target.base_url, path))
    base = httpx.URL(target.base_url)
    origin = _origin(base)
    if url.scheme not in {"http", "https"} or not url.host:
        raise _refuse_path()
    base_path = base.path.rstrip("/")

    # Resolved once for the whole fetch. Every hop stays on the same origin (checked below),
    # so the one validated address serves them all and a second DNS answer is never asked.
    address = await validated_address(
        url.host,
        base_host_is_private=base_host_is_private(url.host),
        resolver=resolver,
    )
    headers = _request_headers(target, etag, last_modified)
    timeout = httpx.Timeout(
        connect=CONNECT_TIMEOUT, read=READ_TIMEOUT, write=READ_TIMEOUT, pool=CONNECT_TIMEOUT
    )
    pinned = PinnedTransport(address, host=url.host, verify=tls_context or True)
    # ``mounts`` rather than ``transport``: with an explicit ``transport`` httpx would never
    # build an environment proxy, which would make ``trust_env=False`` decorative. As a mount
    # the pinned transport has to win against a proxy from HTTP(S)_PROXY, and does only
    # because the client does not read the environment at all.
    async with httpx.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        timeout=timeout,
        mounts={"all://": pinned},
    ) as client:
        redirects = 0
        while True:
            try:
                async with client.stream("GET", url, headers=headers) as response:
                    if response.status_code in _REDIRECT_STATUS:
                        url = _next_hop(response, url, origin, base_path)
                        redirects += 1
                        if redirects > MAX_REDIRECTS:
                            raise ImageRefused(ImageRefusedReason.TOO_MANY_REDIRECTS)
                        continue
                    return await _accept(response, bool(etag or last_modified))
            except CONNECT_PHASE_ERRORS:
                raise ImageUpstreamUnreachable from None
            except READ_PHASE_ERRORS:
                raise ImageUpstreamStalled from None
            except httpx.HTTPError:
                raise ImageUpstreamFailed from None


def _views(path: str) -> tuple[str, str]:
    """``path`` (without query) as a server may read it: raw and decoded once, dots resolved."""
    bare = path.split("?", 1)[0]
    raw, once = bare, unquote(bare)
    return (posixpath.normpath(raw) if raw else "", posixpath.normpath(once) if once else "")


def _inside(path: str, base: str) -> bool:
    return base in {"", "/"} or path == base or path.startswith(base + "/")


def _next_hop(
    response: httpx.Response, current: httpx.URL, origin: tuple[str, str, int], base_path: str
) -> httpx.URL:
    location = response.headers.get("location")
    if not location:
        raise ImageUpstreamFailed
    try:
        target = httpx.URL(urljoin(str(current), location))
    except (httpx.InvalidURL, ValueError):
        raise _refuse_path() from None
    if _origin(target) != origin or urlsplit(location).fragment:
        raise ImageRefused(ImageRefusedReason.FOREIGN_REDIRECT)
    raw_path = target.raw_path.decode("ascii", "replace")
    # The base path confines the hop at a segment boundary, in every view a server or path
    # router may take of it: raw and decoded once, dot segments resolved. ``/app`` holds
    # ``/app`` and ``/app/...``, never ``/application``, ``/app-other`` or ``/%61pp/x``.
    # An encoded percent sign (``%25``) is refused outright: decoding twice then disagrees
    # with a server that decodes once, and no app needs it in its own redirect.
    if "%25" in raw_path.split("?", 1)[0].lower():
        raise ImageRefused(ImageRefusedReason.FOREIGN_REDIRECT)
    if not all(
        _inside(hop, base) for hop, base in zip(_views(raw_path), _views(base_path), strict=True)
    ):
        raise ImageRefused(ImageRefusedReason.FOREIGN_REDIRECT)
    check_path(raw_path)
    return target


async def _accept(response: httpx.Response, conditional: bool) -> FetchedImage | NotModified:
    status = response.status_code
    if status == 304 and conditional:
        return NotModified()
    if status in {404, 410}:
        raise ImageNotFound
    if status != 200:
        raise ImageUpstreamFailed

    media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type == _SVG_TYPE:
        raise ImageRefused(ImageRefusedReason.SVG)
    if media_type not in _ALLOWED_TYPES:
        raise ImageRefused(ImageRefusedReason.BAD_CONTENT_TYPE)
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BYTES:
        raise ImageRefused(ImageRefusedReason.TOO_LARGE)

    # Raw bytes: ``Accept-Encoding: identity`` was sent, nothing is decoded on the way in,
    # so a compressed answer is counted (and magic-checked) as the bytes it is.
    data = await read_capped(response.aiter_raw(CHUNK_BYTES), MAX_BYTES)
    if not _magic_matches(data, media_type):
        raise ImageRefused(ImageRefusedReason.BAD_MAGIC)
    check_dimensions(data)
    return FetchedImage(
        data=data,
        content_type=media_type,
        etag=response.headers.get("etag"),
        last_modified=response.headers.get("last-modified"),
    )
