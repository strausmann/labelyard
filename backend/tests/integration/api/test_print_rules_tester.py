# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The rule tester (P3 Task 13, spec 7.6): evaluates a sample, writes nothing."""

from __future__ import annotations

import dataclasses
from typing import Any
from uuid import uuid4

import app.db.engine as engine_module
import pytest
from app.inbox.sources import RULE_SOURCES
from app.models.inbox import InboxItem
from app.models.job import Job
from app.models.rules import IntegrationPrintDefault, PrintRule

from tests.integration.api.inbox_support import Hub, count
from tests.integration.api.rules_support import (
    BASE,
    PAGE,
    TAPE,
    add_printer,
    add_sheet_type,
    decision,
    rule_body,
    stored_default_version,
    table_counts,
)

pytestmark = pytest.mark.asyncio

URL = f"{BASE}/test"
SECRET = "payload-secret-never-echoed"


async def _admin(hub: Hub) -> dict[str, str]:
    return await hub.make_key("admin")


async def _put_rule(hub: Hub, headers: dict[str, str], version: int, **rule: Any) -> dict[str, Any]:
    response = await hub.client.post(
        f"{BASE}/grocy/rules", json={"version": version, "rule": rule_body(**rule)}, headers=headers
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def _test(hub: Hub, headers: dict[str, str], body: dict[str, Any]) -> Any:
    return await hub.client.post(URL, json=body, headers=headers)


def _warning_codes(body: dict[str, Any]) -> list[str]:
    return [w["code"] for w in body["warnings"]]


async def test_tester_uses_the_receivers_extract_properties(inbox_hub, monkeypatch) -> None:
    headers = await _admin(inbox_hub)
    seen: list[Any] = []
    real = RULE_SOURCES["grocy"]

    def spy(document: Any) -> dict[str, Any]:
        seen.append(document)
        return real.extract_properties(document)

    monkeypatch.setitem(RULE_SOURCES, "grocy", dataclasses.replace(real, extract_properties=spy))
    payload = {"grocycode": "grcy:c:3", "chore": "Vacuum"}
    response = await _test(inbox_hub, headers, {"integration": "grocy", "payload": payload})
    assert response.status_code == 200, response.text
    assert seen == [payload]
    assert response.json()["properties"] == {
        "label_type": "chore",
        "name": "Vacuum",
        "entity_id": 3,
    }


async def test_payload_with_a_missing_name_leaves_the_name_out(inbox_hub) -> None:
    # Counter: a tester with its own extraction (say, a name defaulting to "") would let a
    # ``name is_not "x"`` rule match here. The receiver's extraction leaves the name out, so
    # the condition on a missing property matches nothing (B35).
    headers = await _admin(inbox_hub)
    body = await _put_rule(
        inbox_hub,
        headers,
        0,
        name="Not x",
        conditions=[{"property": "name", "op": "is_not", "value": "x"}],
    )
    assert body["rules"]
    response = await _test(
        inbox_hub, headers, {"integration": "grocy", "payload": {"grocycode": "grcy:c:3"}}
    )
    result = response.json()
    assert "name" not in result["properties"]
    assert result["winner"] == {"kind": "default", "rule_id": None}
    assert result["rules"][0]["matched"] is False
    assert result["rules"][0]["first_failing"] == {"index": 0, "property": "name", "op": "is_not"}


async def test_tester_writes_nothing(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer(TAPE)
    await _put_rule(
        inbox_hub,
        headers,
        0,
        outcome={"kind": "print", "decisions": [{"target": "print_now", "printer": TAPE}]},
    )
    before = (await table_counts(), await count(Job), await count(InboxItem))
    version = await stored_default_version("grocy")
    for body in (
        {"integration": "grocy", "payload": {"grocycode": "grcy:c:3", "chore": "Vacuum"}},
        {"integration": "grocy", "properties": {"label_type": "chore"}},
    ):
        response = await _test(inbox_hub, headers, body)
        assert response.status_code == 200, response.text
        assert response.json()["winner"]["kind"] == "rule"
    assert (await table_counts(), await count(Job), await count(InboxItem)) == before
    assert await stored_default_version("grocy") == version


async def test_tester_shows_the_first_failing_condition(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await _put_rule(
        inbox_hub,
        headers,
        0,
        name="Two",
        conditions=[
            {"property": "label_type", "op": "is", "value": "chore"},
            {"property": "entity_id", "op": "gt", "value": 10},
            {"property": "name", "op": "contains", "value": "zzz"},
        ],
    )
    response = await _test(
        inbox_hub,
        headers,
        {
            "integration": "grocy",
            "properties": {"label_type": "chore", "entity_id": 3, "name": "a"},
        },
    )
    [entry] = response.json()["rules"]
    assert entry["matched"] is False
    assert entry["first_failing"] == {"index": 1, "property": "entity_id", "op": "gt"}
    assert response.json()["winner"] == {"kind": "default", "rule_id": None}
    ok = await _test(
        inbox_hub,
        headers,
        {
            "integration": "grocy",
            "properties": {"label_type": "chore", "entity_id": 30, "name": "zzz!"},
        },
    )
    [hit] = ok.json()["rules"]
    assert (hit["matched"], hit["first_failing"]) == (True, None)
    assert ok.json()["winner"] == {"kind": "rule", "rule_id": hit["id"]}


async def test_tester_skips_disabled_rules_and_shows_them(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    first = await _put_rule(inbox_hub, headers, 0, name="Off")
    rule_id = first["rules"][0]["id"]
    await inbox_hub.client.patch(
        f"{BASE}/grocy/rules/{rule_id}",
        json={"version": 1, "rule": {"enabled": False}},
        headers=headers,
    )
    response = await _test(
        inbox_hub, headers, {"integration": "grocy", "properties": {"label_type": "chore"}}
    )
    [entry] = response.json()["rules"]
    assert (entry["enabled"], entry["matched"]) == (False, False)
    assert response.json()["winner"]["kind"] == "default"


async def test_tester_skip_result(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await _put_rule(inbox_hub, headers, 0, outcome={"kind": "skip"})
    response = await _test(
        inbox_hub, headers, {"integration": "grocy", "properties": {"label_type": "chore"}}
    )
    body = response.json()
    assert response.status_code == 200, response.text
    assert body["outcome"] == "skip"
    assert body["decisions"] == []
    assert body["winner"]["kind"] == "rule"


async def test_tester_resolves_decisions_in_words(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer(TAPE)
    await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 0, "decision": decision(target="print_now", printer=TAPE, copies=2)},
        headers=headers,
    )
    response = await _test(
        inbox_hub, headers, {"integration": "grocy", "properties": {"label_type": "product"}}
    )
    body = response.json()
    assert (body["outcome"], body["winner"]) == ("print", {"kind": "default", "rule_id": None})
    [d] = body["decisions"]
    assert (d["target"], d["printer"], d["printer_name"], d["copies"]) == (
        "print_now",
        TAPE,
        "Printer tape-a",
        2,
    )
    assert d["layout"] == {"kind": "content_type", "content_type": "qr_two_lines"}
    assert "Printer tape-a" in d["summary"]
    assert "2" in d["summary"]
    assert body["warnings"] == []


async def test_tester_warns_on_disabled_printer_and_missing_sheet_type(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer("tape-off", enabled=False)
    await add_printer(PAGE, backend="ipp")
    await add_sheet_type("sheet-a")
    # Rows written straight to the table: the API would refuse a rule that is wrong today,
    # but a printer can be disabled and a type archived after the rule was saved.
    async with engine_module.async_session() as s:
        s.add(IntegrationPrintDefault(integration="grocy", decision=None, version=1))
        s.add_all(
            [
                PrintRule(
                    id=uuid4(),
                    integration="grocy",
                    position=0,
                    conditions=[{"property": "label_type", "op": "is", "value": "chore"}],
                    outcome={
                        "kind": "print",
                        "decisions": [
                            {"target": "print_now", "printer": "tape-off"},
                            {"target": "print_now", "printer": PAGE},
                            {"target": "print_now", "printer": PAGE, "sheet_type": "gone"},
                            {"target": "print_now", "printer": "never-existed"},
                        ],
                    },
                )
            ]
        )
        await s.commit()
    response = await _test(
        inbox_hub, headers, {"integration": "grocy", "properties": {"label_type": "chore"}}
    )
    assert response.status_code == 200, response.text
    warnings = {(w["code"], w.get("decision_index")) for w in response.json()["warnings"]}
    assert warnings == {
        ("printer_disabled", 0),
        ("sheet_type_unavailable", 1),
        ("sheet_type_unavailable", 2),
        ("printer_missing", 3),
    }


async def test_tester_warns_on_unknown_layout_and_unreachable_rules(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    async with engine_module.async_session() as s:
        s.add(
            IntegrationPrintDefault(
                integration="grocy",
                decision={
                    "target": "inbox",
                    "layout": {"kind": "content_type", "content_type": "text_one_line"},
                },
                version=1,
            )
        )
        for position in range(2):
            s.add(
                PrintRule(
                    id=uuid4(),
                    integration="grocy",
                    position=position,
                    conditions=[],
                    outcome={"kind": "print", "decisions": [{"target": "inbox"}]},
                )
            )
        await s.commit()
    response = await _test(
        inbox_hub, headers, {"integration": "grocy", "properties": {"label_type": "chore"}}
    )
    codes = _warning_codes(response.json())
    assert "layout_unknown" in codes
    assert codes.count("rule_unreachable") == 1


async def test_tester_properties_are_filtered_and_nothing_else_is_echoed(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    response = await _test(
        inbox_hub,
        headers,
        {
            "integration": "grocy",
            "properties": {
                "label_type": "chore",
                "name": "x" * 600,
                "undeclared": SECRET,
                "entity_id": {"nested": SECRET},
            },
        },
    )
    assert response.status_code == 200, response.text
    assert SECRET not in response.text
    props = response.json()["properties"]
    assert set(props) == {"label_type", "name"}
    assert len(props["name"]) == 512
    payload = await _test(
        inbox_hub,
        headers,
        {
            "integration": "grocy",
            "payload": {"grocycode": "grcy:p:1", "product": "Milk", "x": SECRET},
        },
    )
    assert SECRET not in payload.text


async def test_tester_request_shape(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    bodies: list[dict[str, Any]] = [
        {"integration": "grocy"},  # neither
        {"integration": "grocy", "properties": {}, "payload": {}},  # both
        {"integration": "nope", "properties": {}},
        {"properties": {}},
    ]
    for body in bodies:
        response = await _test(inbox_hub, headers, body)
        assert response.status_code == 422, (body, response.text)
    big = await inbox_hub.client.post(
        URL,
        content=b'{"integration":"grocy","payload":{"a":"' + b"x" * 300_000 + b'"}}',
        headers={**headers, "content-type": "application/json"},
    )
    assert big.status_code == 413


async def test_tester_skips_a_stored_rule_whose_operator_the_type_no_longer_allows(
    inbox_hub,
) -> None:
    headers = await _admin(inbox_hub)
    broken_id, working_id = uuid4(), uuid4()
    async with engine_module.async_session() as s:
        s.add(IntegrationPrintDefault(integration="grocy", decision=None, version=1))
        s.add_all(
            [
                PrintRule(
                    id=broken_id,
                    integration="grocy",
                    position=0,
                    # ``contains`` is not an operator of an enum property
                    conditions=[{"property": "label_type", "op": "contains", "value": "cho"}],
                    outcome={"kind": "print", "decisions": [{"target": "inbox"}]},
                ),
                PrintRule(
                    id=working_id,
                    integration="grocy",
                    position=1,
                    conditions=[{"property": "label_type", "op": "is", "value": "chore"}],
                    outcome={"kind": "print", "decisions": [{"target": "inbox"}]},
                ),
            ]
        )
        await s.commit()
    response = await _test(
        inbox_hub, headers, {"integration": "grocy", "properties": {"label_type": "chore"}}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    by_id = {r["id"]: r for r in body["rules"]}
    assert by_id[str(broken_id)]["matched"] is False
    assert by_id[str(broken_id)]["first_failing"] == {
        "index": 0,
        "property": "label_type",
        "op": "contains",
    }
    assert body["winner"] == {"kind": "rule", "rule_id": str(working_id)}
    assert {(w["code"], w["rule_id"]) for w in body["warnings"]} == {
        ("rule_unevaluable", str(broken_id))
    }
