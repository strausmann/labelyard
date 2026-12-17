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
    "style": "kept",
    "classic_content_type": "qr_three_lines",
    "classic_layout_preset": "compact",
    "orientation": "auto",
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
    defaults = r.json()["extra"]["label_defaults"]
    assert defaults.pop("sources")  # what each line holds: its own test below
    defaults.pop("note")  # the container remark: its own test below
    assert defaults == {**DEFAULTS, "kind": kind, "copies": copies, "has_facts": True}


async def test_the_lookup_of_a_thing_with_a_pending_short_id_says_it_has_no_facts(
    hub: Hub,
) -> None:
    """The route answers the hub's own flag: the dialog never has to guess it from line 3."""
    from tests.helpers.fake_kept import PENDING

    hub.web("kept")
    async with hub.running() as (client, keys):
        r = await client.get(f"/api/v1/lookup/kept/{PENDING}", headers=h(keys.read))
    assert r.status_code == 200, r.text
    assert r.json()["extra"]["label_defaults"]["has_facts"] is False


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
    # ...and which variants: only those that draw the address (the bare code prints without one).
    assert looked.json()["extra"]["label_blocked_for"] == "address"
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


async def test_the_lookup_answer_names_which_variants_need_the_address(hub: Hub) -> None:
    """The lookup stays an advice: it says the variants that draw the address are blocked, and the
    print dialog blocks only where the chosen printer's variant is one of them (ADR 0090)."""
    async with hub.running() as (client, keys):
        looked = await client.get(f"/api/v1/lookup/kept/{BOX_CODE}", headers=h(keys.read))
    extra = looked.json()["extra"]
    assert looked.status_code == 200
    assert (extra["label_blocked"], extra["label_blocked_for"]) == (
        "web_address_required",
        "address",
    )


async def test_with_a_web_address_the_lookup_is_not_blocked(hub: Hub) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        r = await client.get(f"/api/v1/lookup/kept/{BOX_CODE}", headers=h(keys.read))
    assert "label_blocked" not in r.json()["extra"]
    assert "label_blocked_for" not in r.json()["extra"]


async def _lookup_then_print(client, keys, identifier: str) -> tuple[dict, int]:
    """The flow of the print dialog: look up, take the defaults' content type, print."""
    looked = await client.get(f"/api/v1/lookup/kept/{identifier}", headers=h(keys.read))
    assert looked.status_code == 200, looked.text
    defaults = looked.json()["extra"]["label_defaults"]
    printed = await client.post(
        "/api/v1/print",
        json={
            "content_type": defaults["classic_content_type"],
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
    assert got["container_no_brand"][0]["classic_content_type"] == "qr_two_lines"
    assert got["unplaced_thing"][0]["classic_content_type"] == "qr_two_lines"
    assert got["top_level_place"][0]["classic_content_type"] == "qr_two_lines"
    assert got["no_code"][0]["classic_content_type"] == "qr_two_lines"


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


# -- the sources of each line; an item added without a layout or copies (Task 20 review) --


async def test_the_defaults_name_where_each_line_comes_from(hub: Hub) -> None:
    from tests.helpers.fake_kept import SHELF_CODE

    hub.web("kept")
    async with hub.running() as (client, keys):
        box = await client.get(f"/api/v1/lookup/kept/{BOX_CODE}", headers=h(keys.read))
        shelf = await client.get(f"/api/v1/lookup/kept/{SHELF_CODE}", headers=h(keys.read))
        drill = await client.get(f"/api/v1/lookup/kept/{DRILL_CODE}", headers=h(keys.read))
    web = WEB["kept"].rstrip("/")

    def rows(r) -> list[tuple[str, str, str | None]]:
        return [
            (row["line"], row["source"], row["value"])
            for row in r.json()["extra"]["label_defaults"]["sources"]
        ]

    assert rows(box) == [
        ("qr", "address", f"{web}/l/{BOX_CODE}"),
        ("line_1", "name", "Box Cables (14 \u00d7 18 \u00d7 10 cm)"),
        ("line_2", "brand_model", "Acme Stackbox 14"),
        ("line_3", "code", "Kept 7KQ-4MZ"),
    ]
    assert rows(shelf) == [
        ("qr", "address", f"{web}/l/{SHELF_CODE}"),
        ("line_1", "name", "Shelf 2"),
        ("line_2", "place_path", "Garage"),
        ("line_3", "code", "Kept 6TV-3WX"),
    ]
    assert rows(drill) == [
        ("qr", "address", f"{web}/l/{DRILL_CODE}"),
        ("line_1", "name", "Cordless Drill"),
        ("line_2", "place_path", "Garage \u203a Shelf 2"),
        ("line_3", "code", "Kept 3FH-T9Z"),
    ]


@pytest.mark.parametrize(("code", "copies"), [(BOX_CODE, 2), (SHELF_CODE, 1), (DRILL_CODE, 1)])
async def test_an_item_added_without_layout_or_copies_takes_the_defaults_of_its_kind(
    hub: Hub, code: str, copies: int
) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        added = await client.post(
            "/api/v1/inbox/items",
            json={"items": [{"lookup": {"app": "kept", "identifier": code}}]},
            headers=h(keys.admin),
        )
        assert added.status_code == 200, added.text
        inbox = await client.get("/api/v1/inbox", headers=h(keys.admin))
    line = inbox.json()["items"][0]
    assert line["layout"] == {
        "kind": "kept_style",
        "style": "kept",
        "orientation": "auto",
    }  # the kind's own style
    assert line["copies"] == copies


async def test_the_settings_of_the_kind_decide_the_copies_of_an_added_item(hub: Hub) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        saved = await client.put(
            "/api/v1/settings",
            json={"values": {"integrations.kept.label.container.copies": 5}},
            headers=h(keys.admin),
        )
        assert saved.status_code == 200, saved.text
        await client.post(
            "/api/v1/inbox/items",
            json={"items": [{"lookup": {"app": "kept", "identifier": BOX_CODE}}]},
            headers=h(keys.admin),
        )
        inbox = await client.get("/api/v1/inbox", headers=h(keys.admin))
    assert inbox.json()["items"][0]["copies"] == 5


async def test_what_the_caller_sends_wins_over_the_defaults(hub: Hub) -> None:
    hub.web("kept")
    async with hub.running() as (client, keys):
        await client.post(
            "/api/v1/inbox/items",
            json={
                "items": [
                    {
                        "lookup": {"app": "kept", "identifier": BOX_CODE},
                        "copies": 3,
                        "layout": {"kind": "content_type", "content_type": "qr_one_line"},
                    }
                ]
            },
            headers=h(keys.admin),
        )
        inbox = await client.get("/api/v1/inbox", headers=h(keys.admin))
    line = inbox.json()["items"][0]
    assert (line["copies"], line["layout"]["content_type"]) == (3, "qr_one_line")


async def test_an_item_without_layout_and_without_defaults_is_refused(hub: Hub) -> None:
    """No layout and no lookup to take one from: refused, naming the item (no silent guess)."""
    hub.web("kept")
    async with hub.running() as (client, keys):
        refused = await client.post(
            "/api/v1/inbox/items",
            json={"items": [{"data": {"title": "x", "primary_id": "y"}}]},
            headers=h(keys.admin),
        )
    assert refused.status_code == 422, refused.text


async def test_a_quick_add_while_kept_is_down_is_a_503_not_a_client_error(hub: Hub) -> None:
    """The client sends no layout for Kept; with Kept unreachable the hub cannot know the default.
    That is a transient condition: 503 with Retry-After, never a 422."""
    hub.web("kept")
    async with hub.running() as (client, keys):
        assert hub.kept is not None
        hub.kept.fail["/api/v1"] = 503
        down = await client.post(
            "/api/v1/inbox/items",
            json={
                "items": [
                    {
                        "lookup": {"app": "kept", "identifier": BOX_CODE},
                        "data": {"title": "Box", "primary_id": "x"},
                    }
                ]
            },
            headers=h(keys.admin),
        )
        # With a layout and copies the line is still parked from its display data.
        parked = await client.post(
            "/api/v1/inbox/items",
            json={
                "items": [
                    {
                        "lookup": {"app": "kept", "identifier": BOX_CODE},
                        "data": {"title": "Box", "primary_id": "x"},
                        "layout": {"kind": "content_type", "content_type": "qr_two_lines"},
                        "copies": 1,
                    }
                ]
            },
            headers=h(keys.admin),
        )
    assert down.status_code == 503, down.text
    assert down.json()["detail"]["error_code"] == "integration_unavailable"
    assert "retry-after" in {k.lower() for k in down.headers}
    assert parked.status_code == 200, parked.text


async def test_only_a_container_label_carries_the_place_left_off_note(hub: Hub) -> None:
    from tests.helpers.fake_kept import SHELF_CODE

    hub.web("kept")
    async with hub.running() as (client, keys):
        notes = {}
        for code in (BOX_CODE, SHELF_CODE, DRILL_CODE):
            r = await client.get(f"/api/v1/lookup/kept/{code}", headers=h(keys.read))
            notes[code] = r.json()["extra"]["label_defaults"]["note"]
    assert notes == {BOX_CODE: "place_left_off", SHELF_CODE: None, DRILL_CODE: None}


def _down_body(app: str, **extra: object) -> dict:
    return {
        "items": [
            {
                "lookup": {"app": app, "identifier": BOX_CODE},
                "data": {"title": "Box", "primary_id": "x"},
                **extra,
            }
        ]
    }


async def test_kept_down_with_a_layout_but_no_copies_is_a_503_not_a_line_of_one(hub: Hub) -> None:
    """The default copies of the kind (2 for a box) cannot be known while Kept is down."""
    hub.web("kept")
    layout = {"kind": "content_type", "content_type": "qr_two_lines"}
    async with hub.running() as (client, keys):
        assert hub.kept is not None
        hub.kept.fail["/api/v1"] = 503
        refused = await client.post(
            "/api/v1/inbox/items", json=_down_body("kept", layout=layout), headers=h(keys.admin)
        )
        parked = await client.post(
            "/api/v1/inbox/items",
            json=_down_body("kept", layout=layout, copies=2),
            headers=h(keys.admin),
        )
        inbox = await client.get("/api/v1/inbox", headers=h(keys.admin))
    assert refused.status_code == 503, refused.text
    assert refused.json()["detail"]["error_code"] == "integration_unavailable"
    assert "retry-after" in {k.lower() for k in refused.headers}
    assert parked.status_code == 200, parked.text
    assert [line["copies"] for line in inbox.json()["items"]] == [2]  # only the explicit one


async def test_an_app_without_defaults_and_no_layout_is_a_422_straight_away(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Grocy has no default to wait for: no layout is the caller's error, up or down."""
    from app.services.errors import LookupFailedError

    async def down(*_args: object, **_kwargs: object) -> None:
        raise LookupFailedError("down")

    monkeypatch.setattr("app.api.routes.inbox.lookup_snapshot", down)
    hub.web("kept")
    async with hub.running() as (client, keys):
        refused = await client.post(
            "/api/v1/inbox/items", json=_down_body("grocy"), headers=h(keys.admin)
        )
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["error_code"] == "invalid_request"
