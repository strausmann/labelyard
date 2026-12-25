# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept rule tester over HTTP (1.9.0 P5a, #489, spec 9.3): the label a decision would print.

Read-only: no line, no job, no call-log row, no idempotency row. Every name is invented.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from app.inbox.kept_samples import KEPT_SAMPLES

from tests.integration.api.inbox_support import Hub
from tests.integration.api.rules_support import (
    BASE,
    TAPE,
    add_printer,
    add_sheet_type,
    decision,
)
from tests.integration.api.test_sheet_types_api import _factory

pytestmark = pytest.mark.asyncio

URL = f"{BASE}/test"
WEB = "https://kept.example.invalid"
L3 = {"kind": "kept_style", "style": "kept"}  # a style: Kept offers no generic layout (P5b)


async def _admin(hub: Hub) -> dict[str, str]:
    return await hub.make_key("admin")


async def _set_web(hub: Hub, value: str) -> None:
    async with _factory()() as s:
        await hub.app.state.settings_store.set_many(s, {"integrations.kept.web_url": value})


async def _default(hub: Hub, headers: dict[str, str], **decide: Any) -> None:
    response = await hub.client.put(
        f"{BASE}/kept/default",
        json={"version": 0, "decision": decision(layout=L3, **decide)},
        headers=headers,
    )
    assert response.status_code == 200, response.text


async def _test(hub: Hub, headers: dict[str, str], payload: Any) -> dict[str, Any]:
    response = await hub.client.post(
        URL, json={"integration": "kept", "payload": payload}, headers=headers
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_tester_runs_a_raw_kept_body_through_extract_properties(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    body = await _test(inbox_hub, headers, KEPT_SAMPLES["thing"])
    assert body["properties"] == {
        "kind": "thing",
        "type": "Power tool",
        "location": "Home",
        "tags": "tools",
        "copies": 1,
        "params": "",
    }


async def test_tester_accepts_the_stored_projection_without_params(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    full = copy.deepcopy(KEPT_SAMPLES["thing"])
    full["params"] = {"printer": "garage"}
    projection = {k: v for k, v in full.items() if k in ("event", "kind", "short_code", "name")}
    projection |= {"path": full["path"], "copies": 1, "details": {"type": "Power tool"}}
    projection["params"] = {}
    from_full = await _test(inbox_hub, headers, full)
    from_projection = await _test(inbox_hub, headers, projection)
    # The projection keeps no params values: a params-based property differs, the rest agrees.
    assert from_full["properties"]["params"] == "printer=garage"
    assert from_projection["properties"]["params"] == ""
    assert from_projection["label"] is not None


async def test_tester_answers_the_label_of_the_winning_decision(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await _set_web(inbox_hub, WEB)
    await _default(inbox_hub, headers)
    body = await _test(inbox_hub, headers, KEPT_SAMPLES["thing"])
    label = body["label"]
    assert label["qr_payload"] == f"{WEB}/l/K7D2QX"
    assert "Cordless drill" in {v for v in label.values() if isinstance(v, str)}
    assert body["label_content_type"] == "kept_label"
    assert body["label_blocked"] is None


async def test_tester_label_is_null_for_skip(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    response = await inbox_hub.client.post(
        f"{BASE}/kept/rules",
        json={
            "version": 0,
            "rule": {
                "name": "Skip things",
                "conditions": [{"property": "kind", "op": "is", "value": "thing"}],
                "outcome": {"kind": "skip"},
            },
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    body = await _test(inbox_hub, headers, KEPT_SAMPLES["thing"])
    assert body["outcome"] == "skip"
    assert (body["label"], body["label_content_type"], body["label_blocked"]) == (None, None, None)
    # an unreadable body has no label either
    unreadable = await _test(inbox_hub, headers, {"kind": "thing", "name": 5})
    assert unreadable["label"] is None


async def test_tester_flags_a_label_without_a_web_address(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer(TAPE)
    await _set_web(inbox_hub, "")
    await _default(inbox_hub, headers, target="print_now", printer=TAPE)
    now = await _test(inbox_hub, headers, KEPT_SAMPLES["thing"])
    assert now["label"]["qr_payload"] is None
    assert now["label_blocked"] == "web_address_required"
    # a parked line stores no code and builds it when it prints: nothing blocks it
    put = await inbox_hub.client.put(
        f"{BASE}/kept/default",
        json={"version": 1, "decision": decision(layout=L3)},
        headers=headers,
    )
    assert put.status_code == 200, put.text
    parked = await _test(inbox_hub, headers, KEPT_SAMPLES["thing"])
    assert parked["label_blocked"] is None
    # with a web address the same print-now decision is free
    await _set_web(inbox_hub, WEB)
    await inbox_hub.client.put(
        f"{BASE}/kept/default",
        json={"version": 2, "decision": decision(layout=L3, target="print_now", printer=TAPE)},
        headers=headers,
    )
    assert (await _test(inbox_hub, headers, KEPT_SAMPLES["thing"]))["label_blocked"] is None


async def test_tester_words_say_copies_as_chosen_in_kept(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await _default(inbox_hub, headers, copies=4)
    body = await _test(inbox_hub, headers, KEPT_SAMPLES["place"])
    [d] = body["decisions"]
    assert "copies as chosen in Kept" in d["summary"]
    assert "4 copies" not in d["summary"]


async def _all_row_counts() -> dict[str, int]:
    """The row count of EVERY table, so a write to any of them shows."""
    import app.db.engine as engine_module
    from sqlalchemy import text
    from sqlmodel import SQLModel

    async with engine_module.async_session() as s:
        return {
            name: int((await s.execute(text(f'SELECT count(*) FROM "{name}"'))).scalar_one())
            for name in sorted(SQLModel.metadata.tables)
        }


async def test_tester_writes_nothing(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer(TAPE)
    await _set_web(inbox_hub, WEB)
    await _default(inbox_hub, headers, target="print_now", printer=TAPE)
    before = await _all_row_counts()
    assert {"webhook_calls", "inbox_idempotency", "jobs"} <= set(before)
    for sample in KEPT_SAMPLES.values():
        body = await _test(inbox_hub, headers, sample)
        assert body["label"] is not None
    after = await _all_row_counts()
    # The tester's own request is logged by the access log, not by a table; the key lookup
    # may touch last-used, never the row count.
    assert after == before


async def test_label_matches_the_executors_for_an_unplaced_thing(inbox_hub) -> None:
    from app.integrations.kept.label import label_from_payload
    from app.schemas.kept_label import KeptLabelPayload

    headers = await _admin(inbox_hub)
    await _set_web(inbox_hub, WEB)
    await _default(inbox_hub, headers)
    sample = copy.deepcopy(KEPT_SAMPLES["thing"])
    sample["path"] = ["Home", "Unplaced"]
    body = await _test(inbox_hub, headers, sample)
    expected, lines = label_from_payload(
        KeptLabelPayload.model_validate(sample), store=inbox_hub.app.state.settings_store
    )
    assert body["label"] == expected.model_dump(mode="json")
    assert "Unplaced" not in " ".join(lines)


async def _rule_with(hub: Hub, headers: dict[str, str], decisions: list[dict[str, Any]]) -> None:
    response = await hub.client.post(
        f"{BASE}/kept/rules",
        json={
            "version": 0,
            "rule": {
                "name": "Things",
                "conditions": [{"property": "kind", "op": "is", "value": "thing"}],
                "outcome": {"kind": "print", "decisions": decisions},
            },
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


async def test_blocked_if_any_print_now_decision_needs_the_address(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer(TAPE)
    await _set_web(inbox_hub, "")
    parked_layout = {
        "kind": "kept_style",
        "style": "classic",
        "classic": {"content_type": "qr_one_line"},
    }
    # parked with one layout first, printed now with another second: each decision has its own
    # layout, and the print now one decides the refusal
    await _rule_with(
        inbox_hub,
        headers,
        [
            {"target": "inbox", "layout": parked_layout},
            {"target": "print_now", "printer": TAPE, "layout": L3},
        ],
    )
    body = await _test(inbox_hub, headers, KEPT_SAMPLES["thing"])
    assert body["label_blocked"] == "web_address_required"
    assert [d["content_type"] for d in body["decisions"]] == ["kept_label", "kept_label"]
    assert body["label_content_type"] == "kept_label"  # the first print now decision's


async def test_a_page_printer_is_never_blocked(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    await add_printer("page-a", backend="ipp")
    await add_sheet_type("sheet-a")
    await _set_web(inbox_hub, "")
    await _rule_with(
        inbox_hub,
        headers,
        [{"target": "print_now", "printer": "page-a", "sheet_type": "sheet-a", "layout": L3}],
    )
    body = await _test(inbox_hub, headers, KEPT_SAMPLES["thing"])
    assert body["label"]["qr_payload"] is None
    assert body["label_blocked"] is None
    # the same decision on a tape printer is blocked
    await add_printer(TAPE)
    await _rule_with_replaced(inbox_hub, headers)
    assert (await _test(inbox_hub, headers, KEPT_SAMPLES["thing"]))["label_blocked"] == (
        "web_address_required"
    )


async def _rule_with_replaced(hub: Hub, headers: dict[str, str]) -> None:
    current = (await hub.client.get(BASE, headers=headers)).json()
    kept = next(i for i in current["integrations"] if i["integration"] == "kept")
    version = kept["version"]
    rule_id = kept["rules"][0]["id"]
    response = await hub.client.patch(
        f"{BASE}/kept/rules/{rule_id}",
        json={
            "version": version,
            "rule": {
                "outcome": {
                    "kind": "print",
                    "decisions": [{"target": "print_now", "printer": TAPE, "layout": L3}],
                }
            },
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text


async def test_tester_is_admin_only(inbox_hub) -> None:
    for scope in ("print", "read"):
        headers = await inbox_hub.make_key(scope)
        response = await inbox_hub.client.post(
            URL, json={"integration": "kept", "payload": KEPT_SAMPLES["thing"]}, headers=headers
        )
        assert response.status_code == 403, (scope, response.text)
    anonymous = await inbox_hub.client.post(
        URL, json={"integration": "kept", "payload": KEPT_SAMPLES["thing"]}
    )
    assert anonymous.status_code in (401, 403)


async def test_samples_listed_for_kept_only(inbox_hub) -> None:
    headers = await _admin(inbox_hub)
    response = await inbox_hub.client.get(BASE, headers=headers)
    assert response.status_code == 200, response.text
    by_key = {i["integration"]: i for i in response.json()["integrations"]}
    assert [s["key"] for s in by_key["kept"]["samples"]] == ["thing", "container", "place"]
    assert by_key["kept"]["samples"][0]["payload"] == KEPT_SAMPLES["thing"]
    assert by_key["grocy"]["samples"] == []
