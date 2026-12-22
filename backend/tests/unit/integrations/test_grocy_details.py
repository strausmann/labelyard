# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Grocy product details (1.9.0 P4 Task 9, #244, ADR 0080).

Payloads are invented and shaped like Grocy 4.7.1's ``stock/products/<id>`` answer (see
``grocy-spike.md``: no ``default_location`` key). The key and the address are canaries. The fake
upstream fails on anything but GET. Grocy has the person switch, but a product has no person
field: the canary in a user field and in a note must never be read.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import respx
from app.config import get_settings
from app.integrations.base import DetailsPlugin
from app.integrations.grocy.plugin import GrocyPlugin
from app.services.errors import AppLookupNotFoundError

from tests.unit.integrations._bound import bound

BASE = "https://grocy-details.example"
KEY = "canary-grocy-key-0123456789"
PERSON = "Zed Canary"

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LABELYARD_GROCY_URL", BASE)
    monkeypatch.setenv("LABELYARD_GROCY_API_KEY", KEY)
    monkeypatch.setenv("LABELYARD_GROCY_TIMEOUT", "5.0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def stock(**over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "product": {
            "id": 7,
            "name": "Oat Flakes",
            "product_group_id": 3,
            "default_best_before_days": 30,
            "picture_file_name": "oats.jpg",
            "description": f"bought by {PERSON}",
            "userfields": {"owner": PERSON},
        },
        "location": {"id": 2, "name": "Pantry", "is_freezer": 0},
        "stock_amount": 2,
        "quantity_unit_stock": {"name": "Pack", "name_plural": "Packs"},
        "product_barcodes": [
            {"id": 1, "product_id": 7, "barcode": "4001234567890", "note": PERSON},
            {"id": 2, "product_id": 7, "barcode": "ABC-12"},
        ],
        "last_used": "2026-12-01 10:00:00",
    }
    row.update(over)
    return row


class FakeGrocy:
    def __init__(self, answer: dict[str, Any] | None = None) -> None:
        self.answer = stock() if answer is None else answer
        self.group: Any = None  # None: the normal answer; an exception or a Response to send
        self.calls: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        assert request.method == "GET", f"{request.method} {request.url.path}"
        path = request.url.path
        if path == "/api/stock/products/7":
            return httpx.Response(200, json=self.answer)
        if path == "/api/stock/products/by-barcode/ABC-12":
            return httpx.Response(200, json=self.answer)
        if path == "/api/objects/product_groups/3":
            if isinstance(self.group, Exception):
                raise self.group
            if self.group is not None:
                return self.group
            return httpx.Response(200, json={"id": 3, "name": "Breakfast", "description": PERSON})
        if path == "/api/stock/products/401":
            return httpx.Response(401, json={"error_message": f"denied for {PERSON}"})
        if path == "/api/stock/products/500":
            return httpx.Response(500, json={"error_message": f"boom {PERSON}"})
        if path == "/api/stock/products/504":
            raise httpx.ReadTimeout(f"timed out {BASE}{path}")
        return httpx.Response(400, json={"error_message": "Product does not exist or is inactive"})


def mount(fake: FakeGrocy) -> None:
    respx.route(host="grocy-details.example").mock(side_effect=fake.handle)


def plugin(*, show_person: bool | None = None) -> GrocyPlugin:
    p = bound(GrocyPlugin)
    if show_person is not None:
        assert p._store is not None
        p._store._values["integrations.grocy.show_person_names"] = show_person
    return p


async def test_plugin_is_a_details_plugin() -> None:
    assert isinstance(plugin(), DetailsPlugin)


@respx.mock
async def test_fields_in_fixed_order() -> None:
    mount(FakeGrocy())
    details = await plugin().details("7")
    assert (details.title, details.kind, details.image) == ("Oat Flakes", "product", True)
    assert [(f.key, f.value, f.kind) for f in details.fields] == [
        ("name", "Oat Flakes", "text"),
        ("product_group", "Breakfast", "text"),
        ("location", "Pantry", "text"),
        ("stock", "2 Packs", "quantity"),
        ("best_before_default", "30 days", "text"),
        ("barcodes", "4001234567890, ABC-12", "text"),
    ]
    assert details.restricted == []
    assert not any(f.person for f in details.fields)


@respx.mock
async def test_missing_fields_omitted() -> None:
    sparse = {"product": {"id": 7, "name": " ", "default_best_before_days": 0}, "location": {}}
    mount(FakeGrocy(sparse))
    details = await plugin().details("7")
    assert details.fields == []
    assert details.title == "Product 7"
    assert details.image is False
    text = details.model_dump_json()
    assert "None" not in text and '"null"' not in text


@pytest.mark.parametrize(
    ("days", "shown"), [(1, "1 day"), (14, "14 days"), (-1, "Does not spoil"), (0, None)]
)
@respx.mock
async def test_best_before_default_forms(days: int, shown: str | None) -> None:
    answer = stock()
    answer["product"]["default_best_before_days"] = days
    mount(FakeGrocy(answer))
    got = {f.key: f.value for f in (await plugin().details("7")).fields}
    assert got.get("best_before_default") == shown


@respx.mock
async def test_grocy_barcodes_listed() -> None:
    answer = stock(
        product_barcodes=[{"barcode": f"B{i:03d}"} for i in range(30)]
        + [{"barcode": "B000"}, {"barcode": ""}, {}]
    )
    mount(FakeGrocy(answer))
    got = {f.key: f.value for f in (await plugin().details("7")).fields}
    expected = ", ".join(f"B{i:03d}" for i in range(20)) + ", and 10 more"
    assert got["barcodes"] == expected  # 30 distinct, 20 shown; the repeat is not counted


@respx.mock
async def test_twenty_barcodes_have_no_more_row() -> None:
    answer = stock(product_barcodes=[{"barcode": f"B{i:03d}"} for i in range(20)])
    mount(FakeGrocy(answer))
    got = {f.key: f.value for f in (await plugin().details("7")).fields}
    assert got["barcodes"] == ", ".join(f"B{i:03d}" for i in range(20))


@pytest.mark.parametrize(
    "group",
    [
        httpx.Response(500, json={"error_message": f"boom {PERSON}"}),
        httpx.Response(403, json={"error_message": "no right"}),
        httpx.Response(200, content=b"<html>not json</html>"),
        httpx.Response(200, json=["not", "an", "object"]),
        httpx.ReadTimeout("timed out"),
        httpx.ConnectError("refused"),
    ],
    ids=["500", "403", "not-json", "not-object", "timeout", "network"],
)
@respx.mock
async def test_failing_group_read_only_omits_the_group(group: Any) -> None:
    fake = FakeGrocy()
    fake.group = group
    mount(fake)
    details = await plugin().details("7")
    keys = [f.key for f in details.fields]
    assert "product_group" not in keys
    assert keys == ["name", "location", "stock", "best_before_default", "barcodes"]
    assert details.title == "Oat Flakes"
    assert PERSON not in details.model_dump_json()


@respx.mock
async def test_failing_first_read_still_fails_when_the_group_would_fail_too() -> None:
    fake = FakeGrocy()
    fake.group = httpx.Response(500)
    mount(fake)
    with pytest.raises(httpx.HTTPStatusError):
        await plugin().details("500")


@pytest.mark.parametrize(
    ("days", "shown"),
    [
        ("30", "30 days"),
        ("1", "1 day"),
        ("-1", "Does not spoil"),
        ("0", None),
        ("abc", None),
        ("", None),
        ("999999", None),
        (True, None),
        (None, None),
        (2.5, None),
    ],
)
@respx.mock
async def test_best_before_default_text_values(days: Any, shown: str | None) -> None:
    answer = stock()
    answer["product"]["default_best_before_days"] = days
    mount(FakeGrocy(answer))
    got = {f.key: f.value for f in (await plugin().details("7")).fields}
    assert got.get("best_before_default") == shown


@respx.mock
async def test_barcode_identifier_reads_the_barcode_route() -> None:
    fake = FakeGrocy()
    mount(fake)
    details = await plugin().details("ABC-12")
    assert details.title == "Oat Flakes"
    assert fake.calls[0].url.path == "/api/stock/products/by-barcode/ABC-12"


@respx.mock
async def test_unknown_product_is_not_found() -> None:
    mount(FakeGrocy())
    for ident in ("999", "NOPE-1", "a/../b"):
        with pytest.raises(AppLookupNotFoundError):
            await plugin().details(ident)


@respx.mock
async def test_details_error_paths() -> None:
    mount(FakeGrocy())
    for ident in ("401", "500"):
        with pytest.raises(httpx.HTTPStatusError) as err:
            await plugin().details(ident)
        assert PERSON not in str(err.value)
    with pytest.raises(httpx.TimeoutException):
        await plugin().details("504")


@respx.mock
async def test_details_get_only() -> None:
    fake = FakeGrocy()
    mount(fake)
    await plugin(show_person=True).details("7")
    await plugin(show_person=False).details("ABC-12")
    assert {c.method for c in fake.calls} == {"GET"}
    assert {c.url.path for c in fake.calls} == {
        "/api/stock/products/7",
        "/api/objects/product_groups/3",
        "/api/stock/products/by-barcode/ABC-12",
    }


@pytest.mark.parametrize("show", [False, True])
@respx.mock
async def test_no_person_in_product_details_whatever_the_switch(show: bool) -> None:
    mount(FakeGrocy())
    details = await plugin(show_person=show).details("7")
    text = details.model_dump_json()
    for part in ("Zed", "Canary", "owner"):
        assert part not in text
    assert BASE not in text and KEY not in text


@respx.mock
async def test_picture_flag_follows_the_picture_file() -> None:
    answer = stock()
    answer["product"]["picture_file_name"] = ""
    mount(FakeGrocy(answer))
    assert (await plugin().details("7")).image is False


async def test_person_fact_keys_stay_the_chore_only() -> None:
    assert GrocyPlugin.person_fact_keys == frozenset({"assigned_to"})
    assert json.dumps(sorted(GrocyPlugin.person_fact_keys)) == '["assigned_to"]'
