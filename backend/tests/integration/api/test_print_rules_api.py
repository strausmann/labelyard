# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The rules admin API (P3 Task 13, spec 7.6): reading, the default, rules and their order."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from app.inbox.rules import MAX_RULES

from tests.integration.api.inbox_support import Hub
from tests.integration.api.rules_support import (
    BASE,
    LAYOUT,
    PAGE,
    TAPE,
    add_printer,
    add_sheet_type,
    decision,
    rule_body,
    seed_rules,
    stored_default_version,
    stored_positions,
    table_counts,
)

pytestmark = pytest.mark.asyncio

SECRET = "secret-name-never-echoed"


def _detail(response: Any) -> dict[str, Any]:
    detail: dict[str, Any] = response.json()["detail"]
    return detail


async def _admin(hub: Hub) -> dict[str, str]:
    return await hub.make_key("admin")


async def _grocy(hub: Hub, headers: dict[str, str]) -> dict[str, Any]:
    response = await hub.client.get(BASE, headers=headers)
    assert response.status_code == 200, response.text
    [grocy] = [i for i in response.json()["integrations"] if i["integration"] == "grocy"]
    return dict(grocy)


async def _add(hub: Hub, headers: dict[str, str], version: int, **rule: Any) -> Any:
    return await hub.client.post(
        f"{BASE}/grocy/rules", json={"version": version, "rule": rule_body(**rule)}, headers=headers
    )


# --- reading ---------------------------------------------------------------------------------


async def test_get_returns_the_whole_page_in_one_answer(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    response = await inbox_hub.client.get(BASE, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["layout_kinds"] == ["content_type", "kept_style"]
    grocy = await _grocy(inbox_hub, headers)
    assert grocy["display_name"] == "Grocy"
    assert grocy["preset"] is True
    assert grocy["version"] == 0
    assert grocy["rules"] == []
    assert grocy["default"]["target"] == "inbox"
    assert grocy["layouts"] == [
        "qr_only",
        "qr_one_line",
        "qr_two_lines",
        "qr_three_lines",
    ]
    props = {p["name"]: p for p in grocy["properties"]}
    assert set(props) == {"label_type", "name", "entity_id"}
    assert props["label_type"]["choices"] == [
        "product",
        "stock_entry",
        "chore",
        "battery",
        "recipe",
    ]
    assert props["label_type"]["type"] == "enum"


async def test_get_offers_only_operators_that_can_match(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    props = {p["name"]: p for p in (await _grocy(inbox_hub, headers))["properties"]}
    name_ops = {o["name"] for o in props["name"]["operators"]}
    # Grocy never delivers a blank name, so "is not set" can never match
    assert "is_not_set" not in name_ops
    assert {"is", "contains", "starts_with", "is_set", "is_one_of"} <= name_ops
    id_ops = {o["name"] for o in props["entity_id"]["operators"]}
    assert "is_not_set" not in id_ops  # a missing number matches no operator
    assert {"is", "lt", "ge", "is_set"} <= id_ops
    kinds = {o["name"]: o["value"] for o in props["name"]["operators"]}
    assert kinds["is_set"] == "none"
    assert kinds["is_one_of"] == "list"
    assert kinds["contains"] == "one"


async def test_get_flags_unreachable_rules(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    first = await _add(inbox_hub, headers, 0, name="Everything", conditions=[])
    assert first.status_code == 201, first.text
    second = await _add(inbox_hub, headers, first.json()["version"], name="Never")
    assert second.status_code == 201, second.text
    grocy = await _grocy(inbox_hub, headers)
    assert [(r["name"], r["unreachable"]) for r in grocy["rules"]] == [
        ("Everything", False),
        ("Never", True),
    ]


# --- the default -----------------------------------------------------------------------------


async def test_put_default_replaces_it_and_clears_preset(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer(TAPE)
    response = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 0, "decision": decision(target="print_now", printer=TAPE, copies=2)},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["preset"], body["version"]) == (False, 1)
    assert body["default"]["printer"] == TAPE
    assert (await _grocy(inbox_hub, headers))["default"]["copies"] == 2


async def test_stale_version_is_409_with_current_version(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    ok = await inbox_hub.client.put(
        f"{BASE}/grocy/default", json={"version": 0, "decision": decision()}, headers=headers
    )
    assert ok.status_code == 200
    stale = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 0, "decision": decision(copies=5)},
        headers=headers,
    )
    assert stale.status_code == 409, stale.text
    assert _detail(stale)["error_code"] == "rules_changed"
    assert _detail(stale)["error_detail"] == {"version": 1}
    assert (await _grocy(inbox_hub, headers))["default"]["copies"] == 1  # the loser wrote nothing
    assert await stored_default_version("grocy") == 1


async def test_default_must_not_be_skip(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    response = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 0, "decision": {"kind": "skip"}},
        headers=headers,
    )
    assert response.status_code == 422
    assert await stored_default_version("grocy") is None


async def test_default_needs_target_and_layout_resolvable(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    for bad in (
        {"layout": LAYOUT},  # no target
        {"target": "inbox"},  # no layout
        decision(layout={"kind": "content_type", "content_type": "qr_unknown"}),
        decision(layout={"kind": "content_type", "content_type": "text_one_line"}),  # not offered
    ):
        response = await inbox_hub.client.put(
            f"{BASE}/grocy/default", json={"version": 0, "decision": bad}, headers=headers
        )
        assert response.status_code == 422, (bad, response.text)
    assert await stored_default_version("grocy") is None


async def test_default_refuses_unregistered_layout_kind_and_cut(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    kind = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={
            "version": 0,
            "decision": decision(layout={"kind": "catalogue", "content_type": "x"}),
        },
        headers=headers,
    )
    assert (kind.status_code, _detail(kind)["error_code"]) == (422, "layout_kind_not_supported")
    cut = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 0, "decision": decision(cut="half")},
        headers=headers,
    )
    assert (cut.status_code, _detail(cut)["error_code"]) == (422, "cut_not_supported")


async def test_default_refuses_unknown_printer_and_sheet_type(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    printer = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 0, "decision": decision(printer="no-such-printer")},
        headers=headers,
    )
    assert printer.status_code == 422
    assert _detail(printer)["error_detail"] == {"field": "decision.printer"}
    await add_printer(PAGE, backend="ipp")
    sheet = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 0, "decision": decision(printer=PAGE, sheet_type="no-such-type")},
        headers=headers,
    )
    assert sheet.status_code == 422
    assert _detail(sheet)["error_detail"] == {"field": "decision.sheet_type"}


async def test_archived_sheet_type_is_refused_for_new_writes(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer(PAGE, backend="ipp")
    await add_sheet_type("old-type", archived=True)
    response = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={
            "version": 0,
            "decision": decision(target="print_now", printer=PAGE, sheet_type="old-type"),
        },
        headers=headers,
    )
    assert response.status_code == 422, response.text
    assert _detail(response)["error_code"] == "sheet_type_archived"


async def test_stored_archived_sheet_type_may_stay_when_unchanged(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer(PAGE, backend="ipp")
    await add_sheet_type("old-type")
    body = decision(target="print_now", printer=PAGE, sheet_type="old-type")
    ok = await inbox_hub.client.put(
        f"{BASE}/grocy/default", json={"version": 0, "decision": body}, headers=headers
    )
    assert ok.status_code == 200, ok.text
    from datetime import UTC, datetime

    import app.db.engine as engine_module
    from app.models.sheet import SheetType
    from sqlalchemy import update

    async with engine_module.async_session() as s:
        await s.execute(update(SheetType).values(archived_at=datetime.now(UTC)))
        await s.commit()
    again = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 1, "decision": {**body, "copies": 3}},
        headers=headers,
    )
    assert again.status_code == 200, again.text  # the same stored type is not a new write


async def test_print_now_on_a_page_printer_needs_a_sheet_type(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer(PAGE, backend="ipp")
    response = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 0, "decision": decision(target="print_now", printer=PAGE)},
        headers=headers,
    )
    assert response.status_code == 422
    assert _detail(response)["error_code"] == "sheet_type_required"
    # parking on a page printer needs none
    parked = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 0, "decision": decision(printer=PAGE)},
        headers=headers,
    )
    assert parked.status_code == 200, parked.text


# --- rules -----------------------------------------------------------------------------------


async def test_create_rule_appends_and_creates_the_version_row(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    assert await stored_default_version("grocy") is None
    response = await _add(inbox_hub, headers, 0)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["version"], body["preset"]) == (1, True)  # still the preset default
    [created] = body["rules"]
    assert (created["position"], created["name"], created["source"]) == (0, "Chores", "user")
    assert created["enabled"] is True
    assert await stored_default_version("grocy") == 1
    second = await _add(inbox_hub, headers, 1, name="B")
    assert [r["name"] for r in second.json()["rules"]] == ["Chores", "B"]


async def test_create_rule_inserts_at_a_position(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await _add(inbox_hub, headers, 0, name="A")
    await _add(inbox_hub, headers, 1, name="B")
    response = await inbox_hub.client.post(
        f"{BASE}/grocy/rules",
        json={"version": 2, "rule": rule_body(name="First", position=0)},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    assert [(r["name"], r["position"]) for r in response.json()["rules"]] == [
        ("First", 0),
        ("A", 1),
        ("B", 2),
    ]


async def test_create_rule_validation_refusals(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    cond = {"property": "label_type", "op": "is", "value": "chore"}
    bad_rules: list[dict[str, Any]] = [
        {"conditions": [{**cond, "property": "colour"}]},  # unknown property
        {"conditions": [{**cond, "op": "contains"}]},  # operator not for an enum
        {"conditions": [{**cond, "value": "nonsense"}]},  # not a choice
        {"conditions": [{**cond, "value": 5}]},  # wrong value type
        {"conditions": [{"property": "entity_id", "op": "gt", "value": "7"}]},
        {"conditions": [{"property": "name", "op": "is_one_of", "value": ["x"] * 51}]},
        {"conditions": [{"property": "name", "op": "contains", "value": "x" * 121}]},
        {"conditions": [cond] * 9},  # more than eight
        {"outcome": {"kind": "print", "decisions": []}},
        {"outcome": {"kind": "print", "decisions": [{"target": "inbox"}] * 5}},
        {"outcome": {"kind": "print", "decisions": [{"target": "inbox", "cut": "half"}]}},
        {
            "outcome": {
                "kind": "print",
                "decisions": [{"target": "inbox", "layout": {"kind": "other"}}],
            }
        },
        {"outcome": {"kind": "print", "decisions": [{"target": "inbox", "printer": "nope"}]}},
    ]
    for bad in bad_rules:
        response = await _add(inbox_hub, headers, 0, **bad)
        assert response.status_code == 422, (bad, response.text)
    assert await table_counts() == (0, 0)


async def test_rule_print_now_on_page_printer_resolves_against_the_default(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer(PAGE, backend="ipp")
    await add_sheet_type("sheet-a")
    no_sheet = {"kind": "print", "decisions": [{"target": "print_now", "printer": PAGE}]}
    response = await _add(inbox_hub, headers, 0, outcome=no_sheet)
    assert response.status_code == 422
    assert _detail(response)["error_code"] == "sheet_type_required"
    own = {
        "kind": "print",
        "decisions": [{"target": "print_now", "printer": PAGE, "sheet_type": "sheet-a"}],
    }
    assert (await _add(inbox_hub, headers, 0, outcome=own)).status_code == 201
    # a null printer inherits the default's printer and sheet type together
    await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={
            "version": 1,
            "decision": decision(target="print_now", printer=PAGE, sheet_type="sheet-a"),
        },
        headers=headers,
    )
    inherit = {"kind": "print", "decisions": [{"target": "print_now"}]}
    assert (await _add(inbox_hub, headers, 2, outcome=inherit)).status_code == 201


async def test_skip_rule_is_allowed(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    response = await _add(inbox_hub, headers, 0, outcome={"kind": "skip"})
    assert response.status_code == 201, response.text
    assert response.json()["rules"][0]["outcome"] == {"kind": "skip"}


async def test_more_than_the_rule_limit_is_refused(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await seed_rules("grocy", MAX_RULES)
    response = await _add(inbox_hub, headers, 0)
    assert response.status_code == 422, response.text
    assert _detail(response)["error_code"] == "too_many_rules"
    assert await table_counts() == (MAX_RULES, 0)


async def test_create_stale_is_409(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await _add(inbox_hub, headers, 0)
    stale = await _add(inbox_hub, headers, 0, name="Late")
    assert stale.status_code == 409
    assert _detail(stale)["error_detail"] == {"version": 1}
    assert (await table_counts())[0] == 1


async def test_patch_changes_given_fields_only(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    created = (await _add(inbox_hub, headers, 0)).json()
    rule_id = created["rules"][0]["id"]
    response = await inbox_hub.client.patch(
        f"{BASE}/grocy/rules/{rule_id}",
        json={"version": 1, "rule": {"enabled": False, "name": None}},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    [rule] = response.json()["rules"]
    assert (rule["enabled"], rule["name"]) == (False, None)
    assert rule["conditions"] == created["rules"][0]["conditions"]  # untouched
    assert response.json()["version"] == 2


async def test_patch_validates_the_resulting_rule_and_moves(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await _add(inbox_hub, headers, 0, name="A")
    second = (await _add(inbox_hub, headers, 1, name="B")).json()
    b_id = second["rules"][1]["id"]
    bad = await inbox_hub.client.patch(
        f"{BASE}/grocy/rules/{b_id}",
        json={"version": 2, "rule": {"conditions": [{"property": "x", "op": "is", "value": 1}]}},
        headers=headers,
    )
    assert bad.status_code == 422
    assert await stored_default_version("grocy") == 2
    moved = await inbox_hub.client.patch(
        f"{BASE}/grocy/rules/{b_id}", json={"version": 2, "rule": {"position": 0}}, headers=headers
    )
    assert moved.status_code == 200, moved.text
    assert [r["name"] for r in moved.json()["rules"]] == ["B", "A"]


async def test_patch_stale_and_unknown_rule(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    rule_id = (await _add(inbox_hub, headers, 0)).json()["rules"][0]["id"]
    stale = await inbox_hub.client.patch(
        f"{BASE}/grocy/rules/{rule_id}",
        json={"version": 0, "rule": {"enabled": False}},
        headers=headers,
    )
    assert stale.status_code == 409
    assert (await _grocy(inbox_hub, headers))["rules"][0]["enabled"] is True
    missing = await inbox_hub.client.patch(
        f"{BASE}/grocy/rules/{uuid4()}",
        json={"version": 1, "rule": {"enabled": False}},
        headers=headers,
    )
    assert (missing.status_code, _detail(missing)["error_code"]) == (404, "rule_not_found")


async def test_delete_compacts_positions(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    ids = await seed_rules("grocy", 4, version=1)
    response = await inbox_hub.client.delete(
        f"{BASE}/grocy/rules/{ids[1]}", params={"version": 1}, headers=headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2
    assert [r["id"] for r in response.json()["rules"]] == [str(i) for i in (ids[0], ids[2], ids[3])]
    assert await stored_positions("grocy") == [
        (str(i), n) for n, i in enumerate((ids[0], ids[2], ids[3]))
    ]


async def test_delete_stale_and_unknown(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    ids = await seed_rules("grocy", 2, version=3)
    stale = await inbox_hub.client.delete(
        f"{BASE}/grocy/rules/{ids[0]}", params={"version": 2}, headers=headers
    )
    assert stale.status_code == 409
    assert _detail(stale)["error_detail"] == {"version": 3}
    assert (await table_counts())[0] == 2
    missing = await inbox_hub.client.delete(
        f"{BASE}/grocy/rules/{uuid4()}", params={"version": 3}, headers=headers
    )
    assert missing.status_code == 404
    no_version = await inbox_hub.client.delete(f"{BASE}/grocy/rules/{ids[0]}", headers=headers)
    assert no_version.status_code == 422


# --- order -----------------------------------------------------------------------------------


async def test_order_reorders_and_bumps_the_version(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    ids = await seed_rules("grocy", 3, version=1)
    wanted = [ids[2], ids[0], ids[1]]
    response = await inbox_hub.client.put(
        f"{BASE}/grocy/order",
        json={"version": 1, "ids": [str(i) for i in wanted]},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2
    assert [r["id"] for r in response.json()["rules"]] == [str(i) for i in wanted]
    assert await stored_positions("grocy") == [(str(i), n) for n, i in enumerate(wanted)]


async def test_order_must_name_every_rule_once(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    ids = await seed_rules("grocy", 3, version=1)
    for bad in (
        [ids[0], ids[1]],  # one missing
        [ids[0], ids[1], ids[1]],  # a duplicate
        [ids[0], ids[1], ids[2], ids[0]],  # too many
        [ids[0], ids[1], uuid4()],  # a stranger
        [],
    ):
        response = await inbox_hub.client.put(
            f"{BASE}/grocy/order",
            json={"version": 1, "ids": [str(i) for i in bad]},
            headers=headers,
        )
        assert response.status_code == 422, (bad, response.text)
    assert await stored_default_version("grocy") == 1  # nothing was bumped
    assert [i for i, _ in await stored_positions("grocy")] == [str(i) for i in ids]


async def test_order_stale_second_admin_loses(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    ids = await seed_rules("grocy", 3, version=1)
    first = [ids[1], ids[0], ids[2]]
    second = [ids[2], ids[1], ids[0]]
    a = await inbox_hub.client.put(
        f"{BASE}/grocy/order", json={"version": 1, "ids": [str(i) for i in first]}, headers=headers
    )
    b = await inbox_hub.client.put(
        f"{BASE}/grocy/order", json={"version": 1, "ids": [str(i) for i in second]}, headers=headers
    )
    assert (a.status_code, b.status_code) == (200, 409)
    assert [i for i, _ in await stored_positions("grocy")] == [str(i) for i in first]


# Pins existing behaviour (no counter-run); still guards a future removal of the write lock.
async def test_two_writes_at_once_with_one_version_leave_exactly_one_winner(inbox_hub) -> None:
    """The write lock serialises them: one commits and bumps, the other sees the new version."""
    import asyncio

    headers = await _admin(inbox_hub)
    ids = await seed_rules("grocy", 2, version=1)
    swapped = [str(ids[1]), str(ids[0])]

    reorder, create = await asyncio.gather(
        inbox_hub.client.put(
            f"{BASE}/grocy/order", json={"version": 1, "ids": swapped}, headers=headers
        ),
        _add(inbox_hub, headers, 1, name="Racing"),
    )

    assert sorted((reorder.status_code, create.status_code)) in ([200, 409], [201, 409]), (
        reorder.text,
        create.text,
    )
    loser = reorder if reorder.status_code == 409 else create
    assert _detail(loser)["error_code"] == "rules_changed"
    assert _detail(loser)["error_detail"]["version"] == 2  # exactly one bump happened
    assert (await _grocy(inbox_hub, headers))["version"] == 2


# --- guards ----------------------------------------------------------------------------------


async def test_unknown_integration_is_404(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    for method, path, body in (
        ("PUT", "nope/default", {"version": 0, "decision": decision()}),
        ("POST", "nope/rules", {"version": 0, "rule": rule_body()}),
        ("PUT", "nope/order", {"version": 0, "ids": []}),
    ):
        response = await inbox_hub.client.request(
            method, f"{BASE}/{path}", json=body, headers=headers
        )
        assert (response.status_code, _detail(response)["error_code"]) == (
            404,
            "integration_not_found",
        )


async def test_validation_errors_name_field_paths_only(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    response = await inbox_hub.client.post(
        f"{BASE}/grocy/rules",
        json={
            "version": 0,
            "rule": {**rule_body(), SECRET: SECRET, "conditions": [{"property": SECRET}]},
        },
        headers=headers,
    )
    assert response.status_code == 422
    assert SECRET not in response.text
    assert _detail(response)["error_code"] == "invalid_request"
    wrong = await _add(
        inbox_hub,
        headers,
        0,
        conditions=[{"property": "name", "op": "is", "value": 12}],
        name=SECRET,
    )
    assert wrong.status_code == 422
    assert SECRET not in wrong.text


async def test_read_and_print_keys_are_403(inbox_hub) -> None:
    rule_id = uuid4()
    calls: list[tuple[str, str, dict[str, Any] | None]] = [
        ("GET", BASE, None),
        ("PUT", f"{BASE}/grocy/default", {"version": 0, "decision": decision()}),
        ("POST", f"{BASE}/grocy/rules", {"version": 0, "rule": rule_body()}),
        ("PATCH", f"{BASE}/grocy/rules/{rule_id}", {"version": 0, "rule": {}}),
        ("DELETE", f"{BASE}/grocy/rules/{rule_id}?version=0", None),
        ("PUT", f"{BASE}/grocy/order", {"version": 0, "ids": []}),
        ("POST", f"{BASE}/test", {"integration": "grocy", "properties": {}}),
    ]
    for scope in ("inbox", "read", "print"):
        headers = await inbox_hub.make_key(scope)
        for method, path, body in calls:
            response = await inbox_hub.client.request(method, path, json=body, headers=headers)
            assert response.status_code == 403, (scope, method, path, response.status_code)
    anonymous = await inbox_hub.client.get(BASE)
    assert anonymous.status_code in (401, 403)
    assert await table_counts() == (0, 0)


async def test_a_write_answers_with_the_state_it_wrote_not_a_later_read(
    inbox_hub, monkeypatch
) -> None:
    """The answer is read inside the write's transaction, before the commit.

    Read after the commit (outside the lock) it could already show another admin's change.
    """
    from app.api.routes import print_rules

    headers = await _admin(inbox_hub)
    real = print_rules._integration_read
    committed_when_read: list[int | None] = []

    async def spy(session: Any, integration: str) -> Any:
        answer = await real(session, integration)
        # a second connection sees only what is committed
        committed_when_read.append(await stored_default_version(integration))
        return answer

    monkeypatch.setattr(print_rules, "_integration_read", spy)
    response = await _add(inbox_hub, headers, 0)
    assert response.status_code == 201, response.text
    assert response.json()["version"] == 1
    assert committed_when_read == [None]  # nothing was committed yet when the answer was read
    assert await stored_default_version("grocy") == 1
