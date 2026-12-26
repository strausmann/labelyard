# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""POST /api/v1/inbox/import (P3 Task 8, spec 8.4): the one-time move of the old local cart."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.inbox.legacy_cart import (
    DEFAULT_CONTENT_TYPE,
    SPOOL_CLASSIC,
    SPOOL_LABELS,
    legacy_content_type,
)
from app.models.inbox import InboxIdempotency
from app.services.errors import (
    AmbiguousLookupError,
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupTooBroadError,
)
from app.services.lookup_service import LookupFailedError
from sqlmodel import col

from tests.helpers.narrow import present
from tests.integration.api.inbox_support import FAKE_APP, all_items, count, item, revision

# Reads the frontend app constants (outside backend/), so it runs only in the repo-guard job.
pytestmark = [pytest.mark.asyncio, pytest.mark.repo_guard]

DEVICE = "dev-aaaaaaaa"
OTHER_DEVICE = "dev-bbbbbbbb"
UPSTREAM_SECRET = "https://snipe.internal.example.invalid/api/v1/hardware/9?token=abc123"
FRONTEND_APPS = Path(__file__).parents[4] / "frontend" / "src" / "features" / "lookup" / "apps.ts"


def line(identifier: str = "17", **extra: Any) -> dict[str, Any]:
    return {
        "app": FAKE_APP,
        "id": identifier,
        "name": f"Old name {identifier}",
        "content_type": "qr_two_lines",
        "copies": 1,
        **extra,
    }


async def _import(hub: Any, headers: dict[str, str], lines: list[dict[str, Any]], **kw: Any) -> Any:
    body = {"device_id": kw.pop("device_id", DEVICE), "lines": lines}
    return await hub.client.post("/api/v1/inbox/import", json=body, headers=headers, **kw)


async def _set_max_items(hub: Any, value: int) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        await hub.app.state.settings_store.set_many(s, {"inbox.max_items": value})


async def test_import_looks_up_and_merges_by_identity(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    added = await inbox_hub.post([item("17")], headers)  # the same holder: lines merge
    assert added.status_code == 200, added.text
    seeded = added.json()["results"][0]["item_id"]
    inbox_hub.plugin.calls.clear()
    response = await _import(inbox_hub, headers, [line("17", copies=2), line("18")])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["revision"] == await revision()
    first, second = body["results"]
    assert (first["index"], first["outcome"], first["duplicate"]) == (0, "merged", False)
    assert first["item_id"] == seeded  # same identity: merged into the existing line
    assert (second["index"], second["outcome"], second["snapshot_complete"]) == (1, "parked", True)
    assert inbox_hub.plugin.calls == ["17", "18"]
    lines = {i.item_ref: i for i in await all_items()}
    assert lines["17"].copies == 3
    assert lines["18"].snapshot is not None
    assert lines["18"].snapshot["title"] == "Item 18"  # the looked-up title, not the old name
    assert lines["18"].origin == "api"  # a key-driven import (the session case is below)
    assert lines["18"].refreshable is True


@pytest.mark.parametrize(
    "failure", [LookupFailedError(UPSTREAM_SECRET), httpx.ConnectError(UPSTREAM_SECRET)]
)
async def test_failed_lookup_imports_a_name_only_line(inbox_hub, failure: Exception) -> None:
    inbox_hub.plugin.behaviour = failure
    headers = await inbox_hub.make_key("read")
    response = await _import(inbox_hub, headers, [line("17", name="Kept name")])
    assert response.status_code == 200, response.text
    [result] = response.json()["results"]
    assert (result["outcome"], result["snapshot_complete"]) == ("parked", False)
    [stored] = await all_items()
    assert stored.snapshot_complete is False
    assert present(stored.snapshot)["title"] == "Kept name"  # the name only: no code, no listing
    assert stored.snapshot is not None
    assert not stored.snapshot.get("qr_payload")
    assert stored.snapshot is not None
    assert not stored.snapshot.get("items")
    assert (stored.source_app, stored.item_ref, stored.refreshable) == (FAKE_APP, "17", True)
    assert UPSTREAM_SECRET not in response.text


async def test_two_imports_of_the_same_device_import_once(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    first = await _import(inbox_hub, headers, [line("17", copies=2)])
    second = await _import(inbox_hub, headers, [line("17", copies=2)])  # a second tab / a retry
    assert first.status_code == second.status_code == 200
    [a] = first.json()["results"]
    [b] = second.json()["results"]
    assert (a["duplicate"], b["duplicate"]) == (False, True)
    assert b["item_id"] == a["item_id"]
    assert b["snapshot_complete"] is True
    [stored] = await all_items()
    assert stored.copies == 2  # not 4
    assert await count(InboxIdempotency) == 1
    # Another device is another cart: it merges into the first one's line (counter-test: a key
    # by app and id only would answer this import as a duplicate and add nothing).
    third = await _import(inbox_hub, headers, [line("17", copies=1)], device_id=OTHER_DEVICE)
    [c] = third.json()["results"]
    assert (c["outcome"], c["duplicate"]) == ("merged", False)
    assert (await all_items())[0].copies == 3


async def test_inbox_key_cannot_import(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    response = await _import(inbox_hub, headers, [line("17")])
    assert response.status_code == 403
    assert await all_items() == []
    assert inbox_hub.plugin.calls == []


async def test_more_than_500_lines_is_422(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    response = await _import(inbox_hub, headers, [line(str(n)) for n in range(501)])
    assert response.status_code == 422
    assert await all_items() == []
    assert inbox_hub.plugin.calls == []


async def test_a_body_over_256_kib_is_413(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    big = [line(str(n), name="n" * 500) for n in range(500)]  # about 300 KiB
    response = await _import(inbox_hub, headers, big)
    assert response.status_code == 413
    assert response.json()["detail"]["error_code"] == "body_too_large"
    assert await all_items() == []


async def test_import_over_capacity_is_409_inbox_full_and_keeps_the_results(inbox_hub) -> None:
    await _set_max_items(inbox_hub, 3)
    headers = await inbox_hub.make_key("admin")  # held by the total only, no key share
    response = await _import(
        inbox_hub, headers, [line("1"), line("2", copies=2), line("3"), line("4")]
    )
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["error_code"] == "inbox_full"
    results = detail["error_detail"]["results"]
    assert [r["outcome"] for r in results] == ["parked", "parked", "refused", "refused"]
    assert [r["item_id"] is None for r in results] == [False, False, True, True]
    assert detail["error_detail"]["revision"] == await revision()
    assert {i.item_ref for i in await all_items()} == {"1", "2"}  # the fitting lines are kept
    # A retry after the user made room imports only what was refused, nothing twice.
    await _set_max_items(inbox_hub, 10)
    again = await _import(
        inbox_hub, headers, [line("1"), line("2", copies=2), line("3"), line("4")]
    )
    assert again.status_code == 200, again.text
    assert [r["duplicate"] for r in again.json()["results"]] == [True, True, False, False]
    assert sorted(i.copies for i in await all_items()) == [1, 1, 1, 2]


@pytest.mark.parametrize(
    "hostile", ["../../etc", "A", "a b", "x" * 33, "a\n", "", "9a", "a;drop", "a/b"]
)
async def test_a_hostile_app_string_is_refused_before_anything_is_looked_up(
    inbox_hub, hostile: str
) -> None:
    headers = await inbox_hub.make_key("read")
    inbox_hub.plugin.calls.clear()
    response = await _import(inbox_hub, headers, [line("1"), line("2", app=hostile)])
    assert response.status_code == 422, response.text
    assert inbox_hub.plugin.calls == []  # not even the valid first line was looked up
    assert await all_items() == []
    assert await count(InboxIdempotency) == 0


async def test_two_identical_lines_in_one_request_make_one_line(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    response = await _import(inbox_hub, headers, [line("5"), line("5")])
    assert response.status_code == 200, response.text
    first, second = response.json()["results"]
    assert (first["outcome"], first["duplicate"]) == ("parked", False)
    assert second["item_id"] == first["item_id"]  # the same body is the same import
    assert second["duplicate"] is True
    [stored] = await all_items()
    assert (stored.item_ref, stored.copies) == ("5", 1)  # counted once, not twice
    assert await count(InboxIdempotency) == 1


async def test_a_line_that_would_merge_is_refused_when_the_copies_do_not_fit(inbox_hub) -> None:
    await _set_max_items(inbox_hub, 3)
    headers = await inbox_hub.make_key("admin")  # held by the total only, no key share
    added = await inbox_hub.post(
        [item("1", copies=3)], headers
    )  # the same holder: the import would merge
    assert added.status_code == 200, added.text
    response = await _import(inbox_hub, headers, [line("1", copies=2)])
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["error_code"] == "inbox_full"
    [result] = detail["error_detail"]["results"]
    assert (result["outcome"], result["reason"], result["item_id"]) == (
        "refused",
        "inbox_full",
        None,
    )
    [stored] = await all_items()
    assert stored.copies == 3  # the existing line was not grown
    assert await count(InboxIdempotency) == 0  # a refusal leaves no record: a retry may succeed


async def test_unknown_content_type_is_dropped_to_the_apps_default(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    response = await _import(
        inbox_hub,
        headers,
        [
            line("1", content_type="no_such_layout"),
            line("2", content_type="qr_one_line"),  # a known type is kept
        ],
    )
    assert response.status_code == 200, response.text
    layouts = {i.item_ref: i.layout["content_type"] for i in await all_items() if i.layout}
    assert layouts == {"1": DEFAULT_CONTENT_TYPE.value, "2": "qr_one_line"}


async def test_copies_are_clamped(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    response = await _import(inbox_hub, headers, [line("1", copies=999), line("2", copies=0)])
    assert response.status_code == 200, response.text
    assert {i.item_ref: i.copies for i in await all_items()} == {"1": 10, "2": 1}


async def test_the_answer_carries_no_snapshot(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    response = await _import(inbox_hub, headers, [line("17")])
    assert "qr.example.invalid" not in response.text


# ------------------------------------------------------------- the layout rule, pinned


def _frontend_constants() -> tuple[dict[str, str], str]:
    if not FRONTEND_APPS.exists():
        pytest.skip("the frontend sources are not part of this checkout")
    source = FRONTEND_APPS.read_text(encoding="utf-8")
    spool = dict(re.findall(r'export const (SPOOL_\w+): ContentType = "(\w+)"', source))
    default = re.search(r'export const DEFAULT_CONTENT_TYPE: ContentType = "(\w+)"', source)
    assert default is not None
    return spool, default.group(1)


async def test_the_mapping_matches_the_frontend_constants() -> None:
    spool, default = _frontend_constants()
    assert default == DEFAULT_CONTENT_TYPE.value
    assert spool["SPOOL_CLASSIC"] == SPOOL_CLASSIC.value
    assert {c.value for c in SPOOL_LABELS} == set(spool.values())
    # And the rule itself, as ``spoolLineContentType`` states it.
    for value in spool.values():
        assert legacy_content_type("spoolman", value).value == value
    assert legacy_content_type("spoolman", "qr_one_line") == SPOOL_CLASSIC
    assert legacy_content_type("spoolman", "gone") == SPOOL_CLASSIC
    assert legacy_content_type("snipeit", "spool_tower").value == "spool_tower"
    assert legacy_content_type("grocy", "gone").value == default


# ------------------------------------------------------------- fix round 1


async def _key_id(name: str) -> str:
    import app.db.engine as engine_module
    from app.models.api_key import ApiKey
    from sqlalchemy import select

    async with engine_module.async_session() as s:
        return str(
            (await s.execute(select(col(ApiKey.id)).where(col(ApiKey.name) == name))).scalar_one()
        )


async def test_an_import_cannot_touch_the_add_routes_records(inbox_hub) -> None:
    add_headers = await inbox_hub.make_key("inbox", name="adder")
    key_id = await _key_id("adder")
    read_headers = await inbox_hub.make_key("read")
    # The import uses the adder's key id as its device id: same text as the add route's caller.
    imported = await _import(inbox_hub, read_headers, [line("5")], device_id=key_id)
    assert imported.status_code == 200, imported.text
    added = await inbox_hub.post(
        [
            {
                "layout": {"kind": "content_type", "content_type": "qr_one_line"},
                "data": {"title": "x"},
                "idempotency_key": f"{FAKE_APP}:5",
            }
        ],
        add_headers,
    )
    assert added.status_code == 200, added.text  # no spurious idempotency_conflict
    assert added.json()["results"][0]["duplicate"] is False
    # And the reverse: an add record never makes an import a duplicate or a conflict.
    again = await _import(inbox_hub, read_headers, [line("5")], device_id=key_id)
    assert again.status_code == 200
    assert again.json()["results"][0]["duplicate"] is True  # its own earlier import


async def test_an_add_record_does_not_abort_an_import(inbox_hub) -> None:
    add_headers = await inbox_hub.make_key("inbox", name="adder2")
    key_id = await _key_id("adder2")
    await inbox_hub.post(
        [
            {
                "layout": {"kind": "content_type", "content_type": "qr_one_line"},
                "data": {"title": "x"},
                "idempotency_key": f"{FAKE_APP}:7",
            }
        ],
        add_headers,
    )
    read_headers = await inbox_hub.make_key("read")
    response = await _import(inbox_hub, read_headers, [line("7")], device_id=key_id)
    assert response.status_code == 200, response.text
    assert response.json()["results"][0]["duplicate"] is False


async def test_import_origin_is_api_with_the_key_name_for_a_key(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read", name="migrator")
    response = await _import(inbox_hub, headers, [line("1")])
    assert response.status_code == 200, response.text
    [stored] = await all_items()
    assert (stored.origin, stored.origin_detail) == ("api", "migrator")


async def test_import_origin_is_ui_for_a_session(inbox_hub) -> None:
    from app.auth.dependencies import AuthContext
    from app.auth.scope_deps import require_read

    inbox_hub.app.dependency_overrides[require_read] = lambda: AuthContext(
        source="pangolin-bypass", scope="read", api_key_id=None, ip="127.0.0.1"
    )
    try:
        response = await inbox_hub.client.post(
            "/api/v1/inbox/import", json={"device_id": DEVICE, "lines": [line("1")]}
        )
    finally:
        inbox_hub.app.dependency_overrides.pop(require_read, None)
    assert response.status_code == 200, response.text
    [stored] = await all_items()
    assert (stored.origin, stored.origin_detail) == ("ui", None)


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (None, "integration_unknown_app"),
        (AppLookupNotFoundError("x"), "app-lookup-not-found"),
        (IntegrationNotConfiguredError("x"), "integration_not_configured"),
        (AmbiguousLookupError("x"), "app-lookup-ambiguous"),
        (LookupTooBroadError("x"), "app-lookup-too-broad"),
    ],
)
async def test_an_unknown_item_is_refused_per_line(
    inbox_hub, failure: Exception | None, reason: str
) -> None:
    headers = await inbox_hub.make_key("read")
    if failure is None:  # an app no plugin serves
        response = await _import(inbox_hub, headers, [line("9", app="nosuchapp")])
    else:
        inbox_hub.plugin.behaviour = failure
        response = await _import(inbox_hub, headers, [line("9")])
    assert response.status_code == 200, response.text
    [result] = response.json()["results"]
    assert (result["outcome"], result["reason"], result["item_id"]) == ("refused", reason, None)
    assert await all_items() == []
    assert await count(InboxIdempotency) == 0  # a retry may succeed once the source knows it


async def test_a_refused_line_does_not_stop_the_others(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    inbox_hub.plugin.behaviour = lambda ident: (_ for _ in ()).throw(
        AppLookupNotFoundError("x") if ident == "bad" else LookupFailedError("down")
    )
    response = await _import(inbox_hub, headers, [line("bad"), line("ok")])
    assert response.status_code == 200, response.text
    first, second = response.json()["results"]
    assert (first["outcome"], first["reason"]) == ("refused", "app-lookup-not-found")
    assert (second["outcome"], second["snapshot_complete"]) == ("parked", False)  # source down
