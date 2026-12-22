# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``GET /api/v1/lookup/{app}/{id}/details`` end to end (1.9.0 P4 Task 8b, #244, ADR 0080).

Harness: ``tests/helpers/web_url_hub.py`` (the real plugins, respx upstreams that answer GET only,
invented keys, addresses and people). The person switch is set through the settings API, as an
admin would.
"""

from __future__ import annotations

import asyncio
import logging

import pytest
from app.services import lookup_gate
from app.services import lookup_service as lookup_service_module

from tests.helpers.fake_kept import BOX_CODE, OWNER
from tests.helpers.fake_kept import TOKEN as KEPT_TOKEN
from tests.helpers.web_url_hub import ASSIGNEE, SNIPE, Hub, _key, assert_no_internal, h, hub

pytestmark = pytest.mark.asyncio

__all__ = ["hub"]

SWITCH = "integrations.snipeit.show_person_names"
FAILED = {
    "error_code": "integration_lookup_failed",
    "error_message": "The integration failed or could not be reached.",
}


async def test_details_of_an_asset_mask_the_assignee_by_default(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        r = await client.get("/api/v1/lookup/snipeit/D-1/details", headers=h(keys.read))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["title"], body["kind"]) == ("Laptop Seven", "asset")
    assert body["restricted"] == ["assigned_to"]
    row = next(f for f in body["fields"] if f["key"] == "assigned_to")
    assert row["value"] is None and row["person"] is True
    assert next(f for f in body["fields"] if f["key"] == "status")["value"] == "Deployed"
    assert ASSIGNEE not in r.text
    assert_no_internal("details", r.text)


async def test_switch_on_through_the_settings_api_shows_the_assignee(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        put = await client.put(
            "/api/v1/settings", json={"values": {SWITCH: True}}, headers=h(keys.admin)
        )
        assert put.status_code == 200, put.text
        r = await client.get("/api/v1/lookup/snipeit/D-1/details", headers=h(keys.read))
    row = next(f for f in r.json()["fields"] if f["key"] == "assigned_to")
    assert row["value"] == ASSIGNEE
    assert r.json()["restricted"] == []


async def test_switch_is_admin_only_setting(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        for key in (keys.read, keys.print):
            refused = await client.put(
                "/api/v1/settings", json={"values": {SWITCH: True}}, headers=h(key)
            )
            assert refused.status_code == 403
        listed = await client.get("/api/v1/settings", headers=h(keys.admin))
        r = await client.get("/api/v1/lookup/snipeit/D-1/details", headers=h(keys.read))
    view = next(s for s in listed.json() if s["key"] == SWITCH)
    assert view["value"] is False
    assert ASSIGNEE not in r.text  # the refused writes changed nothing


async def test_details_404_401_500_timeout_map_to_fixed_errors(
    hub: Hub, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with hub.running() as (client, keys):
        missing = await client.get("/api/v1/lookup/snipeit/MISSING/details", headers=h(keys.read))
        denied = await client.get("/api/v1/lookup/snipeit/DENIED/details", headers=h(keys.read))
        broken = await client.get("/api/v1/lookup/snipeit/BROKEN/details", headers=h(keys.read))
        slow = await client.get("/api/v1/lookup/snipeit/SLOW/details", headers=h(keys.read))
    assert missing.status_code == 404
    for r in (denied, broken, slow):
        assert r.status_code == 502, r.text
        assert r.json()["detail"] == FAILED
    for r in (missing, denied, broken, slow):
        assert ASSIGNEE not in r.text
        assert_no_internal("details error", r.text)
    assert ASSIGNEE not in caplog.text and SNIPE not in caplog.text


async def test_details_issues_only_get_requests(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        await client.get("/api/v1/lookup/snipeit/D-1/details", headers=h(keys.read))
        await client.get(f"/api/v1/lookup/kept/{BOX_CODE}/details", headers=h(keys.read))
        assert hub.router is not None and hub.kept is not None
        methods = {c.request.method for c in hub.router.calls}
    assert methods == {"GET"}
    assert hub.kept.methods == {"GET"}


async def test_details_requires_read_scope(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        anonymous = await client.get("/api/v1/lookup/snipeit/D-1/details")
        reader = await client.get("/api/v1/lookup/snipeit/D-1/details", headers=h(keys.read))
    assert anonymous.status_code == 401
    assert reader.status_code == 200


async def test_inbox_scope_refused_on_details(hub: Hub) -> None:
    async with hub.running() as (client, _keys):
        inbox, _ = await _key(["inbox"])
        r = await client.get("/api/v1/lookup/snipeit/D-1/details", headers=h(inbox))
    assert r.status_code == 403
    assert ASSIGNEE not in r.text


class _NoDetails:
    """A registered integration without ``details``: the service answers the fixed error."""

    name = "nodetails"
    display_name = "No details"


async def test_plugin_without_details_is_unsupported() -> None:
    from app.integrations.registry import IntegrationRegistry
    from app.services.lookup_service import AppLookupService, DetailsUnsupportedError

    saved = IntegrationRegistry.all()
    IntegrationRegistry.clear()
    IntegrationRegistry.register(_NoDetails())  # type: ignore[arg-type]
    try:
        with pytest.raises(DetailsUnsupportedError):
            await AppLookupService().details("nodetails", "1")
    finally:
        IntegrationRegistry.clear()
        for plugin in saved.values():
            IntegrationRegistry.register(plugin)


async def test_grocy_and_spoolman_details_through_the_route(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        product = await client.get("/api/v1/lookup/grocy/7/details", headers=h(keys.read))
        spool = await client.get("/api/v1/lookup/spoolman/3/details", headers=h(keys.read))
    assert product.status_code == 200, product.text
    assert (product.json()["title"], product.json()["kind"]) == ("Oat Flakes", "product")
    assert [f["key"] for f in product.json()["fields"]] == [
        "name",
        "product_group",
        "location",
        "stock",
        "barcodes",
    ]
    assert spool.status_code == 200, spool.text
    assert (spool.json()["title"], spool.json()["kind"]) == ("Acme PLA", "spool")
    assert [f["key"] for f in spool.json()["fields"]] == ["vendor", "filament"]
    for r in (product, spool):
        assert r.json()["restricted"] == []
        assert ASSIGNEE not in r.text and "Zed" not in r.text
        assert_no_internal("details", r.text)


@pytest.mark.parametrize(
    ("app", "missing", "denied", "broken", "slow"),
    [
        ("grocy", "MISSING", "DENIED", "BROKEN", "SLOW"),
        ("spoolman", "404", "401", "500", "504"),
    ],
)
async def test_grocy_and_spoolman_details_errors_map_to_fixed_errors(
    hub: Hub,
    caplog: pytest.LogCaptureFixture,
    app: str,
    missing: str,
    denied: str,
    broken: str,
    slow: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    async with hub.running() as (client, keys):
        got = {
            name: await client.get(f"/api/v1/lookup/{app}/{ident}/details", headers=h(keys.read))
            for name, ident in (
                ("missing", missing),
                ("denied", denied),
                ("broken", broken),
                ("slow", slow),
            )
        }
    assert got["missing"].status_code == 404
    for name in ("denied", "broken", "slow"):
        assert got[name].status_code == 502, got[name].text
        assert got[name].json()["detail"] == FAILED
    for r in got.values():
        assert ASSIGNEE not in r.text
        assert_no_internal("details error", r.text)
    assert ASSIGNEE not in caplog.text


async def test_grocy_and_spoolman_details_issue_only_get_requests(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        await client.get("/api/v1/lookup/grocy/7/details", headers=h(keys.read))
        await client.get("/api/v1/lookup/spoolman/3/details", headers=h(keys.read))
        assert hub.router is not None
        methods = {c.request.method for c in hub.router.calls}
    assert methods == {"GET"}


async def test_unknown_app_is_422(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        r = await client.get("/api/v1/lookup/paperless/7/details", headers=h(keys.read))
    assert r.status_code == 422


async def test_kept_details_through_the_route(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        r = await client.get(f"/api/v1/lookup/kept/{BOX_CODE}/details", headers=h(keys.read))
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "container"
    assert r.json()["restricted"] == []
    for secret in (OWNER, KEPT_TOKEN):
        assert secret not in r.text


@pytest.mark.parametrize(("app", "ident"), [("snipeit", "D-1"), ("grocy", "7"), ("spoolman", "3")])
async def test_details_takes_a_gate_slot_and_one_deadline(
    hub: Hub, monkeypatch: pytest.MonkeyPatch, app: str, ident: str
) -> None:
    monkeypatch.setattr(lookup_service_module, "LOOKUP_DEADLINE_S", 0.3)
    async with hub.running() as (client, keys):
        assert hub.router is not None
        hub.router.calls.reset()
        gate = lookup_gate.lookup_gate()
        for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
            await gate.acquire()
        try:
            r = await asyncio.wait_for(
                client.get(f"/api/v1/lookup/{app}/{ident}/details", headers=h(keys.read)),
                timeout=5,
            )
        finally:
            for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
                gate.release()
        waited = len(hub.router.calls)
        # With the slots free again the same request goes through.
        ok = await client.get(f"/api/v1/lookup/{app}/{ident}/details", headers=h(keys.read))
    assert r.status_code == 502
    assert r.json()["detail"] == FAILED
    assert (
        waited == 0
    )  # the deadline ran out while waiting for a slot: the upstream was never asked
    assert ok.status_code == 200
