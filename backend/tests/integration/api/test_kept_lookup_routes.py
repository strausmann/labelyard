# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept lookup routes end to end (1.9.0 P4, #173): item, listing, links, fixed errors.

Harness: ``tests/helpers/web_url_hub.py`` (the real Kept plugin, a fake Kept that fails on any
request that is not a GET, invented keys and addresses).
"""

from __future__ import annotations

import pytest

from tests.helpers.fake_kept import BASE, BOX, BOX_CODE, OWNER, SHELF_CODE, TOKEN
from tests.helpers.web_url_hub import WEB, Hub, h, hub

pytestmark = pytest.mark.asyncio

__all__ = ["hub"]


async def test_item_lookup_links_under_the_web_address(hub: Hub) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        r = await client.get(f"/api/v1/lookup/kept/{BOX_CODE.lower()}", headers=h(keys.read))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["app"] == "kept"
    assert body["name"] == "Box Cables (14 \u00d7 18 \u00d7 10 cm)"
    assert body["url"] == f"{WEB['kept'].rstrip('/')}/l/{BOX_CODE}"
    for secret in (TOKEN, BASE, OWNER):
        assert secret not in r.text


async def test_no_web_address_no_link(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        r = await client.get(f"/api/v1/lookup/kept/{SHELF_CODE}", headers=h(keys.read))
    assert r.status_code == 200, r.text
    assert r.json()["url"] is None
    assert BASE not in r.text


async def test_listing_and_search(hub: Hub) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        listed = await client.get("/api/v1/lookup/kept", headers=h(keys.read))
        found = await client.get("/api/v1/lookup/kept?q=box", headers=h(keys.read))
        kept = hub.kept
    assert listed.status_code == found.status_code == 200
    assert found.json()["items"][0]["id"] == BOX_CODE
    assert found.json()["items"][0]["kind"] == "container"
    assert found.json()["items"][0]["url"].startswith(WEB["kept"].rstrip("/"))
    assert BASE not in found.text and BASE not in listed.text
    assert kept is not None and kept.methods == {"GET"}


async def test_unknown_item_is_404_and_a_failing_kept_is_a_fixed_502(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        missing = await client.get("/api/v1/lookup/kept/ZZZZZ2", headers=h(keys.read))
        assert hub.kept is not None
        hub.kept.fail = {"/api/v1/": 500}
        broken = await client.get(f"/api/v1/lookup/kept/{BOX}", headers=h(keys.read))
    assert missing.status_code == 404
    assert broken.status_code == 502
    assert broken.json()["detail"]["error_code"] == "integration_lookup_failed"
    for text in (missing.text, broken.text):
        assert TOKEN not in text and BASE not in text
