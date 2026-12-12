# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""List hits carry their public link (#243); a read key sees the web address only.

Harness: ``tests/helpers/web_url_hub.py`` (real Spoolman plugin, respx upstream, fake keys).
"""

from __future__ import annotations

import pytest

from tests.helpers.web_url_hub import (
    GROCY,
    SNIPE,
    SPOOL,
    WEB,
    Hub,
    assert_no_internal,
    h,
    hub,
)

pytestmark = pytest.mark.asyncio

__all__ = ["hub"]

SECRETS = ("snipe-fake-token", "grocy-fake-key")


async def test_hits_link_under_the_web_address(hub: Hub) -> None:
    hub.web("spoolman")
    async with hub.running() as (client, keys):
        r = await client.get("/api/v1/lookup/spoolman", headers=h(keys.read))
    assert r.status_code == 200, r.text
    web = WEB["spoolman"].rstrip("/")
    assert {i["id"]: i["url"] for i in r.json()["items"]} == {
        "3": f"{web}/spool/show/3",
        "2": f"{web}/spool/show/2",
    }


async def test_hits_have_no_link_without_a_web_address(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        r = await client.get("/api/v1/lookup/spoolman", headers=h(keys.read))
    assert r.status_code == 200, r.text
    assert [i["url"] for i in r.json()["items"]] == [None, None]
    assert_no_internal("list", r.text)


async def test_a_search_hit_links_too(hub: Hub) -> None:
    hub.web("spoolman")
    async with hub.running() as (client, keys):
        r = await client.get("/api/v1/lookup/spoolman?q=petg", headers=h(keys.read))
    assert r.status_code == 200, r.text
    urls = [i["url"] for i in r.json()["items"]]
    assert urls == [f"{WEB['spoolman'].rstrip('/')}/spool/show/2"]


async def test_read_key_sees_web_url_not_api_url_or_keys(hub: Hub) -> None:
    hub.web("snipeit", "grocy", "spoolman")
    paths = [
        "/api/v1/lookup/spoolman",
        "/api/v1/lookup/spoolman/3",
        "/api/v1/lookup/snipeit/A-1",
        "/api/v1/lookup/grocy/7",
        "/api/v1/info",
    ]
    async with hub.running() as (client, keys):
        answers = [(p, await client.get(p, headers=h(keys.read))) for p in paths]
        # The settings and status routes are for admins: a read key gets no values from them.
        denied = [
            (p, await client.get(p, headers=h(keys.read)))
            for p in ("/api/v1/settings", "/api/v1/settings/integrations/status")
        ]
    for path, r in answers:
        assert r.status_code == 200, f"{path}: {r.text}"
        for secret in SECRETS:
            assert secret not in r.text, path
        assert_no_internal(path, r.text)
    assert WEB["spoolman"].rstrip("/") in answers[0][1].text
    assert WEB["spoolman"].rstrip("/") in answers[1][1].text
    for path, r in denied:
        assert r.status_code == 403, f"{path}: {r.status_code}"
        for marker in (SNIPE, GROCY, SPOOL, *SECRETS):
            assert marker not in r.text, path
