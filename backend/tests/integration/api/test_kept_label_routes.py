# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label over the real routes (1.9.0 P4, #173): defaults, name, QR address, refusal.

Harness: ``tests/helpers/web_url_hub.py`` (the real Kept plugin and a fake Kept that fails on
any request that is not a GET; every host, name and code is invented).
"""

from __future__ import annotations

import pytest

from tests.helpers.fake_kept import BASE, BOX_CODE, DRILL_CODE, SHELF_CODE, TOKEN
from tests.helpers.qr_decode import decode_qr
from tests.helpers.web_url_hub import WEB, Hub, h, hub

pytestmark = pytest.mark.asyncio

__all__ = ["hub"]

DEFAULTS = {
    "content_type": "qr_three_lines",
    "layout_preset": "compact",
    "orientation": "across",
    "medium": "QL 62 mm continuous",
}


@pytest.mark.parametrize(("code", "copies"), [(BOX_CODE, 2), (SHELF_CODE, 1), (DRILL_CODE, 1)])
async def test_lookup_result_carries_label_defaults_for_the_items_kind(
    hub: Hub, code: str, copies: int
) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        r = await client.get(f"/api/v1/lookup/kept/{code}", headers=h(keys.read))
    assert r.status_code == 200, r.text
    assert r.json()["extra"]["label_defaults"] == {**DEFAULTS, "copies": copies}


async def test_the_result_names_the_item_not_its_second_line(hub: Hub) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        r = await client.get(f"/api/v1/lookup/kept/{BOX_CODE}", headers=h(keys.read))
    body = r.json()
    assert body["name"] == "Box Cables (14 \u00d7 18 \u00d7 10 cm)"
    assert body["extra"]["secondary"] == ["Kept 7KQ-4MZ"]


async def test_an_admin_change_of_the_copies_is_answered_by_the_next_lookup(hub: Hub) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        saved = await client.put(
            "/api/v1/settings",
            json={"values": {"integrations.kept.label.container.copies": 4}},
            headers=h(keys.admin),
        )
        assert saved.status_code == 200, saved.text
        r = await client.get(f"/api/v1/lookup/kept/{BOX_CODE}", headers=h(keys.read))
        refused = await client.put(
            "/api/v1/settings",
            json={"values": {"integrations.kept.label.container.copies": 11}},
            headers=h(keys.admin),
        )
    assert r.json()["extra"]["label_defaults"]["copies"] == 4
    assert refused.status_code == 422


async def test_preview_draws_the_web_address_as_the_code(hub: Hub) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        r = await client.post(
            "/api/v1/render/preview",
            json={
                "content_type": "qr_three_lines",
                "tape_mm": 62,
                "orientation": "across",
                "layout_preset": "compact",
                "data": {},
                "item": {"app": "kept", "id": BOX_CODE},
            },
            headers=h(keys.admin),
        )
    assert r.status_code == 200, r.text
    assert decode_qr(r.content) == [f"{WEB['kept'].rstrip('/')}/l/{BOX_CODE}"]


async def test_without_a_web_address_the_print_is_refused_with_a_fixed_text(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        printed = await client.post(
            "/api/v1/print",
            json={
                "content_type": "qr_three_lines",
                "lookup": {"app": "kept", "identifier": BOX_CODE},
            },
            headers=h(keys.admin),
        )
        assert hub.kept is not None
        methods = hub.kept.methods
    assert printed.status_code == 422, printed.text
    for secret in (BASE, TOKEN, BOX_CODE):
        assert secret not in printed.text
    assert methods == {"GET"}


async def test_a_print_with_a_web_address_stores_three_lines_and_no_defaults(hub: Hub) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        printed = await client.post(
            "/api/v1/print",
            json={
                "content_type": "qr_three_lines",
                "lookup": {"app": "kept", "identifier": BOX_CODE},
            },
            headers=h(keys.admin),
        )
        assert printed.status_code == 202, printed.text
        job = await client.get(f"/api/v1/jobs/{printed.json()['job_id']}", headers=h(keys.admin))
    label = job.json()["payload"]["label_data"]
    assert label["qr_payload"] == f"{WEB['kept'].rstrip('/')}/l/{BOX_CODE}"
    assert label["secondary"] == ["Kept 7KQ-4MZ"]
    # The defaults and the item name travel to the client, not into the stored job.
    assert "label_defaults" not in label and "item_name" not in label
