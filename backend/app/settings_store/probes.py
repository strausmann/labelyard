# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Test-connection probes for the integrations. Never echo the secret.

The admin types the URL, so the answer comes from wherever it points (#405). Only the status
counts: the probe asks for ``Accept-Encoding: identity``, refuses an answer that is compressed
anyway (``probe_compressed_body``), reads at most ``PROBE_MAX_BODY_BYTES`` of the body and ends
the whole exchange (connect, headers and body together) within the setting's ``timeout``, as
the integration lookups do.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

import httpx

from app.integrations.urls import STRIP_API, api_url

PROBE_MAX_BODY_BYTES: Final = 65_536
"""The most the connection test reads of an answer's body; only the status counts."""

ProbeOutcome = Literal["connected", "not_configured", "access_denied", "not_reachable", "error"]
"""What a probe found out: the state an integration tile shows."""


@dataclass(frozen=True, slots=True)
class ProbeResult:
    ok: bool
    status: int | None
    detail: str
    outcome: ProbeOutcome


_PROBES: dict[str, tuple[str, str | None]] = {
    # name: (path, header template or None); {s} is replaced with the secret
    "snipeit": ("/api/v1/hardware?limit=1", "Authorization: Bearer {s}"),
    "grocy": ("/api/system/info", "GROCY-API-KEY: {s}"),
    "spoolman": ("/api/v1/info", None),
    # Kept answers its locations to a valid read token and 401 to anything else; the probe
    # reads, it never writes (ADR 0081).
    "kept": ("/api/v1/locations", "Authorization: Bearer {s}"),
    # Not "/api/": Paperless-ngx answers that with a 302 to the schema view for any caller.
    # The documents list answers 200 for a valid token and 401 otherwise. One row, only its id:
    # the probe never makes Paperless send a document's content (1.9.0 P4, #151).
    "paperless": ("/api/documents/?page_size=1&fields=id", "Authorization: Token {s}"),
}

_STRIP_API = STRIP_API


async def probe_integration(
    name: str,
    *,
    url: str,
    secret: str,
    timeout: float,
    extra_headers: Mapping[str, str] | None = None,
) -> ProbeResult:
    """Probe ``name``. ``extra_headers`` (Spoolman's credentials) never replace the probe's own."""
    path, header = _PROBES[name]
    headers: dict[str, str] = dict(extra_headers or {})
    if header and secret:
        hname, _, template = header.partition(": ")
        headers[hname] = template.replace("{s}", secret)
    for own in [k for k in headers if k.lower() in ("accept", "accept-encoding")]:
        del headers[own]
    headers.update({"Accept": "application/json", "Accept-Encoding": "identity"})
    try:
        target = api_url(url, path, strip_api=name in _STRIP_API)
    except ValueError:
        return ProbeResult(False, None, "invalid URL", "error")
    try:
        async with asyncio.timeout(timeout):
            status, compressed = await _answer(target, headers, timeout)
    except UnicodeError:
        return ProbeResult(False, None, "invalid characters in the URL or secret", "error")
    except (TimeoutError, httpx.TimeoutException):
        return ProbeResult(False, None, "timeout", "not_reachable")
    except httpx.LocalProtocolError:
        # The request itself is illegal (a bad header from a credential); nothing was sent.
        return ProbeResult(False, None, "invalid request headers", "error")
    except (httpx.UnsupportedProtocol, httpx.InvalidURL):
        # The client cannot use the address (ftp://, a malformed host); no host was asked.
        # ``InvalidURL`` is not an ``HTTPError``, so without this it would escape as a 500.
        return ProbeResult(False, None, "invalid URL", "error")
    except httpx.HTTPError as exc:
        return ProbeResult(
            False, None, f"connection failed ({type(exc).__name__})", "not_reachable"
        )
    if compressed:
        return ProbeResult(False, status, "probe_compressed_body", "error")
    if 200 <= status < 300:
        return ProbeResult(True, status, "ok", "connected")
    outcome: ProbeOutcome = "access_denied" if status in (401, 403) else "error"
    return ProbeResult(False, status, f"HTTP {status}", outcome)


async def _answer(target: str, headers: dict[str, str], timeout: float) -> tuple[int, bool]:
    """The answer's status and whether it came compressed; reads at most 64 KiB of raw body."""
    # follow_redirects=False: never forward the secret to a redirect target.
    async with (
        httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client,
        client.stream("GET", target, headers=headers) as resp,
    ):
        encoding = resp.headers.get("Content-Encoding", "identity").strip().lower()
        if encoding not in ("", "identity"):
            return resp.status_code, True
        read = 0
        async for chunk in resp.aiter_raw():
            read += len(chunk)
            if read >= PROBE_MAX_BODY_BYTES:
                break
        return resp.status_code, False
