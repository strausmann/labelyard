# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""GET /api/v1/settings/integrations/status: cached probe of the saved settings."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import app.models  # noqa: F401
import bcrypt
import httpx
import respx
from app.config import get_settings
from app.models.api_key import ApiKey

FAKE_PASSWORD = "fake-password-value-for-tests"
STATUS = "/api/v1/settings/integrations/status"
GROCY = "https://grocy.example.invalid"
SNIPE = "https://snipeit.example.invalid"
SPOOL = "https://spoolman.example.invalid"
PAPER = "https://paperless.example.invalid"
GROCY_INFO = f"{GROCY}/api/system/info"
SNIPE_INFO = f"{SNIPE}/api/v1/hardware?limit=1"
SPOOL_INFO = f"{SPOOL}/api/v1/info"
PAPER_INFO = f"{PAPER}/api/documents/?page_size=1&fields=id"


def _by_name(resp: httpx.Response) -> dict[str, dict]:
    assert resp.status_code == 200, resp.text
    return {item["name"]: item for item in resp.json()}


async def _put(client, values):
    resp = await client.put("/api/v1/settings", json={"values": values})
    assert resp.status_code == 200, resp.text


async def test_nothing_configured_probes_nothing(client) -> None:
    with respx.mock(assert_all_called=False) as router:
        any_call = router.route().respond(200)
        by_name = _by_name(await client.get(STATUS))
        assert any_call.call_count == 0
    assert set(by_name) == {"snipeit", "grocy", "spoolman", "kept", "paperless"}
    for item in by_name.values():
        assert item["configured"] is False
        assert item["state"] == "not_configured"
        assert item["http_status"] is None
        assert item["checked_at"] is None


async def test_configured_integration_reports_its_state(client) -> None:
    await _put(client, {"integrations.grocy.url": GROCY, "integrations.grocy.api_key": "k3y-test"})
    with respx.mock() as router:
        router.get(GROCY_INFO).respond(200)
        by_name = _by_name(await client.get(STATUS))
    grocy = by_name["grocy"]
    assert grocy["configured"] is True
    assert grocy["state"] == "connected"
    assert grocy["http_status"] == 200
    assert grocy["checked_at"] is not None
    assert by_name["snipeit"]["state"] == "not_configured"


async def test_wrong_credentials_are_access_denied_and_dead_host_not_reachable(client) -> None:
    await _put(
        client,
        {
            "integrations.grocy.url": GROCY,
            "integrations.grocy.api_key": "k3y-test",
            "integrations.snipeit.url": SNIPE,
            "integrations.snipeit.api_key": "k3y-test",
        },
    )
    with respx.mock() as router:
        router.get(GROCY_INFO).respond(401)
        router.get(SNIPE_INFO).mock(side_effect=httpx.ConnectError("boom"))
        by_name = _by_name(await client.get(STATUS))
    assert by_name["grocy"]["state"] == "access_denied"
    assert by_name["grocy"]["http_status"] == 401
    assert by_name["snipeit"]["state"] == "not_reachable"
    assert by_name["snipeit"]["http_status"] is None


async def test_two_calls_within_the_ttl_probe_once(client) -> None:
    await _put(client, {"integrations.grocy.url": GROCY, "integrations.grocy.api_key": "k3y-test"})
    with respx.mock() as router:
        route = router.get(GROCY_INFO).respond(200)
        first = _by_name(await client.get(STATUS))
        second = _by_name(await client.get(STATUS))
        assert route.call_count == 1
    assert first["grocy"]["checked_at"] == second["grocy"]["checked_at"]


async def test_refresh_probes_again(client) -> None:
    await _put(client, {"integrations.grocy.url": GROCY, "integrations.grocy.api_key": "k3y-test"})
    with respx.mock() as router:
        route = router.get(GROCY_INFO).respond(200)
        await client.get(STATUS)
        await client.get(STATUS + "?refresh=true")
        assert route.call_count == 2


async def test_saving_grocy_invalidates_only_grocy(client) -> None:
    await _put(
        client,
        {
            "integrations.grocy.url": GROCY,
            "integrations.grocy.api_key": "k3y-test",
            "integrations.snipeit.url": SNIPE,
            "integrations.snipeit.api_key": "k3y-test",
        },
    )
    with respx.mock() as router:
        grocy = router.get(GROCY_INFO).respond(200)
        snipe = router.get(SNIPE_INFO).respond(200)
        await client.get(STATUS)
        await _put(client, {"integrations.grocy.timeout": 7})
        await client.get(STATUS)
        assert grocy.call_count == 2
        assert snipe.call_count == 1
        # An unrelated setting invalidates nothing.
        await _put(client, {"general.display_name": "Hub 1"})
        await client.get(STATUS)
        assert grocy.call_count == 2
        assert snipe.call_count == 1


async def test_a_rejected_save_keeps_the_cache(client) -> None:
    await _put(client, {"integrations.grocy.url": GROCY, "integrations.grocy.api_key": "k3y-test"})
    with respx.mock() as router:
        route = router.get(GROCY_INFO).respond(200)
        await client.get(STATUS)
        bad = await client.put(
            "/api/v1/settings", json={"values": {"integrations.grocy.timeout": "not-a-number"}}
        )
        assert bad.status_code == 422
        await client.get(STATUS)
        assert route.call_count == 1


async def test_paperless_has_no_web_url(client) -> None:
    await _put(client, {"integrations.paperless.url": PAPER, "integrations.paperless.token": "k3y"})
    await _put(client, {"integrations.grocy.url": GROCY, "integrations.grocy.api_key": "k3y-test"})
    with respx.mock() as router:
        router.get(PAPER_INFO).respond(200)
        router.get(GROCY_INFO).respond(200)
        by_name = _by_name(await client.get(STATUS))
    assert by_name["paperless"]["web_url_set"] is None
    assert by_name["grocy"]["web_url_set"] is False
    await _put(client, {"integrations.grocy.web_url": GROCY})
    with respx.mock() as router:
        router.get(GROCY_INFO).respond(200)
        by_name = _by_name(await client.get(STATUS))
    assert by_name["grocy"]["web_url_set"] is True


async def test_env_secret_without_env_url_is_not_configured_and_others_still_answer(
    client, monkeypatch
) -> None:
    await _put(client, {"integrations.snipeit.url": SNIPE})
    await _put(client, {"integrations.grocy.url": GROCY, "integrations.grocy.api_key": "k3y-test"})
    monkeypatch.setenv("LABELYARD_SNIPEIT_API_KEY", "env-k3y-test")
    get_settings.cache_clear()
    with respx.mock(assert_all_called=False) as router:
        snipe = router.get(SNIPE_INFO).respond(200)
        router.get(GROCY_INFO).respond(200)
        by_name = _by_name(await client.get(STATUS))
        assert snipe.call_count == 0
    assert by_name["snipeit"]["state"] == "not_configured"
    assert by_name["grocy"]["state"] == "connected"


async def test_spoolman_status_sends_its_credentials(client) -> None:
    await _put(
        client,
        {
            "integrations.spoolman.url": SPOOL,
            "integrations.spoolman.auth_mode": "basic",
            "integrations.spoolman.username": "u",
            "integrations.spoolman.password": FAKE_PASSWORD,
        },
    )
    with respx.mock() as router:
        route = router.get(SPOOL_INFO).respond(200)
        by_name = _by_name(await client.get(STATUS))
        assert route.calls.last.request.headers["Authorization"].startswith("Basic ")
    assert by_name["spoolman"]["state"] == "connected"


async def test_response_never_carries_a_secret(client) -> None:
    await _put(client, {"integrations.grocy.url": GROCY, "integrations.grocy.api_key": "k3y-test"})
    with respx.mock() as router:
        router.get(GROCY_INFO).respond(401)
        resp = await client.get(STATUS)
    assert "k3y-test" not in resp.text


async def test_status_requires_admin(api_client_with_seed) -> None:
    import app.db.engine as engine_module

    plaintext = f"lh_pat_stat_{uuid4().hex[:16]}"
    hashed = bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode()
    async with engine_module.async_session() as s:
        s.add(
            ApiKey(
                name="status-test-key",
                key_hash=hashed,
                key_prefix=plaintext[:16],
                scopes=["read"],
                allowed_printer_ids=[],
                enabled=True,
                rate_limit_per_minute=60,
            )
        )
        await s.commit()
    resp = await api_client_with_seed.get(STATUS, headers={"X-Label-Hub-Key": plaintext})
    assert resp.status_code == 403


async def test_probe_in_flight_during_save_is_not_cached(client) -> None:
    await _put(client, {"integrations.grocy.url": GROCY, "integrations.grocy.api_key": "k3y-test"})
    started = asyncio.Event()
    release = asyncio.Event()
    new_grocy = "https://grocy-new.example.invalid"

    async def held(request: httpx.Request) -> httpx.Response:
        started.set()
        await release.wait()
        return httpx.Response(200)

    with respx.mock() as router:
        old = router.get(GROCY_INFO).mock(side_effect=held)
        new = router.get(f"{new_grocy}/api/system/info").respond(200)
        in_flight = asyncio.create_task(client.get(STATUS))
        await asyncio.wait_for(started.wait(), 5)
        await _put(
            client, {"integrations.grocy.url": new_grocy, "integrations.grocy.api_key": "k3y-test"}
        )
        release.set()
        await asyncio.wait_for(in_flight, 5)
        assert old.call_count == 1
        by_name = _by_name(await client.get(STATUS))
        # The old-URL answer was not cached: the next call probes the new URL.
        assert new.call_count == 1
        assert by_name["grocy"]["state"] == "connected"
