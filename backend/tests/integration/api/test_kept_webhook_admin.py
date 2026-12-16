# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label webhook admin API: the secret is write-only, only its fingerprint shows.

Secrets and addresses are invented test values.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from app.models.webhook_call import WebhookCall

from tests.integration.api.inbox_support import Hub, running_hub

pytestmark = pytest.mark.asyncio

NOW = datetime.now(UTC).replace(microsecond=0)
"""Recorded calls are dated relative to now: the call log purges calls older than its retention."""
URL = "/api/v1/integrations/kept/label-webhook"
SECRET = "k" * 20 + "s3cret-test-value-" + "z" * 6
SECOND_SECRET = "n" * 20 + "other-test-value-" + "y" * 7


@pytest_asyncio.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as running:
        yield running


async def _admin(hub: Hub) -> dict[str, str]:
    return await hub.make_key("admin")


async def _put_secret(hub: Hub, admin: dict[str, str], secret: str = SECRET) -> Any:
    return await hub.client.put(f"{URL}/secret", json={"secret": secret}, headers=admin)


async def test_put_secret_answers_fingerprint_only(
    hub: Hub, caplog: pytest.LogCaptureFixture
) -> None:
    admin = await _admin(hub)
    caplog.set_level(logging.DEBUG)
    first = await _put_secret(hub, admin)
    second = await _put_secret(hub, admin, SECOND_SECRET)
    got = await hub.client.get(URL, headers=admin)
    enabled = await hub.client.put(URL, json={"enabled": True}, headers=admin)
    settings = await hub.client.get("/api/v1/settings", headers=admin)
    export = await hub.client.get("/api/v1/settings/export", headers=admin)
    for response in (first, second, got, enabled, settings, export):
        assert response.status_code == 200, response.text
        assert SECRET not in response.text
        assert SECOND_SECRET not in response.text
    assert SECRET not in caplog.text
    assert SECOND_SECRET not in caplog.text
    body = second.json()
    assert set(body) == {"fingerprint", "previous_valid_until"}
    assert len(body["fingerprint"]) == 8
    assert body["previous_valid_until"] is not None
    assert first.json()["previous_valid_until"] is None
    status = got.json()
    assert status["fingerprint"] == body["fingerprint"]
    assert status["secret_set"] is True
    assert status["secret_state"] == "ok"


async def test_status_tells_when_the_secret_was_changed(hub: Hub) -> None:
    admin = await _admin(hub)
    before = (await hub.client.get(URL, headers=admin)).json()
    assert before["secret_changed_at"] is None
    await _put_secret(hub, admin)
    first = (await hub.client.get(URL, headers=admin)).json()["secret_changed_at"]
    assert isinstance(first, int)
    assert abs(first - datetime.now(UTC).timestamp()) < 30
    await _put_secret(hub, admin, SECOND_SECRET)
    second = (await hub.client.get(URL, headers=admin)).json()["secret_changed_at"]
    assert second >= first
    # Enabling the webhook touches another row: the change time is the secret's own.
    await hub.client.put(URL, json={"enabled": True}, headers=admin)
    assert (await hub.client.get(URL, headers=admin)).json()["secret_changed_at"] == second
    await hub.client.delete(f"{URL}/secret", headers=admin)
    assert (await hub.client.get(URL, headers=admin)).json()["secret_changed_at"] is None


async def test_a_refused_secret_does_not_echo_it(hub: Hub) -> None:
    admin = await _admin(hub)
    bad = "short secret with spaces"
    resp = await _put_secret(hub, admin, bad)
    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "secret_invalid"
    assert bad not in resp.text
    wrong = await hub.client.put(f"{URL}/secret", json={"secret": 5}, headers=admin)
    assert wrong.status_code == 422


async def test_enable_without_secret_422(hub: Hub) -> None:
    admin = await _admin(hub)
    resp = await hub.client.put(URL, json={"enabled": True}, headers=admin)
    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "secret_required"
    assert (await hub.client.get(URL, headers=admin)).json()["enabled"] is False
    await _put_secret(hub, admin)
    ok = await hub.client.put(URL, json={"enabled": True}, headers=admin)
    assert ok.status_code == 200 and ok.json()["enabled"] is True


async def test_delete_secret_switches_off_and_delete_previous_ends_overlap(hub: Hub) -> None:
    admin = await _admin(hub)
    await _put_secret(hub, admin)
    await _put_secret(hub, admin, SECOND_SECRET)
    assert (await hub.client.get(URL, headers=admin)).json()["previous_valid_until"] is not None
    assert (await hub.client.delete(f"{URL}/secret/previous", headers=admin)).status_code == 204
    status = (await hub.client.get(URL, headers=admin)).json()
    assert status["previous_valid_until"] is None and status["secret_set"] is True
    await hub.client.put(URL, json={"enabled": True}, headers=admin)
    assert (await hub.client.delete(f"{URL}/secret", headers=admin)).status_code == 204
    status = (await hub.client.get(URL, headers=admin)).json()
    assert status["secret_set"] is False
    assert status["secret_state"] == "not_set"
    assert status["fingerprint"] is None
    assert status["enabled"] is False


async def test_url_is_always_the_public_url_plus_the_webhook_path(hub: Hub) -> None:
    """``general.public_url`` is required, so the address is never absent."""
    admin = await _admin(hub)
    url = (await hub.client.get(URL, headers=admin)).json()["url"]
    public = str(hub.app.state.settings_store.get("general.public_url")).rstrip("/")
    assert url == f"{public}/api/v1/webhook/kept/label"


async def test_admin_scope_required_for_every_route(hub: Hub) -> None:
    calls = [
        ("GET", URL, None),
        ("PUT", URL, {"enabled": False}),
        ("PUT", f"{URL}/secret", {"secret": SECRET}),
        ("DELETE", f"{URL}/secret", None),
        ("DELETE", f"{URL}/secret/previous", None),
    ]
    for scope in ("read", "print", "inbox"):
        key = await hub.make_key(scope)
        for method, path, body in calls:
            resp = await hub.client.request(method, path, json=body, headers=key)
            assert resp.status_code == 403, (scope, method, path)
    for method, path, body in calls:
        resp = await hub.client.request(method, path, json=body)
        assert resp.status_code in (401, 403)
    assert (await hub.client.get(f"{URL}/../kept/label-webhook")).status_code in (401, 403, 404)
    # nothing was written by the refused calls
    assert (await hub.client.get(URL, headers=await _admin(hub))).json()["secret_set"] is False


async def test_last_call_has_no_payload_fields(hub: Hub) -> None:
    import app.db.engine as engine_module

    admin = await _admin(hub)
    assert (await hub.client.get(URL, headers=admin)).json()["last_call"] is None
    async with engine_module.async_session() as s:
        s.add(
            WebhookCall(
                route="kept/label",
                http_status=401,
                outcome="rejected",
                reason="bad_secret",
                received_at=NOW - timedelta(days=2),
                source_ip="192.0.2.7",
                payload={"secret": "never-shown"},
            )
        )
        s.add(
            WebhookCall(
                route="kept/label",
                http_status=200,
                outcome="parked",
                reason=None,
                received_at=NOW - timedelta(days=1),
                source_ip="192.0.2.8",
                payload={"title": "never-shown"},
            )
        )
        s.add(WebhookCall(route="inbox/items", http_status=201, outcome="other"))
        await s.commit()
    last = (await hub.client.get(URL, headers=admin)).json()["last_call"]
    assert set(last) == {"received_at", "outcome", "reason"}
    assert last["outcome"] == "parked"
    assert last["received_at"].startswith((NOW - timedelta(days=1)).date().isoformat())
    assert "never-shown" not in json.dumps(last) and "192.0.2" not in json.dumps(last)


async def test_generic_settings_route_refuses_the_managed_keys(hub: Hub) -> None:
    admin = await _admin(hub)
    resp = await hub.client.put(
        "/api/v1/settings", json={"values": {"webhooks.kept_label.enabled": True}}, headers=admin
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "setting_managed"
    secret = await hub.client.put(
        "/api/v1/settings", json={"values": {"webhooks.kept_label.secret": SECRET}}, headers=admin
    )
    assert secret.status_code == 422 and SECRET not in secret.text
    listed = await hub.client.get("/api/v1/settings", headers=admin)
    assert not [v for v in listed.json() if v["key"].startswith("webhooks.")]


async def test_the_settings_export_excludes_the_managed_keys(hub: Hub) -> None:
    admin = await _admin(hub)
    await _put_secret(hub, admin)
    await _put_secret(hub, admin, SECOND_SECRET)
    await hub.client.put(URL, json={"enabled": True}, headers=admin)
    exported = (await hub.client.get("/api/v1/settings/export", headers=admin)).json()
    assert not [k for k in exported if k.startswith("webhooks.")]
    assert "general.display_name" in exported


async def test_cleanup_drops_an_expired_previous_secret(hub: Hub) -> None:
    admin = await _admin(hub)
    await _put_secret(hub, admin)
    await _put_secret(hub, admin, SECOND_SECRET)
    service = hub.app.state.kept_webhook_secrets
    realtime = service._clock
    service._clock = lambda: realtime() + 3601
    try:
        await hub.app.state.cleanup_task._run_once()
    finally:
        service._clock = realtime
    status = (await hub.client.get(URL, headers=admin)).json()
    assert status["previous_valid_until"] is None
    assert service.candidates() == [SECOND_SECRET.encode()]
    assert status["secret_set"] is True
