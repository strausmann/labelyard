# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label over the real routes (1.9.0 P4, #173): defaults, name, QR address, refusal.

Harness: ``tests/helpers/web_url_hub.py`` (the real Kept plugin and a fake Kept that fails on
any request that is not a GET; every host, name and code is invented).
"""

from __future__ import annotations

import pytest

from tests.helpers.fake_kept import BASE, BOX, BOX_CODE, DRILL_CODE, SHELF_CODE, TOKEN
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


@pytest.mark.parametrize(
    ("code", "kind", "copies"),
    [(BOX_CODE, "container", 2), (SHELF_CODE, "place", 1), (DRILL_CODE, "thing", 1)],
)
async def test_lookup_result_carries_label_defaults_for_the_items_kind(
    hub: Hub, code: str, kind: str, copies: int
) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        r = await client.get(f"/api/v1/lookup/kept/{code}", headers=h(keys.read))
    assert r.status_code == 200, r.text
    assert r.json()["extra"]["label_defaults"] == {
        **DEFAULTS,
        "kind": kind,
        "copies": copies,
    }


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


async def test_without_a_web_address_every_print_path_answers_web_address_required(
    hub: Hub,
) -> None:
    fixed = "Kept needs its public web address before labels can be printed."
    async with hub.running() as (client, keys):
        looked = await client.get(f"/api/v1/lookup/kept/{BOX_CODE}", headers=h(keys.read))
        printed = await client.post(
            "/api/v1/print",
            json={
                "content_type": "qr_three_lines",
                "lookup": {"app": "kept", "identifier": BOX_CODE},
            },
            headers=h(keys.admin),
        )
        preview = await client.post(
            "/api/v1/render/preview",
            json={
                "content_type": "qr_three_lines",
                "tape_mm": 62,
                "data": {},
                "item": {"app": "kept", "id": BOX_CODE},
            },
            headers=h(keys.admin),
        )
        checked = await client.post(
            "/api/v1/render/check",
            json={
                "tape_mm": 62,
                "items": [
                    {
                        "content_type": "qr_three_lines",
                        "lookup": {"app": "kept", "identifier": BOX_CODE},
                    }
                ],
            },
            headers=h(keys.read),
        )
        assert hub.kept is not None
        methods = hub.kept.methods
    # A read works, and says in advance that a print will be refused.
    assert looked.status_code == 200
    assert looked.json()["extra"]["label_blocked"] == "web_address_required"
    for refused in (printed, preview):
        assert refused.status_code == 422, refused.text
        body = refused.json()
        detail = body.get("detail", body)  # the print answers flat, the preview under detail
        assert detail["error_code"] == "web_address_required"
        assert detail["error_message"].startswith(fixed)
        assert "Settings > Integrations > Kept" in detail["error_message"]
    verdict = checked.json()["results"][0]
    assert (verdict["ok"], verdict["error_code"]) == (False, "web_address_required")
    for text in (printed.text, preview.text, checked.text):
        for secret in (BASE, TOKEN, BOX_CODE):
            assert secret not in text
    assert methods == {"GET"}


async def test_with_a_web_address_the_lookup_is_not_blocked(hub: Hub) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        r = await client.get(f"/api/v1/lookup/kept/{BOX_CODE}", headers=h(keys.read))
    assert "label_blocked" not in r.json()["extra"]


async def _lookup_then_print(client, keys, identifier: str) -> tuple[dict, int]:
    """The flow of the print dialog: look up, take the defaults' content type, print."""
    looked = await client.get(f"/api/v1/lookup/kept/{identifier}", headers=h(keys.read))
    assert looked.status_code == 200, looked.text
    defaults = looked.json()["extra"]["label_defaults"]
    printed = await client.post(
        "/api/v1/print",
        json={
            "content_type": defaults["content_type"],
            "lookup": {"app": "kept", "identifier": identifier},
        },
        headers=h(keys.admin),
    )
    return defaults, printed.status_code


async def test_items_with_fewer_lines_print_with_their_own_defaults(hub: Hub) -> None:
    """A container without brand and model, an Unplaced thing, a top-level place and an item
    without a code: each prints with 202 under the content type its defaults name."""
    from tests.helpers.fake_kept import DRILL, GARAGE_CODE, PENDING

    hub.web("kept")
    async with hub.running() as (client, keys):
        assert hub.kept is not None
        hub.kept.things[BOX] = {**hub.kept.things[BOX], "brand": None, "model": None}
        hub.kept.things[DRILL] = {**hub.kept.things[DRILL], "path": []}
        got = {
            "container_no_brand": await _lookup_then_print(client, keys, BOX_CODE),
            "unplaced_thing": await _lookup_then_print(client, keys, DRILL_CODE),
            "top_level_place": await _lookup_then_print(client, keys, GARAGE_CODE),
            "no_code": await _lookup_then_print(client, keys, PENDING),
        }
    assert {name: status for name, (_d, status) in got.items()} == dict.fromkeys(got, 202)
    assert got["container_no_brand"][0]["content_type"] == "qr_two_lines"
    assert got["unplaced_thing"][0]["content_type"] == "qr_two_lines"
    assert got["top_level_place"][0]["content_type"] == "qr_two_lines"
    assert got["no_code"][0]["content_type"] == "qr_two_lines"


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


async def test_a_text_layout_prints_without_a_web_address_and_a_qr_layout_does_not(
    hub: Hub,
) -> None:
    async with hub.running() as (client, keys):
        text = await client.post(
            "/api/v1/print",
            json={
                "content_type": "text_two_lines",
                "lookup": {"app": "kept", "identifier": BOX_CODE},
            },
            headers=h(keys.admin),
        )
        qr = await client.post(
            "/api/v1/print",
            json={
                "content_type": "qr_two_lines",
                "lookup": {"app": "kept", "identifier": BOX_CODE},
            },
            headers=h(keys.admin),
        )
    assert text.status_code == 202, text.text
    assert qr.status_code == 422
    assert qr.json()["error_code"] == "web_address_required"
