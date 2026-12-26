# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Grocy search, facts, image source and ``recognises`` (1.9.0 P4 Task 5, #242).

All payloads are invented from Grocy's public OpenAPI file (``objects/{entity}`` with
``query[]=<field><op><value>``, ``stock/products/{id}``, ``files/{group}/{base64 name}``); the
keys and the query are canaries. The fake upstream answers like Grocy (a bare JSON array, no
total, ``400`` for an unknown object) and fails on anything but a GET.
"""

from __future__ import annotations

import asyncio
import base64
import re
import unicodedata
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

import httpx
import pytest
import respx
from app.config import get_settings
from app.images.source import ImageTarget, UpstreamImage
from app.integrations.base import (
    ImagePlugin,
    ImageTargetPlugin,
    RecognisingPlugin,
    SearchablePlugin,
)
from app.integrations.grocy import plugin as grocy_module
from app.integrations.grocy.plugin import GrocyPlugin
from app.integrations.registry import IntegrationRegistry
from app.services.errors import LookupFailedError
from app.services.lookup_service import AppLookupService

from tests.unit.integrations._bound import bound

BASE = "https://grocy.example"
WEB = "https://pantry.public.example"
KEY = "canary-grocy-key-0123456789"
QUERY_CANARY = "query-canary-7f3a"

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LABELYARD_GROCY_URL", BASE)
    monkeypatch.setenv("LABELYARD_GROCY_WEB_URL", WEB)
    monkeypatch.setenv("LABELYARD_GROCY_API_KEY", KEY)
    monkeypatch.setenv("LABELYARD_GROCY_TIMEOUT", "5.0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def product(i: int, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": str(i),  # Grocy writes integers as strings in this API
        "name": f"Milch {i}",
        "location_id": "4",
        "qu_id_stock": "3",
        "picture_file_name": None,
    }
    row.update(over)
    return row


def stock(amount: object = "2.0000", **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "stock_amount": amount,
        "quantity_unit_stock": {"id": "3", "name": "Pack", "name_plural": "Packs"},
        "location": {"id": "4", "name": "Pantry"},
    }
    body.update(over)
    return body


def _ascii_lower(text: str) -> str:
    return re.sub(r"[A-Z]", lambda m: m[0].lower(), text)


class FakeGrocy:
    """``objects/products``, ``objects/product_barcodes``, ``objects/products/<id>`` and stock."""

    def __init__(
        self,
        products: list[Any] | None = None,
        barcodes: list[Any] | None = None,
        stocks: dict[str, Any] | None = None,
        cap: int | None = None,
    ) -> None:
        self.cap = cap  # an upstream (or proxy) that answers at most this many rows a page
        self.products = products or []
        self.barcodes = barcodes or []
        self.stocks = stocks if stocks is not None else {}
        self.calls: list[httpx.Request] = []

    @staticmethod
    def _filter(rows: list[Any], conditions: list[str]) -> list[Any]:
        for cond in conditions:
            if "~" in cond:
                # Grocy's LIKE: % and _ are wildcards, only ASCII letters fold case (4.7.1 spike)
                field, value = cond.split("~", 1)
                pattern = re.compile(
                    "".join(
                        ".*" if c == "%" else "." if c == "_" else re.escape(_ascii_lower(c))
                        for c in value
                    ),
                    re.DOTALL,
                )
                rows = [r for r in rows if pattern.search(_ascii_lower(str(r.get(field, ""))))]
            else:
                field, value = cond.split("=", 1)
                rows = [r for r in rows if str(r.get(field)) == value]
        return rows

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        assert request.method == "GET", f"{request.method} {request.url.path}"
        path, params = request.url.path, request.url.params
        if path.startswith("/api/stock/products/"):
            body = self.stocks.get(path.rsplit("/", 1)[1])
            if body is None:
                return httpx.Response(400, json={"error_message": "No product"})
            return httpx.Response(200, json=body)
        if path.startswith("/api/objects/products/"):
            found = [p for p in self.products if p["id"] == path.rsplit("/", 1)[1]]
            if not found:
                return httpx.Response(400, json={"error_message": "No such object"})
            return httpx.Response(200, json=found[0])
        rows = {
            "/api/objects/products": self.products,
            "/api/objects/product_barcodes": self.barcodes,
        }[path]
        rows = self._filter(rows, params.get_list("query[]"))
        if path.endswith("/products") and params.get("order") == "name":
            rows = sorted(
                rows, key=lambda r: str(r["name"]) if isinstance(r, dict) and "name" in r else ""
            )
        offset, limit = int(params.get("offset", "0")), params.get("limit")
        size = None if limit is None else int(limit)
        if self.cap is not None:
            size = self.cap if size is None else min(size, self.cap)
        return httpx.Response(200, json=rows[offset:] if size is None else rows[offset:][:size])

    def reads(self, kind: str) -> list[httpx.Request]:
        return [c for c in self.calls if c.url.path == f"/api/objects/{kind}"]


def mount(fake: FakeGrocy) -> None:
    respx.route(host="grocy.example").mock(side_effect=fake.handle)


async def search(
    query: str = "", *, offset: int = 0, limit: int = 50, plugin: GrocyPlugin | None = None
):
    return await (plugin or bound(GrocyPlugin)).search(query, offset=offset, limit=limit)


def picture_path(name: str) -> str:
    return "/api/files/productpictures/" + quote(base64.b64encode(name.encode()).decode(), safe="")


# -- contract ---------------------------------------------------------------------------


async def test_plugin_has_the_search_image_and_recognise_parts() -> None:
    plugin = bound(GrocyPlugin)
    assert isinstance(plugin, SearchablePlugin)
    assert isinstance(plugin, ImagePlugin)
    assert isinstance(plugin, ImageTargetPlugin)
    assert isinstance(plugin, RecognisingPlugin)


# -- search -----------------------------------------------------------------------------


@respx.mock
async def test_search_by_name_and_by_barcode_merged_without_duplicates() -> None:
    fake = FakeGrocy(
        [product(1, name="Milch"), product(2, name="Milchreis"), product(3, name="Butter")],
        [
            {"id": "1", "product_id": "1", "barcode": "Milch"},
            {"id": "2", "product_id": "3", "barcode": "Milch"},
            {"id": "3", "product_id": "99", "barcode": "Milch"},  # no such product: skipped
        ],
    )
    mount(fake)
    found = await search("Milch")
    # Barcode matches first (Butter, found by its barcode), then the name matches without
    # the product the barcode already gave.
    assert [h.id for h in found.hits] == ["1", "3", "2"]
    assert len({h.id for h in found.hits}) == len(found.hits) == found.total == 3
    names = [c.url.params.get_list("query[]") for c in fake.reads("products")]
    assert names == [["name~Milch"]] * 2  # the list page, then the empty one that ends it
    assert [c.url.params.get_list("query[]") for c in fake.reads("product_barcodes")] == [
        ["barcode=Milch"]
    ]


@pytest.mark.parametrize(
    ("query", "want"),
    [("%", ["100% Saft", "a%c"]), ("ab_de", ["ab_de"]), ("a%c", ["a%c"]), ("_", ["ab_de", "a_"])],
)
@respx.mock
async def test_percent_and_underscore_in_the_query_match_literally(
    query: str, want: list[str]
) -> None:
    names = ["100% Saft", "Milch", "abcde", "ab_de", "a%c", "abc", "a_"]
    mount(FakeGrocy([product(i, name=n) for i, n in enumerate(names, 1)]))
    found = await search(query, limit=50)
    assert sorted(h.name for h in found.hits) == sorted(want)
    assert found.total == len(want)


@pytest.mark.parametrize(
    ("query", "stored"),
    [
        ("äpfel", "Äpfel"),
        ("ÄPFEL", "Äpfel"),
        ("Äpfel", "äpfel"),
        ("öl", "Öl 1l"),
        ("käse", "KÄSE"),
        ("pizza äpfel", "Pizza Äpfel"),
    ],
)
@respx.mock
async def test_non_ascii_query_finds_the_other_case_in_one_request(query: str, stored: str) -> None:
    fake = FakeGrocy([product(1, name=stored), product(2, name="Milch")])
    mount(fake)
    found = await search(query, limit=50)
    assert [h.name for h in found.hits] == [stored] and found.total == 1
    # one request: every non-ASCII character is Grocy's one-character wildcard
    wild = "".join(c if c.isascii() else "_" for c in query)
    assert [c.url.params.get_list("query[]") for c in fake.reads("products")][:1] == [
        [f"name~{wild}"]
    ] and len(fake.reads("products")) == 2  # the list page, then the empty one


@respx.mock
async def test_decomposed_query_still_matches() -> None:
    fake = FakeGrocy([product(1, name="Äpfel"), product(2, name="Milch")])
    mount(fake)
    found = await search(unicodedata.normalize("NFD", "äpfel"), limit=50)
    assert [h.id for h in found.hits] == ["1"]
    # the request carries one wildcard for the one precomposed letter, not two characters
    assert fake.reads("products")[0].url.params.get_list("query[]") == ["name~_pfel"]


@respx.mock
async def test_the_wildcard_for_a_non_ascii_letter_does_not_over_match() -> None:
    mount(FakeGrocy([product(1, name="Äpfel"), product(2, name="Opfel"), product(3, name="Apfel")]))
    found = await search("äpfel", limit=50)
    assert [h.name for h in found.hits] == ["Äpfel"]


@respx.mock
async def test_non_ascii_hits_stay_sorted_by_name() -> None:
    names = ["Zäpfchen", "äpfel", "Äpfel Mus", "Käse äh", "bäh"]
    mount(FakeGrocy([product(i, name=n) for i, n in enumerate(names, 1)]))
    found = await search("ä", limit=50)
    assert [h.name for h in found.hits] == sorted(h.name for h in found.hits)
    assert len(found.hits) == 5


@respx.mock
async def test_integer_ids_as_grocy_4_7_1_sends_them() -> None:
    mount(FakeGrocy([product(7, id=7, name="Milch")], stocks={"7": stock(1)}))
    found = await search("milch", limit=50)
    assert [h.id for h in found.hits] == ["7"] and found.total == 1
    assert found.hits[0].facts


@respx.mock
async def test_many_matches_with_non_ascii_query_keep_the_row_cap_and_the_budget() -> None:
    fake = FakeGrocy([product(i, name=f"Äpfel {i:04d}") for i in range(1, 2501)])
    mount(fake)
    found = await search("äpfel", limit=50)
    assert found.truncated is True and found.total == grocy_module.MAX_ROWS
    assert len(fake.reads("products")) <= grocy_module.MAX_ROWS // grocy_module.PAGE_ROWS + 1


@respx.mock
async def test_ascii_query_asks_once() -> None:
    fake = FakeGrocy([product(1, name="Milch")])
    mount(fake)
    await search("milch", limit=50)
    assert len({c.url.params.get_list("query[]")[0] for c in fake.reads("products")}) == 1


@respx.mock
async def test_blank_query_lists_all_products_by_name_without_a_barcode_read() -> None:
    fake = FakeGrocy([product(2, name="b"), product(1, name="a")])
    mount(fake)
    found = await search()
    assert [h.name for h in found.hits] == ["a", "b"]
    assert fake.reads("product_barcodes") == []
    assert fake.reads("products")[0].url.params.get_list("query[]") == []


@respx.mock
async def test_hit_facts_name_location_stock() -> None:
    fake = FakeGrocy([product(7, name="Milch")], stocks={"7": stock("2.0000")})
    mount(fake)
    (hit,) = (await search()).hits
    assert (hit.kind, hit.id, hit.name, hit.url) == ("product", "7", "Milch", f"{BASE}/product/7")
    assert hit.location == "Pantry"
    assert {f.key: (f.value, f.kind) for f in hit.facts} == {
        "location": ("Pantry", "text"),
        "stock": ("2 Packs", "quantity"),
    }


@respx.mock
async def test_stock_amount_is_formatted_with_the_unit_form() -> None:
    fake = FakeGrocy(
        [product(1), product(2), product(3)],
        stocks={"1": stock("1.0000"), "2": stock(0), "3": stock("0.5000")},
    )
    mount(fake)
    found = await search()
    assert [next(f.value for f in h.facts if f.key == "stock") for h in found.hits] == [
        "1 Pack",
        "0 Packs",
        "0.5 Packs",
    ]


@respx.mock
async def test_stock_missing_still_returns_hit() -> None:
    fake = FakeGrocy([product(1, name="Milch")], stocks={})  # the stock call answers 400
    mount(fake)
    found = await search()
    (hit,) = found.hits
    assert (hit.id, hit.name, hit.kind) == ("1", "Milch", "product")
    assert hit.facts == [] and hit.location is None
    assert found.total == 1
    assert [c.url.path for c in fake.calls if "/stock/" in c.url.path] == ["/api/stock/products/1"]


@respx.mock
async def test_paging_slices_the_merged_list_and_total_is_the_same() -> None:
    fake = FakeGrocy([product(i, name=f"n{i}") for i in range(1, 8)])
    mount(fake)
    plugin = bound(GrocyPlugin)
    pages = [await search(offset=o, limit=3, plugin=plugin) for o in (0, 3, 6, 40)]
    assert [[h.id for h in p.hits] for p in pages] == [["1", "2", "3"], ["4", "5", "6"], ["7"], []]
    assert [p.total for p in pages] == [7, 7, 7, 7]
    assert not any(p.truncated for p in pages)


@respx.mock
async def test_stock_is_read_only_for_the_hits_of_the_page() -> None:
    fake = FakeGrocy([product(i, name=f"n{i}") for i in range(1, 8)])
    mount(fake)
    await search(offset=2, limit=2)
    assert sorted(c.url.path for c in fake.calls if "/stock/" in c.url.path) == [
        "/api/stock/products/3",
        "/api/stock/products/4",
    ]


@respx.mock
async def test_reading_stops_at_the_row_cap_and_says_truncated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(grocy_module, "PAGE_ROWS", 3)
    monkeypatch.setattr(grocy_module, "MAX_ROWS", 6)
    fake = FakeGrocy([product(i, name=f"n{i:02d}") for i in range(1, 11)])
    mount(fake)
    found = await search(limit=50)
    assert found.truncated is True
    assert found.total == len(found.hits) == 6
    assert [c.url.params["offset"] for c in fake.reads("products")] == ["0", "3"]


@respx.mock
async def test_a_short_page_ends_the_read_and_is_not_truncated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(grocy_module, "PAGE_ROWS", 3)
    fake = FakeGrocy([product(i, name=f"n{i}") for i in range(1, 6)])
    mount(fake)
    found = await search(limit=50)
    assert found.truncated is False and found.total == 5
    # the read ends only on an empty page: 3 rows, 2 rows, then the empty one at offset 5
    assert [c.url.params["offset"] for c in fake.reads("products")] == ["0", "3", "5"]


@respx.mock
async def test_upstream_that_ignores_the_limit_gives_the_whole_list_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(grocy_module, "PAGE_ROWS", 2)
    rows = [product(i, name=f"n{i}") for i in range(1, 6)]
    respx.route(host="grocy.example", path="/api/objects/products").mock(
        return_value=httpx.Response(200, json=rows)
    )
    respx.route(host="grocy.example", path__startswith="/api/stock/").mock(
        return_value=httpx.Response(400, json={})
    )
    found = await search(limit=50)
    assert [h.id for h in found.hits] == ["1", "2", "3", "4", "5"] and found.total == 5


@respx.mock
async def test_a_clamped_page_size_loses_no_rows() -> None:
    fake = FakeGrocy([product(i, name=f"n{i:03d}") for i in range(1, 251)], cap=40)
    mount(fake)
    found = await search(limit=50)
    assert found.total == 250 and found.truncated is False
    assert len(found.hits) == 50
    # advances by what came back (40), and ends on the empty page at offset 250
    offsets = [int(c.url.params["offset"]) for c in fake.reads("products")]
    assert offsets == [0, 40, 80, 120, 160, 200, 240, 250]


@respx.mock
async def test_a_clamped_read_still_says_truncated_at_the_row_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(grocy_module, "MAX_ROWS", 100)
    mount(FakeGrocy([product(i, name=f"n{i:03d}") for i in range(1, 251)], cap=40))
    found = await search(limit=50)
    assert found.truncated is True and found.total == 80  # two reads of 40: the page budget


@respx.mock
async def test_a_one_row_per_page_upstream_costs_a_bounded_number_of_requests() -> None:
    fake = FakeGrocy([product(i, name=f"n{i:04d}") for i in range(1, 301)], cap=1)
    mount(fake)
    found = await search(limit=50)
    budget = grocy_module.MAX_ROWS // grocy_module.PAGE_ROWS + 1
    assert len(fake.reads("products")) == budget
    assert found.truncated is True and found.total == budget


@respx.mock
async def test_the_page_budget_holds_for_a_non_ascii_query_too() -> None:
    fake = FakeGrocy([product(i, name=f"Äpfel {i:04d}") for i in range(1, 301)], cap=1)
    mount(fake)
    found = await search("äpfel", limit=50)
    assert len(fake.reads("products")) == grocy_module.MAX_ROWS // grocy_module.PAGE_ROWS + 1
    assert found.truncated is True


@respx.mock
async def test_an_empty_list_is_one_read_and_no_hits() -> None:
    fake = FakeGrocy([])
    mount(fake)
    found = await search(limit=50)
    assert found.total == 0 and found.hits == () and found.truncated is False
    assert len(fake.reads("products")) == 1


@respx.mock
async def test_exactly_one_full_page_needs_a_second_read_that_is_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(grocy_module, "PAGE_ROWS", 3)
    fake = FakeGrocy([product(i, name=f"n{i}") for i in range(1, 4)])
    mount(fake)
    found = await search(limit=50)
    assert found.total == 3 and found.truncated is False
    assert [c.url.params["offset"] for c in fake.reads("products")] == ["0", "3"]


@respx.mock
async def test_limit_is_bounded_to_the_plugin_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(grocy_module, "MAX_LIMIT", 4)
    fake = FakeGrocy([product(i, name=f"n{i:02d}") for i in range(1, 11)])
    mount(fake)
    found = await search(limit=10_000)
    assert len(found.hits) == 4 and found.total == 10
    assert len([c for c in fake.calls if "/stock/" in c.url.path]) == 4


@respx.mock
async def test_malformed_rows_are_skipped_not_crash() -> None:
    fake = FakeGrocy(
        [None, "x", {"name": "no id"}, {"id": "abc", "name": "bad"}, {"id": True}, product(4)],
        [{"product_id": None, "barcode": "x"}, 5, {"product_id": "x"}],
    )
    mount(fake)
    found = await search()
    assert [h.id for h in found.hits] == ["4"]


@respx.mock
async def test_text_bounded_and_hidden_characters_dropped() -> None:
    long = "x" * 10_000
    fake = FakeGrocy(
        [product(1, name="A‮B​C" + long)],
        stocks={"1": stock(location={"name": long})},
    )
    mount(fake)
    (hit,) = (await search()).hits
    assert "‮" not in hit.name and "​" not in hit.name
    texts = [hit.name, hit.location, *(f.value for f in hit.facts)]
    assert texts and all(t is not None and len(t) <= grocy_module.TEXT_MAX for t in texts)


@respx.mock
async def test_search_issues_only_get_requests() -> None:
    fake = FakeGrocy([product(1)], [{"product_id": "1", "barcode": "x"}], {"1": stock()})
    mount(fake)
    await search("x")
    await search("", offset=1, limit=1)
    assert fake.calls and {c.method for c in fake.calls} == {"GET"}


@respx.mock
async def test_query_with_ampersand_equals_hash_is_quoted() -> None:
    fake = FakeGrocy([product(1)], [{"product_id": "1", "barcode": "a&b=c#d"}])
    mount(fake)
    await search("a&b=c#d")
    for kind, field in (("products", "name~"), ("product_barcodes", "barcode=")):
        (call,) = fake.reads(kind)
        assert b"a%26b%3Dc%23d" in call.url.query
        assert call.url.params.get_list("query[]") == [f"{field}a&b=c#d"]
        assert call.url.fragment == ""


# -- errors -----------------------------------------------------------------------------


@pytest.fixture
def registered() -> Iterator[GrocyPlugin]:
    plugin = bound(GrocyPlugin)
    IntegrationRegistry.clear()
    IntegrationRegistry.register(plugin)
    yield plugin
    IntegrationRegistry.clear()


@pytest.mark.parametrize("status", [401, 429, 500])
@respx.mock
async def test_search_upstream_401_429_500_map_to_lookup_failed(
    registered: GrocyPlugin, status: int
) -> None:
    respx.route(host="grocy.example").mock(return_value=httpx.Response(status))
    with pytest.raises(LookupFailedError) as caught:
        await AppLookupService().search("grocy", QUERY_CANARY, offset=0, limit=10)
    for secret in (KEY, BASE, QUERY_CANARY):
        assert secret not in str(caught.value)


@pytest.mark.parametrize(
    "failure",
    [httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow"), httpx.ConnectError("refused")],
)
@respx.mock
async def test_search_timeout_maps_to_lookup_failed(
    registered: GrocyPlugin, failure: Exception
) -> None:
    respx.route(host="grocy.example").mock(side_effect=failure)
    with pytest.raises(LookupFailedError) as caught:
        await AppLookupService().search("grocy", "x", offset=0, limit=10)
    assert KEY not in str(caught.value) and BASE not in str(caught.value)


@pytest.mark.parametrize("status", [401, 403, 429, 502, 503, 504])
@respx.mock
async def test_stock_call_failing_systemically_fails_the_search(
    registered: GrocyPlugin, status: int
) -> None:
    respx.route(host="grocy.example", path="/api/objects/products").mock(
        return_value=httpx.Response(200, json=[product(1)])
    )
    respx.route(host="grocy.example", path__startswith="/api/stock/").mock(
        return_value=httpx.Response(status)
    )
    with pytest.raises(LookupFailedError):
        await AppLookupService().search("grocy", "", offset=0, limit=10)


@pytest.mark.parametrize("bad", [httpx.Response(500), httpx.Response(200, text="<html>no json")])
@respx.mock
async def test_one_product_with_broken_stock_gives_no_facts_not_a_failed_search(
    bad: httpx.Response,
) -> None:
    respx.route(host="grocy.example", path="/api/objects/products").mock(
        return_value=httpx.Response(200, json=[product(1), product(2), product(3)])
    )
    respx.route(host="grocy.example", path="/api/stock/products/2").mock(return_value=bad)
    respx.route(host="grocy.example", path__regex=r"/api/stock/products/[13]").mock(
        return_value=httpx.Response(200, json=stock())
    )
    found = await search(limit=10)
    assert [h.id for h in found.hits] == ["1", "2", "3"]
    assert [bool(h.facts) for h in found.hits] == [True, False, True]


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("slow"), httpx.ConnectError("refused")])
@respx.mock
async def test_stock_transport_error_fails_the_search(failure: Exception) -> None:
    respx.route(host="grocy.example", path="/api/objects/products").mock(
        return_value=httpx.Response(200, json=[product(1)])
    )
    respx.route(host="grocy.example", path__startswith="/api/stock/").mock(side_effect=failure)
    with pytest.raises(httpx.TransportError):
        await search(limit=10)


@respx.mock
async def test_barcode_products_are_read_in_parallel() -> None:
    live = peak = 0

    async def one(request: httpx.Request) -> httpx.Response:
        nonlocal live, peak
        live += 1
        peak = max(peak, live)
        await asyncio.sleep(0.02)
        live -= 1
        pid = request.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, json=product(int(pid)))

    respx.route(host="grocy.example", path="/api/objects/product_barcodes").mock(
        return_value=httpx.Response(
            200, json=[{"product_id": str(i), "barcode": "4001"} for i in range(1, 9)]
        )
    )
    respx.route(host="grocy.example", path__regex=r"/api/objects/products/\d+").mock(
        side_effect=one
    )
    respx.route(host="grocy.example", path="/api/objects/products").mock(
        return_value=httpx.Response(200, json=[])
    )
    respx.route(host="grocy.example", path__startswith="/api/stock/").mock(
        return_value=httpx.Response(400, json={})
    )
    found = await search("4001", limit=50)
    assert [h.id for h in found.hits] == [str(i) for i in range(1, 9)]  # barcode order kept
    assert peak > 1, "the barcode products were read one after the other"


@respx.mock
async def test_query_not_echoed_in_error(registered: GrocyPlugin) -> None:
    for payload in ({"error": "nope"}, "nope", None, 7):
        respx.route(host="grocy.example").mock(return_value=httpx.Response(200, json=payload))
        with pytest.raises(LookupFailedError) as caught:
            await AppLookupService().search("grocy", QUERY_CANARY, offset=0, limit=10)
        assert QUERY_CANARY not in str(caught.value) and QUERY_CANARY not in repr(caught.value)


# -- recognises -------------------------------------------------------------------------


@respx.mock(assert_all_called=False)
async def test_canonical_id_digits_and_product_link() -> None:
    plugin = bound(GrocyPlugin)  # no route mounted: any request would raise
    for text, canonical in {
        "12": "12",
        " 12 ": "12",
        "007": "007",  # it may be a barcode: see the image spellings test
        f"{WEB}/product/12": "12",
        f"{WEB}/product/12/": "12",
    }.items():
        assert plugin.canonical_id(text) == canonical, text
        assert plugin.recognises(text) is True
    for text in (
        "",
        "  ",
        "abc",
        "4006381333931",  # an EAN is found by the text search, not taken for an id
        "12345678",
        "-1",
        "1 2",
        "loc:12",
        f"{WEB}/product/12/edit",
        f"{WEB}/product/abc",
        f"{WEB}/chore/12",
        "https://evil.example/product/12",
        "http://pantry.public.example/product/12",
        f"{WEB}.evil.example/product/12",
        f"{WEB}/product/12?x=1",
        f"{WEB}/product/12#x",
    ):
        assert plugin.canonical_id(text) is None, text
        assert plugin.recognises(text) is False
    assert respx.calls.call_count == 0


async def test_product_link_needs_a_web_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_GROCY_WEB_URL", "")
    get_settings.cache_clear()
    plugin = bound(GrocyPlugin)
    assert plugin.canonical_id(f"{WEB}/product/12") is None
    assert plugin.canonical_id("12") == "12"


# -- image target -----------------------------------------------------------------------


@respx.mock
async def test_image_target_carries_the_api_key_header() -> None:
    fake = FakeGrocy([product(1)])
    mount(fake)
    plugin = bound(GrocyPlugin)
    target = plugin.image_target()
    assert isinstance(target, ImageTarget)
    assert target.base_url == BASE
    await search(plugin=plugin)
    sent = fake.calls[-1].headers["grocy-api-key"]
    assert dict(target.auth_headers())["GROCY-API-KEY"] == sent == KEY


async def test_image_target_repr_never_contains_the_key() -> None:
    target = bound(GrocyPlugin).image_target()
    assert target is not None
    for shown in (repr(target), str(target), f"{target}", target.base_key):
        assert KEY not in shown
    assert len(target.base_key) == 64


async def test_image_target_follows_the_address(monkeypatch: pytest.MonkeyPatch) -> None:
    first = bound(GrocyPlugin).image_target()
    monkeypatch.setenv("LABELYARD_GROCY_URL", "https://other.example")
    get_settings.cache_clear()
    second = bound(GrocyPlugin).image_target()
    assert first is not None and second is not None and first.base_key != second.base_key


async def test_image_target_none_when_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_GROCY_URL", "")
    get_settings.cache_clear()
    assert bound(GrocyPlugin).image_target() is None


# -- image ------------------------------------------------------------------------------


@respx.mock
async def test_picture_path_is_base64_file_name_under_base() -> None:
    mount(
        FakeGrocy(
            [product(5, picture_file_name="milch.jpg"), product(6, picture_file_name="a.png")]
        )
    )
    plugin = bound(GrocyPlugin)
    assert await plugin.image("5") == UpstreamImage(picture_path("milch.jpg"))
    assert (await plugin.image("5")) == UpstreamImage("/api/files/productpictures/bWlsY2guanBn")
    # The "=" padding of the base64 name is one path character, quoted.
    assert await plugin.image("6") == UpstreamImage("/api/files/productpictures/YS5wbmc%3D")
    found = await search(plugin=plugin)
    assert [h.image for h in found.hits] == [True, True]


@respx.mock
async def test_product_without_picture_has_image_false() -> None:
    fake = FakeGrocy(
        [
            product(1, picture_file_name=None),
            product(2, picture_file_name=""),
            product(3, picture_file_name="  "),
            product(4, picture_file_name=5),
            product(5, picture_file_name="x.jpg"),
        ]
    )
    mount(fake)
    plugin = bound(GrocyPlugin)
    found = await search(plugin=plugin)
    assert [h.image for h in found.hits] == [False, False, False, False, True]
    for pid in ("1", "2", "3", "4"):
        assert await plugin.image(pid) is None


@respx.mock
async def test_picture_name_whose_base64_form_has_a_slash_is_refused() -> None:
    # "ab?" encodes to "YWI/": a "/" inside the one path segment, which the image proxy refuses
    # (it would name another path). No picture is promised and none is fetched.
    mount(FakeGrocy([product(1, picture_file_name="ab?")]))
    plugin = bound(GrocyPlugin)
    assert await plugin.image("1") is None
    assert [h.image for h in (await search(plugin=plugin)).hits] == [False]


@respx.mock
async def test_image_resolves_a_barcode_like_lookup_does() -> None:
    respx.route(host="grocy.example", path="/api/objects/products/4006381333931").mock(
        return_value=httpx.Response(400, json={"error_message": "No such object"})
    )
    respx.route(host="grocy.example", path="/api/stock/products/by-barcode/4006381333931").mock(
        return_value=httpx.Response(200, json={"product": product(9, picture_file_name="e.jpg")})
    )
    assert await bound(GrocyPlugin).image("4006381333931") == UpstreamImage(picture_path("e.jpg"))


@respx.mock
async def test_image_of_an_unknown_product_raises_not_found() -> None:
    from app.integrations.grocy.plugin import GrocyNotFoundError

    respx.route(host="grocy.example", path="/api/objects/products/999").mock(
        return_value=httpx.Response(400, json={"error_message": "No such object"})
    )
    respx.route(host="grocy.example", path="/api/stock/products/by-barcode/999").mock(
        return_value=httpx.Response(400, json={"error_message": "Unknown barcode"})
    )
    with pytest.raises(GrocyNotFoundError):
        await bound(GrocyPlugin).image("999")
