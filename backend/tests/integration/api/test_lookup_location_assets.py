# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``GET /api/v1/lookup/snipeit/loc/{id}/assets`` end to end (1.9.0 P4 Task 10, #236).

Harness: ``tests/helpers/web_url_hub.py`` plus the invented Snipe-IT of
``tests/helpers/fake_snipe_locations.py`` mounted on the hub's router.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from app.integrations.snipeit.plugin import SnipeITAmbiguousLocationError
from app.services import lookup_gate
from app.services import lookup_service as lookup_service_module

from tests.helpers.fake_snipe_locations import FakeSnipeLocations, asset, place
from tests.helpers.web_url_hub import SNIPE, Hub, _key, h, hub

pytestmark = pytest.mark.asyncio

__all__ = ["hub"]

PARENT = place(10, "SH-A01 - Shelf A01")
D03 = place(11, "SH-A01-D03 - Drawer 3")
CODE = "ZZ-ECHO-CODE-77"
FAILED = {
    "error_code": "integration_lookup_failed",
    "error_message": "The integration failed or could not be reached.",
}


def fake(extra: list[dict] | None = None) -> FakeSnipeLocations:
    return FakeSnipeLocations(
        [PARENT, D03, *(extra or [])], [asset(1, PARENT), asset(2, PARENT), asset(3, D03)]
    )


def url(code: str = "SH-A01", query: str = "") -> str:
    return f"/api/v1/lookup/snipeit/loc/{code}/assets{query}"


async def test_a_page_of_assets_with_the_location_and_its_children(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        fake().mount(SNIPE, hub.router)
        r = await client.get(
            url(query="?include_sublocations=true&page_size=2"), headers=h(keys.read)
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["location"]["id"] == "loc:10"
    assert [s["id"] for s in body["sublocations"]] == ["loc:11"]
    assert [i["name"] for i in body["items"]] == ["Laptop 1", "Laptop 2"]
    assert (body["page"], body["page_size"], body["total"], body["truncated"]) == (1, 2, 3, False)
    assert "Zed Canary" not in r.text


async def test_unknown_code_is_404_with_a_fixed_text_and_no_echo(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        fake().mount(SNIPE, hub.router)
        r = await client.get(url(CODE), headers=h(keys.read))
    assert r.status_code == 404
    assert r.json()["detail"]["error_code"] == "location_not_found"
    assert CODE not in r.text


async def test_ambiguous_code_is_409_with_structured_candidates(hub: Hub) -> None:
    dups = [place(300 + i, f"DUP - {i}") for i in range(12)]
    async with hub.running() as (client, keys):
        fake(dups).mount(SNIPE, hub.router)
        r = await client.get(url("DUP"), headers=h(keys.read))
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["error_code"] == "app-lookup-ambiguous"
    assert len(detail["error_detail"]["candidates"]) == 10
    assert detail["error_detail"]["total"] == 12


async def test_candidate_names_come_from_structured_fields_not_exception_text(hub: Hub) -> None:
    boom = SnipeITAmbiguousLocationError(
        "canary-exception-text-91", candidates=[{"id": 4, "name": "Shelf four"}], total=1
    )
    async with hub.running() as (client, keys):
        with patch(
            "app.api.routes.lookup._lookup_service.location_assets",
            new=AsyncMock(side_effect=boom),
        ):
            r = await client.get(url("X1"), headers=h(keys.read))
    assert r.status_code == 409
    assert "canary-exception-text-91" not in r.text
    assert r.json()["detail"]["error_detail"]["candidates"] == [{"id": 4, "name": "Shelf four"}]


async def test_truncated_search_is_422_app_lookup_too_broad_not_502(hub: Hub) -> None:
    many = [place(1000 + i, f"SH-{i}") for i in range(2500)]
    async with hub.running() as (client, keys):
        FakeSnipeLocations(many, []).mount(SNIPE, hub.router)
        r = await client.get(url("SH"), headers=h(keys.read))
    assert r.status_code == 422
    assert r.json()["detail"]["error_code"] == "app-lookup-too-broad"


async def test_assets_route_maps_refused_errors_like_the_item_lookup_route(hub: Hub) -> None:
    dups = [place(300 + i, f"DUP - {i}") for i in range(3)]
    many = [place(1000 + i, f"SH-{i}") for i in range(2500)]
    async with hub.running() as (client, keys):
        FakeSnipeLocations([*dups, *many], []).mount(SNIPE, hub.router)
        for code in ("DUP", "SH"):
            item = await client.get(f"/api/v1/lookup/snipeit/loc:{code}", headers=h(keys.read))
            assets = await client.get(url(code), headers=h(keys.read))
            assert item.status_code == assets.status_code in (409, 422)
            assert item.json() == assets.json()


async def test_not_configured_is_503(hub: Hub, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setenv("LABELYARD_SNIPEIT_URL", "")
    get_settings.cache_clear()
    async with hub.running() as (client, keys):
        r = await client.get(url(), headers=h(keys.read))
    assert r.status_code == 503, r.text


async def test_upstream_5xx_and_timeout_are_502_integration_lookup_failed(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        assert hub.router is not None
        route = hub.router.get(f"{SNIPE}/api/v1/locations")
        route.respond(500, json={"messages": f"trace {SNIPE}"})
        down = await client.get(url(CODE), headers=h(keys.read))
        route.mock(side_effect=httpx.ReadTimeout(f"timed out reading {SNIPE}"))
        slow = await client.get(url(CODE), headers=h(keys.read))
    for r in (down, slow):
        assert r.status_code == 502, r.text
        assert r.json()["detail"] == FAILED
        assert SNIPE not in r.text and CODE not in r.text


async def test_error_bodies_do_not_echo_code(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        fake().mount(SNIPE, hub.router)
        r = await client.get(url(CODE), headers=h(keys.read))
    assert CODE not in r.text


async def test_requires_read_scope(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        fake().mount(SNIPE, hub.router)
        anonymous = await client.get(url())
        ok = await client.get(url(), headers=h(keys.read))
    assert anonymous.status_code == 401
    assert ok.status_code == 200


async def test_inbox_scope_refused(hub: Hub) -> None:
    inbox, _ = await _key(["inbox"])
    async with hub.running() as (client, _keys):
        fake().mount(SNIPE, hub.router)
        r = await client.get(url(), headers=h(inbox))
    assert r.status_code == 403


async def test_get_only(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        f = fake()
        f.mount(SNIPE, hub.router)
        await client.get(url(query="?include_sublocations=true"), headers=h(keys.read))
        posted = await client.post(url(), headers=h(keys.read))
    assert posted.status_code == 405
    assert {c.method for c in f.calls} == {"GET"}


async def test_request_takes_a_gate_slot_and_one_deadline(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lookup_service_module, "LOOKUP_DEADLINE_S", 0.3)
    async with hub.running() as (client, keys):
        f = fake()
        f.mount(SNIPE, hub.router)
        gate = lookup_gate.lookup_gate()
        for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
            await gate.acquire()
        try:
            r = await asyncio.wait_for(client.get(url(), headers=h(keys.read)), timeout=5)
        finally:
            for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
                gate.release()
        waited = len(f.calls)
        ok = await client.get(url(), headers=h(keys.read))
    assert r.status_code == 502 and r.json()["detail"] == FAILED
    assert waited == 0  # the deadline ran out while waiting for a slot
    assert ok.status_code == 200


@pytest.mark.parametrize("code", ["%25", "a%20b", "x%3Fy"])
async def test_a_malformed_code_is_422_without_an_upstream_request(hub: Hub, code: str) -> None:
    async with hub.running() as (client, keys):
        f = fake()
        f.mount(SNIPE, hub.router)
        r = await client.get(url(code), headers=h(keys.read))
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["error_code"] == "location_code_invalid"
    assert detail["error_code"] != "location_not_found"
    assert f.calls == []
