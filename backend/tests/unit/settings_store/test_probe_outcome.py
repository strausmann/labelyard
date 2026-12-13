# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The probe names what it found (``ProbeOutcome``) and the status cache keeps it for 60 s."""

from __future__ import annotations

import httpx
import pytest
import respx
from app.settings_store.probes import ProbeResult, probe_integration
from app.settings_store.status_cache import StatusCache

URL = "https://grocy.example.invalid"
INFO = f"{URL}/api/system/info"


async def _probe() -> ProbeResult:
    return await probe_integration("grocy", url=URL, secret="k3y-test", timeout=5.0)


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        (200, "connected"),
        (204, "connected"),
        (401, "access_denied"),
        (403, "access_denied"),
        (404, "error"),
        (500, "error"),
    ],
)
@pytest.mark.asyncio
@respx.mock
async def test_status_maps_to_outcome(status: int, outcome: str) -> None:
    respx.get(INFO).mock(return_value=httpx.Response(status))
    result = await _probe()
    assert result.outcome == outcome
    assert result.status == status
    assert result.ok is (outcome == "connected")


@pytest.mark.parametrize(
    "failure",
    [httpx.ConnectError("boom"), httpx.ConnectTimeout("slow"), httpx.ReadTimeout("slow")],
)
@pytest.mark.asyncio
@respx.mock
async def test_unreachable_maps_to_not_reachable(failure: Exception) -> None:
    respx.get(INFO).mock(side_effect=failure)
    result = await _probe()
    assert result.outcome == "not_reachable"
    assert result.status is None


@pytest.mark.asyncio
@respx.mock
async def test_compressed_body_is_an_error() -> None:
    respx.get(INFO).mock(
        return_value=httpx.Response(200, headers={"Content-Encoding": "gzip"}, content=b"x")
    )
    result = await _probe()
    assert (result.ok, result.outcome) == (False, "error")


@pytest.mark.parametrize(
    "failure",
    [httpx.UnsupportedProtocol("ftp is not supported"), httpx.InvalidURL("bad address")],
)
@pytest.mark.asyncio
@respx.mock
async def test_unusable_address_is_an_error_not_unreachable(failure: Exception) -> None:
    """A URL the client cannot use says nothing about the host; nothing is sent either."""
    respx.get(INFO).mock(side_effect=failure)
    result = await _probe()
    assert (result.ok, result.status, result.outcome) == (False, None, "error")
    assert "ftp" not in result.detail and "bad address" not in result.detail


@pytest.mark.asyncio
async def test_ftp_url_is_an_error() -> None:
    result = await probe_integration(
        "grocy", url="ftp://grocy.example.invalid", secret="k", timeout=5.0
    )
    assert result.outcome == "error"


# Counter-test: a 2xx is never access_denied and a 401 is never connected.
@pytest.mark.asyncio
@respx.mock
async def test_outcomes_are_not_interchangeable() -> None:
    respx.get(INFO).mock(return_value=httpx.Response(200))
    assert (await _probe()).outcome != "access_denied"
    respx.get(INFO).mock(return_value=httpx.Response(401))
    assert (await _probe()).outcome != "connected"


# -- StatusCache ---------------------------------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_cache_returns_within_ttl_and_expires_after() -> None:
    clock = _Clock()
    cache = StatusCache(clock=clock)
    cache.put("grocy", "v1")
    clock.now += 59.9
    assert cache.get("grocy") == "v1"
    clock.now += 0.2
    assert cache.get("grocy") is None


def test_cache_default_ttl_is_60_seconds() -> None:
    assert StatusCache().ttl == 60.0


def test_cache_invalidate_drops_only_that_name() -> None:
    cache = StatusCache(clock=_Clock())
    cache.put("grocy", "g")
    cache.put("snipeit", "s")
    cache.invalidate("grocy")
    assert cache.get("grocy") is None
    assert cache.get("snipeit") == "s"
    cache.invalidate("nothing")  # unknown name: no error


def test_cache_unknown_name_is_a_miss() -> None:
    assert StatusCache(clock=_Clock()).get("grocy") is None


def test_cache_drops_a_put_from_before_an_invalidate() -> None:
    cache = StatusCache(clock=_Clock())
    started = cache.generation("grocy")
    cache.invalidate("grocy")
    assert cache.put("grocy", "stale", started) is False
    assert cache.get("grocy") is None
    assert cache.put("grocy", "fresh", cache.generation("grocy")) is True
    assert cache.get("grocy") == "fresh"
    # Another name's generation is untouched.
    assert cache.put("snipeit", "s", 0) is True
