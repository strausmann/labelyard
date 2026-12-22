# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Snipe-IT item details and the person-names switch (1.9.0 P4 Task 8b, #244, ADR 0080).

All payloads are invented and shaped like Snipe-IT's ``/hardware`` and ``/locations`` answers;
the key, the addresses and the person are canaries. The fake upstream fails on anything but GET.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import unicodedata
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import respx
from app.config import get_settings
from app.integrations.base import DetailsPlugin
from app.integrations.registry import IntegrationRegistry
from app.integrations.snipeit.plugin import SnipeITPlugin
from app.services.errors import AppLookupNotFoundError, LookupFailedError
from app.services.lookup_service import AppLookupService

from tests.unit.integrations._bound import bound

BASE = "https://snipe-it.example"
WEB = "https://snipe.public.example"
KEY = "canary-snipe-key-0123456789"
PERSON = "Zed Canary"
#: The day the canary person got the asset: part of the person, so it is masked with the name.
CHECKOUT_CANARY = "2031-07-19"
#: The non-person asset keys confirmed against Snipe-IT v8.8.7 (snipeit-spike.md).
SAFE_KEYS = (
    "asset_tag",
    "name",
    "serial",
    "model",
    "model_number",
    "manufacturer",
    "category",
    "status_label",
    "location",
    "rtd_location",
    "company",
    "supplier",
)
SWITCH = "integrations.snipeit.show_person_names"

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LABELYARD_SNIPEIT_URL", BASE)
    monkeypatch.setenv("LABELYARD_SNIPEIT_WEB_URL", WEB)
    monkeypatch.setenv("LABELYARD_SNIPEIT_API_KEY", KEY)
    monkeypatch.setenv("LABELYARD_SNIPEIT_TIMEOUT", "5.0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def full_asset(**over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": 42,
        "name": "Laptop Nine",
        "asset_tag": "AT-0042",
        "serial": "SN-42",
        "model": {"id": 1, "name": "ThinkPad X1"},
        "manufacturer": {"id": 2, "name": "Lenovo"},
        "category": {"id": 3, "name": "Laptops"},
        "status_label": {"id": 4, "name": "Deployed", "status_meta": "deployed"},
        "assigned_to": {
            "id": 9,
            "username": "zcanary",
            "name": PERSON,
            "first_name": "Zed",
            "last_name": "Canary",
            "email": "zed@example.invalid",
            "type": "user",
        },
        "location": {"id": 5, "name": "SH-A"},
        "rtd_location": {"id": 6, "name": "Store room"},
        "company": {"id": 7, "name": "Example Ltd"},
        "supplier": {"id": 8, "name": "Parts Inc"},
        "purchase_date": {"date": "2024-03-01", "formatted": "01.03.2024"},
        "purchase_cost": "1,234.50",
        "currency": "EUR",
        "last_audit_date": {"datetime": "2025-02-03 10:11:12", "formatted": "03.02.2025 10:11"},
        "next_audit_date": {"date": "2026-02-03", "formatted": "03.02.2026"},
        # Snipe-IT's ``getFormattedDateObject(..., 'datetime')``: belongs to the assignee (D10).
        "last_checkout": {"datetime": CHECKOUT_CANARY + " 08:09:10", "formatted": "19.07.2031"},
        "notes": "kept in the bag",
        "image": f"{WEB}/uploads/assets/a.png",
    }
    row.update(over)
    return row


def full_location(**over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": 5,
        "name": "SH-5 - Shelf five",
        "parent": {"id": 1, "name": "Cellar"},
        "address": "1 Example Road",
        "address2": "",
        "city": "Sampletown",
        "state": None,
        "zip": "12345",
        "country": "DE",
        "assets_count": 12,
        "manager": {"id": 9, "name": PERSON},
        "image": "",
    }
    row.update(over)
    return row


class FakeSnipe:
    """The single-item routes and the two list routes of Snipe-IT, GET only."""

    def __init__(self, asset: dict[str, Any] | None = None, *, status: int = 200) -> None:
        self.asset = asset
        self.status = status
        self.location = full_location()
        self.assets: list[dict[str, Any]] = []
        self.calls: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        assert request.method == "GET", f"{request.method} {request.url.path}"
        path = request.url.path
        if self.status != 200:
            return httpx.Response(self.status, json={"messages": f"denied for {PERSON}"})
        if path.startswith("/api/v1/hardware/bytag/"):
            return httpx.Response(200, json=self.asset) if self.asset else httpx.Response(404)
        if path == "/api/v1/locations/5":
            return httpx.Response(200, json=self.location)
        if path == "/api/v1/locations":
            return httpx.Response(200, json={"total": 0, "rows": []})
        if path == "/api/v1/hardware":
            return httpx.Response(200, json={"total": len(self.assets), "rows": self.assets})
        return httpx.Response(404)


def mount(fake: FakeSnipe) -> None:
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)


def plugin(*, show_person: bool | None = None) -> SnipeITPlugin:
    p = bound(SnipeITPlugin)
    if show_person is not None:
        assert p._store is not None
        p._store._values[SWITCH] = show_person
    return p


def by_key(details: Any) -> dict[str, tuple[Any, ...]]:
    return {f.key: (f.value, f.kind, f.currency, f.person) for f in details.fields}


# -- contract and mapping ---------------------------------------------------------------


async def test_plugin_is_a_details_plugin_with_one_person_key() -> None:
    p = plugin()
    assert isinstance(p, DetailsPlugin)
    assert p.person_fact_keys == frozenset({"assigned_to"})


@respx.mock
async def test_asset_fields_in_fixed_order() -> None:
    mount(FakeSnipe(full_asset()))
    details = await plugin(show_person=True).details("AT-0042")
    assert (details.title, details.kind, details.image) == ("Laptop Nine", "asset", True)
    assert [f.key for f in details.fields] == [
        "tag",
        "name",
        "model",
        "manufacturer",
        "serial",
        "category",
        "status",
        "assigned_to",
        "checked_out",
        "location",
        "default_location",
        "company",
        "supplier",
        "purchase_date",
        "purchase_cost",
        "last_audit",
        "next_audit",
    ]
    assert by_key(details)["status"] == ("Deployed", "badge", None, False)
    assert by_key(details)["default_location"] == ("Store room", "text", None, False)


@respx.mock
async def test_missing_fields_omitted_never_none_text() -> None:
    sparse = {"id": 7, "asset_tag": "AT-0007", "name": None, "serial": "", "model": {"name": " "}}
    mount(FakeSnipe(sparse))
    details = await plugin().details("AT-0007")
    assert [f.key for f in details.fields] == ["tag"]
    assert details.restricted == []
    assert details.title == "AT-0007"
    text = details.model_dump_json()
    assert "None" not in text and '"null"' not in text


@respx.mock
async def test_money_and_date_are_typed_values_not_formatted() -> None:
    mount(FakeSnipe(full_asset()))
    fields = by_key(await plugin().details("AT-0042"))
    # Snipe-IT's asset answer has no currency (a location has one): the cost is a plain amount,
    # even when a payload carries a stray ``currency`` key.
    assert fields["purchase_cost"] == ("1234.50", "money", None, False)
    assert fields["purchase_date"] == ("2024-03-01", "date", None, False)
    assert fields["last_audit"] == ("2025-02-03", "date", None, False)
    assert fields["next_audit"] == ("2026-02-03", "date", None, False)


@pytest.mark.parametrize(
    ("raw", "typed"),
    [
        ("1,234.50", "1234.50"),
        ("1.234,50", "1234.50"),
        ("1234", "1234"),
        ("12.5", "12.5"),
        (1234.5, "1234.5"),
        ("free", None),
        ("", None),
    ],
)
@respx.mock
async def test_purchase_cost_forms(raw: object, typed: str | None) -> None:
    mount(FakeSnipe(full_asset(purchase_cost=raw)))
    fields = by_key(await plugin().details("AT-0042"))
    assert fields.get("purchase_cost", (None,))[0] == typed


@respx.mock
async def test_location_fields() -> None:
    mount(FakeSnipe())
    details = await plugin(show_person=True).details("loc:5")
    assert (details.title, details.kind) == ("SH-5 - Shelf five", "location")
    assert [(f.key, f.value, f.kind) for f in details.fields] == [
        ("name", "SH-5 - Shelf five", "text"),
        ("code", "SH-5", "text"),
        ("parent", "Cellar", "text"),
        ("address", "1 Example Road, 12345 Sampletown, DE", "text"),
        ("asset_count", "12", "quantity"),
    ]
    # The location's manager is a person that is never read, switch or not.
    assert PERSON not in details.model_dump_json()


@respx.mock
async def test_base_address_and_key_never_in_details() -> None:
    mount(FakeSnipe(full_asset(notes=f"{BASE}/x {KEY}", image=f"{BASE}/uploads/a.png")))
    for identifier in ("AT-0042", "loc:5"):
        text = (await plugin(show_person=True).details(identifier)).model_dump_json()
        for secret in (BASE, KEY, "snipe-it.example", "zed@example.invalid", "zcanary"):
            assert secret not in text


# -- the switch -----------------------------------------------------------------------


@respx.mock
async def test_assigned_to_masked_when_switch_off() -> None:
    mount(FakeSnipe(full_asset()))
    details = await plugin(show_person=False).details("AT-0042")
    assert by_key(details)["assigned_to"] == (None, "text", None, True)
    assert details.restricted == ["assigned_to"]
    assert PERSON not in details.model_dump_json()
    assert "Zed" not in details.model_dump_json()


@respx.mock
async def test_assigned_to_present_when_switch_on() -> None:
    mount(FakeSnipe(full_asset()))
    details = await plugin(show_person=True).details("AT-0042")
    assert by_key(details)["assigned_to"] == (PERSON, "text", None, True)
    assert details.restricted == []


@respx.mock
async def test_checkout_date_is_a_typed_date_that_follows_the_person() -> None:
    mount(FakeSnipe(full_asset()))
    details = await plugin(show_person=True).details("AT-0042")
    assert by_key(details)["checked_out"] == (CHECKOUT_CANARY, "date", None, False)


@respx.mock
async def test_checkout_date_absent_when_switch_off() -> None:
    mount(FakeSnipe(full_asset()))
    details = await plugin(show_person=False).details("AT-0042")
    assert "checked_out" not in by_key(details)
    assert details.restricted == [
        "assigned_to"
    ]  # the date is left out, not masked as a row of its own
    text = details.model_dump_json()
    assert CHECKOUT_CANARY not in text and "2031" not in text and "19.07.2031" not in text


@respx.mock
async def test_turning_the_switch_off_between_two_reads_hides_name_and_day() -> None:
    """The hub keeps no copy of an answer: the read after the switch change is already masked."""
    mount(FakeSnipe(full_asset()))
    p = plugin(show_person=True)
    first = await p.details("AT-0042")
    assert by_key(first)["assigned_to"][0] == PERSON
    assert by_key(first)["checked_out"][0] == CHECKOUT_CANARY
    assert p._store is not None
    p._store._values[SWITCH] = False
    second = await p.details("AT-0042")
    text = second.model_dump_json()
    assert PERSON not in text
    assert "2031" not in text and "19.07.2031" not in text
    assert "checked_out" not in by_key(second)
    assert second.restricted == ["assigned_to"]


@respx.mock
@pytest.mark.parametrize("last_checkout", [None, "", "soon", {"datetime": "never"}, {}])
async def test_checkout_date_needs_a_readable_date(last_checkout: object) -> None:
    mount(FakeSnipe(full_asset(last_checkout=last_checkout)))
    assert "checked_out" not in by_key(await plugin(show_person=True).details("AT-0042"))


@respx.mock
async def test_unassigned_asset_has_no_checkout_date_even_with_an_old_one() -> None:
    mount(
        FakeSnipe(full_asset(assigned_to=None))
    )  # Snipe-IT keeps ``last_checkout`` after a check-in
    assert "checked_out" not in by_key(await plugin(show_person=True).details("AT-0042"))


@respx.mock
async def test_assignee_without_display_name_uses_first_and_last_name() -> None:
    mount(FakeSnipe(full_asset(assigned_to={"id": 9, "first_name": "Zed", "last_name": "Canary"})))
    assert by_key(await plugin(show_person=True).details("AT-0042"))["assigned_to"][0] == PERSON


@respx.mock
async def test_unassigned_asset_has_no_person_row_and_nothing_restricted() -> None:
    mount(FakeSnipe(full_asset(assigned_to=None)))
    details = await plugin(show_person=False).details("AT-0042")
    assert "assigned_to" not in by_key(details)
    assert details.restricted == []


@respx.mock
async def test_status_stays_when_switch_off() -> None:
    mount(FakeSnipe(full_asset()))
    details = await plugin(show_person=False).details("AT-0042")
    assert by_key(details)["status"] == ("Deployed", "badge", None, False)


async def test_switch_defaults_false() -> None:
    from app.settings_store.registry import SETTINGS, person_switch_key

    assert person_switch_key("snipeit") == SWITCH
    assert SETTINGS[SWITCH].kind == "bool"
    assert SETTINGS[SWITCH].default is False
    assert SETTINGS[SWITCH].env_field is None
    assert plugin()._store is not None
    assert plugin()._store.get(SWITCH) is False  # type: ignore[union-attr]
    for app in ("spoolman", "kept", "paperless", "nope"):
        assert person_switch_key(app) is None


# -- searching by a person's name -------------------------------------------------------


def _fold(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    ).casefold()


def _texts(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for v in value.values() for t in _texts(v)]
    if isinstance(value, list):
        return [t for v in value for t in _texts(v)]
    return []


def _cell(row: dict[str, Any], key: str) -> str | None:
    """What Snipe-IT's filter compares for ``key``: the name of a related object, else the text."""
    value = row.get(key)
    if isinstance(value, dict):
        value = value.get("name")
    return None if value in (None, "") else str(value)


def _upstream_matches(cell: str | None, term: str) -> bool:
    """One filter value as Snipe-IT v8.8.7 reads it (measured, snipeit-spike.md)."""
    low = term.casefold()
    if low.startswith(("!", "not:")):
        rest = term[1:] if low.startswith("!") else term[4:]
        return cell is not None and _fold(rest) not in _fold(cell)
    if low == "is:null":
        return cell is None
    if low.startswith("is:"):
        return cell is not None and _fold(term[3:]) == _fold(cell)
    if cell is None:
        return term == ""
    pattern = "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in _fold(term))
    return re.search(pattern, _fold(cell)) is not None


class SearchingSnipe:
    """Snipe-IT's list routes with its two matching modes, GET only.

    ``search=`` works like Snipe-IT's global search: every whitespace token must occur in some
    field of the row, the assignee and the location's manager included, case- and accent-blind.
    ``filter={...}&filter_operator=or`` matches the named fields only. ``ignores_filter`` is an
    old Snipe-IT that does not know the filter and lists every row.
    """

    def __init__(
        self, assets: list[dict[str, Any]], locations: list[dict[str, Any]] | None = None
    ) -> None:
        self.assets = assets
        self.locations = locations or []
        self.ignores_filter = False
        self.clamp = 1000  # Snipe-IT's MAX_RESULTS: rows per page, whatever limit is asked
        self.calls: list[httpx.Request] = []

    def _match(self, rows: list[dict[str, Any]], params: httpx.QueryParams) -> list[Any]:
        if "search" in params:
            tokens = _fold(params["search"]).split()
            return [r for r in rows if all(any(t in _fold(x) for x in _texts(r)) for t in tokens)]
        if "filter" in params and not self.ignores_filter:
            wanted = json.loads(params["filter"])
            assert params.get("filter_operator") == "or"
            return [
                r
                for r in rows
                if any(_upstream_matches(_cell(r, k), str(v)) for k, v in wanted.items())
            ]
        return rows

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        assert request.method == "GET", f"{request.method} {request.url.path}"
        params = request.url.params
        rows = self.locations if request.url.path.endswith("/locations") else self.assets
        found = self._match(rows, params)
        limit, offset = (
            min(int(params.get("limit", "50")), self.clamp),
            int(params.get("offset", "0")),
        )
        return httpx.Response(
            200, json={"total": len(found), "rows": found[offset : offset + limit]}
        )

    def reads(self, kind: str) -> list[httpx.QueryParams]:
        return [c.url.params for c in self.calls if c.url.path.endswith(f"/{kind}")]


def _assigned(i: int, person_name: str = PERSON, **over: Any) -> dict[str, Any]:
    first, _, last = person_name.partition(" ")
    person = {"id": 9, "name": person_name, "first_name": first, "last_name": last, "type": "user"}
    row = {"id": i, "asset_tag": f"AT-{i}", "name": f"Laptop {i}", "assigned_to": person, **over}
    return full_asset(**row)


@pytest.mark.parametrize("query", ["zed canary", "Zed Canary", "ZED", "canary", "Zëd Cañary"])
@respx.mock
async def test_person_name_finds_nothing_with_switch_off(query: str) -> None:
    fake = SearchingSnipe(
        [_assigned(1), _assigned(2, "Zëd Cañary")],
        [full_location(id=3, name="SH-3 - Store", manager={"name": PERSON})],
    )
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    found = await plugin(show_person=False).search(query, offset=0, limit=10)
    assert (found.hits, found.total) == ((), 0)
    # The assets are asked by their own fields only, never by Snipe-IT's global search.
    for read in fake.reads("hardware"):
        assert "search" not in read
        assert set(json.loads(read["filter"])) == set(SAFE_KEYS)


@respx.mock
async def test_person_name_finds_assets_with_switch_on() -> None:
    fake = SearchingSnipe([_assigned(1), _assigned(2)])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    found = await plugin(show_person=True).search("zed canary", offset=0, limit=10)
    assert [h.id for h in found.hits] == ["AT-1", "AT-2"]
    assert found.total == 2
    assert all("search" in r for r in fake.reads("hardware"))


@respx.mock
async def test_name_tag_and_serial_still_found_with_switch_off() -> None:
    fake = SearchingSnipe(
        [
            _assigned(1, name="Canary test rig"),
            _assigned(2, serial="SN-CANARY-2"),
            _assigned(3),
            _assigned(4, asset_tag="CANARY-4"),
        ],
        [
            full_location(id=5, name="Canary room"),
            full_location(id=6, name="SH-6 - Hall", manager={"name": PERSON}),
        ],
    )
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    found = await plugin(show_person=False).search("canary", offset=0, limit=10)
    assert [h.id for h in found.hits] == ["loc:5", "AT-1", "AT-2", "CANARY-4"]
    assert found.total == 4


@respx.mock
async def test_totals_are_the_same_on_every_page_with_switch_off() -> None:
    assets = [_assigned(i, name=f"Canary rig {i}") for i in range(1, 77)]
    assets += [_assigned(i) for i in range(77, 81)]  # matched by their assignee only
    fake = SearchingSnipe(assets, [full_location(id=1, name="Canary shelf")])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    seen: list[str] = []
    totals: set[int] = set()
    for offset in range(0, 100, 25):
        page = await p.search("canary", offset=offset, limit=25)
        totals.add(page.total)
        seen += [h.id for h in page.hits]
    assert totals == {77}
    assert len(seen) == len(set(seen)) == 77
    assert not {f"AT-{i}" for i in range(77, 81)} & set(seen)


@respx.mock
async def test_an_upstream_that_ignores_the_filter_fails_closed() -> None:
    fake = SearchingSnipe([_assigned(1, name="Canary rig"), _assigned(2)])
    fake.ignores_filter = True
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    found = await plugin(show_person=False).search("canary", offset=0, limit=10)
    assert [h.id for h in found.hits] == ["AT-1"]
    assert PERSON not in "".join(h.model_dump_json() for h in found.hits)


@respx.mock
async def test_location_matched_by_its_manager_only_is_left_out_and_not_counted() -> None:
    fake = SearchingSnipe(
        [],
        [full_location(id=i, name=f"SH-{i} - Hall", manager={"name": PERSON}) for i in (1, 2)]
        + [full_location(id=3, name="Zed storage")],
    )
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    first = await p.search("zed", offset=0, limit=1)
    second = await p.search("zed", offset=1, limit=1)
    assert [h.id for h in first.hits] == ["loc:3"]
    assert second.hits == ()
    assert first.total == second.total == 1


@respx.mock
async def test_filter_with_ampersand_equals_hash_is_quoted_with_switch_off() -> None:
    fake = SearchingSnipe([_assigned(1, name="a&b=c#d")])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    found = await plugin(show_person=False).search("a&b=c#d", offset=0, limit=10)
    assert [h.id for h in found.hits] == ["AT-1"]
    (read,) = fake.reads("hardware")
    assert json.loads(read["filter"]) == dict.fromkeys(SAFE_KEYS, "a&b=c#d")
    assert fake.calls[-1].url.fragment == ""


@respx.mock
async def test_the_filter_names_exactly_the_safe_keys_and_never_a_person_key() -> None:
    fake = SearchingSnipe([_assigned(1, name="Canary rig")])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    await plugin(show_person=False).search("canary", offset=0, limit=10)
    (read,) = fake.reads("hardware")
    sent = set(json.loads(read["filter"]))
    assert sent == set(SAFE_KEYS)
    for key in (
        "assigned_to",
        "created_by",
        "notes",
        "order_number",
        "_snipeit_owner_1",
        "last_checkout",
    ):
        assert key not in sent


@pytest.mark.parametrize(
    ("key", "row_over"),
    [
        ("model", {"model": {"id": 1, "name": "Zenbook 14"}}),
        ("model_number", {"model_number": "ZEN-14-QX"}),
        ("manufacturer", {"manufacturer": {"id": 2, "name": "Zenco"}}),
        ("category", {"category": {"id": 3, "name": "Zen laptops"}}),
        ("status_label", {"status_label": {"id": 4, "name": "Zen ready"}}),
        ("location", {"location": {"id": 5, "name": "Zen hall"}}),
        ("rtd_location", {"rtd_location": {"id": 6, "name": "Zen store"}}),
        ("company", {"company": {"id": 7, "name": "Zen Ltd"}}),
        ("supplier", {"supplier": {"id": 8, "name": "Zen Parts"}}),
    ],
)
@respx.mock
async def test_each_safe_field_finds_its_asset_and_a_person_only_row_stays_out(
    key: str, row_over: dict[str, Any]
) -> None:
    found_row = _assigned(1, **row_over)
    person_only = _assigned(2, PERSON)
    # A field outside the safe list holding the text must not find an asset either.
    outside = _assigned(3, notes="zen note", order_number="ZEN-1", _snipeit_zen_9="zen")
    fake = SearchingSnipe([found_row, person_only, outside])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    found = await plugin(show_person=False).search("zen", offset=0, limit=10)
    assert [h.id for h in found.hits] == ["AT-1"], key
    assert found.total == 1


@pytest.mark.parametrize(
    ("typed", "sent"),
    [
        ("!canary", "canary"),
        ("not:canary", "canary"),
        ("NOT:canary", "canary"),
        ("is:canary", "canary"),
        ("is_not:canary", "canary"),
        ("is:null", "null"),
        ("!!is:not:canary", "canary"),
        ("  ! canary", "canary"),
        ("ca!nary", "ca!nary"),
        ("canary is:x", "canary is:x"),
    ],
)
@respx.mock
async def test_typed_text_never_becomes_a_snipe_it_operator(typed: str, sent: str) -> None:
    fake = SearchingSnipe([_assigned(1, name="Canary rig")], [full_location(id=3, name="Canary")])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    await plugin(show_person=False).search(typed, offset=0, limit=10)
    (asset_read,) = fake.reads("hardware")
    assert set(json.loads(asset_read["filter"]).values()) == {sent}
    (location_read,) = fake.reads("locations")
    assert location_read["search"] == sent


@respx.mock
async def test_a_leading_bang_is_not_a_negation_and_is_found_literally() -> None:
    fake = SearchingSnipe(
        [
            _assigned(1, name="!urgent rig"),
            _assigned(2, name="calm rig"),
            _assigned(3, name="urgent rig"),
        ]
    )
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    found = await plugin(show_person=False).search("!urgent", offset=0, limit=10)
    # Upstream is asked for "urgent" (a superset); only the literal "!urgent" survives.
    assert [h.id for h in found.hits] == ["AT-1"]
    assert found.total == 1


@pytest.mark.parametrize("wild", ["%", "_", "ca_ary", "c%y", "%%"])
@respx.mock
async def test_wildcards_cannot_widen_the_result(wild: str) -> None:
    fake = SearchingSnipe(
        [
            _assigned(1, name="Canary rig"),
            _assigned(2, name="has_underscore 100% sure"),
            _assigned(3, name="a%b"),
        ]
    )
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    found = await p.search(wild, offset=0, limit=10)
    literal = [h.id for h in found.hits]
    expected = {
        "%": ["AT-2", "AT-3"],
        "_": ["AT-2"],
        "ca_ary": [],
        "c%y": [],
        "%%": [],
    }[wild]
    assert literal == expected
    assert found.total == len(expected)


@respx.mock
async def test_the_total_after_the_literal_filter_is_the_same_on_every_page() -> None:
    names = [f"rig_{i}" if i % 2 else f"rigX{i}" for i in range(1, 61)]
    fake = SearchingSnipe([_assigned(i + 1, name=n) for i, n in enumerate(names)])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    totals, seen = set(), []
    for offset in range(0, 40, 10):
        page = await p.search("rig_", offset=offset, limit=10)
        totals.add(page.total)
        seen += [h.id for h in page.hits]
    # Upstream matches all 60 (``_`` is a wildcard); the literal check keeps the 30 odd ones.
    assert totals == {30}
    assert len(seen) == len(set(seen)) == 30


@respx.mock
async def test_a_search_that_exceeds_the_read_bound_says_truncated() -> None:
    fake = SearchingSnipe([_assigned(i, name=f"Canary rig {i}") for i in range(1, 251)])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    first = await p.search("canary", offset=0, limit=10)
    last = await p.search("canary", offset=195, limit=10)
    assert first.truncated and last.truncated
    assert first.total == last.total == 200
    assert len(last.hits) == 5
    assert len(fake.reads("hardware")) == 2  # two pages of 100, the repeat page from the cache


@respx.mock
async def test_words_are_one_phrase_for_assets_and_for_locations() -> None:
    fake = SearchingSnipe(
        [
            _assigned(1, name="Laptop red"),
            _assigned(2, name="red Laptop"),
            _assigned(3, name="Laptop in red"),
        ],
        [
            full_location(id=1, name="Laptop room red"),
            full_location(id=2, name="Red laptop room"),
            full_location(id=3, name="Store", address="the red laptop corner"),
        ],
    )
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    found = await plugin(show_person=False).search("red laptop", offset=0, limit=10)
    # Phrase, in one field: "Laptop room red" and "Laptop red" are NOT hits for "red laptop".
    assert [h.id for h in found.hits] == ["loc:2", "loc:3", "AT-2"]
    assert found.total == 3


@respx.mock
async def test_one_search_reads_each_kind_once_and_its_pages_come_from_the_read() -> None:
    assets = [_assigned(i, name=f"Canary rig {i}") for i in range(1, 31)]
    locations = [full_location(id=i, name=f"Canary place {i}") for i in range(1, 6)]
    fake = SearchingSnipe(assets, locations)
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    for offset in (0, 10, 20, 30):
        await p.search("canary", offset=offset, limit=10)
    # Four pages of one search: one location page and one asset page, nothing more.
    assert len(fake.reads("locations")) == 1
    assert len(fake.reads("hardware")) == 1
    # Another text is another read.
    await p.search("rig", offset=0, limit=10)
    assert len(fake.reads("locations")) == 2
    assert len(fake.reads("hardware")) == 2


@respx.mock
async def test_the_read_is_not_kept_beyond_its_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr("app.integrations.snipeit.plugin.time.monotonic", lambda: clock[0])
    fake = SearchingSnipe([_assigned(1, name="Canary rig")])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    await p.search("canary", offset=0, limit=10)
    clock[0] += 29
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 1
    clock[0] += 2
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 2


@respx.mock
async def test_a_long_location_list_reads_a_second_page_only_when_the_first_was_full() -> None:
    fake = SearchingSnipe([], [full_location(id=i, name=f"Canary {i}") for i in range(1, 151)])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    found = await plugin(show_person=False).search("canary", offset=0, limit=10)
    assert found.total == 150
    assert len(fake.reads("locations")) == 2


@pytest.mark.parametrize("clamp", [50, 7, 1])
@respx.mock
async def test_an_upstream_page_limit_below_the_page_size_still_searches(clamp: int) -> None:
    fake = SearchingSnipe(
        [_assigned(i, name=f"Canary rig {i}") for i in range(1, 121)],
        [full_location(id=i, name=f"Canary place {i}") for i in range(1, 11)],
    )
    fake.clamp = clamp
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    found = await p.search("canary", offset=0, limit=200)
    reads = len(fake.reads("locations")) + len(fake.reads("hardware"))
    assert reads <= 16  # a read budget of 8 per kind
    if clamp == 50:
        assert found.total == 130 and not found.truncated
        assert len(found.hits) == 130
    else:
        # Too many small reads for the budget: a shorter list that says it is cut.
        assert found.truncated
        assert 0 < found.total <= 130
        assert len({h.id for h in found.hits}) == len(found.hits)


def _change_setting(
    monkeypatch: pytest.MonkeyPatch, p: SnipeITPlugin, suffix: str, value: str
) -> None:
    """Change a connection setting the way the store reports it: new value, then the event.

    The connection settings are locked by the environment in these tests, so the new value
    comes from the (patched) environment, exactly as a restart or a settings reload shows it.
    """
    monkeypatch.setenv(f"LABELYARD_SNIPEIT_{suffix.upper()}", value)
    get_settings.cache_clear()
    p._on_settings_changed({f"integrations.snipeit.{suffix}"})


@respx.mock
async def test_the_cache_is_dropped_when_the_api_key_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = SearchingSnipe([_assigned(1, name="Canary rig")])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 1
    _change_setting(monkeypatch, p, "api_key", "rotated-canary-key-0123456789")
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 2


@respx.mock
async def test_the_same_connection_is_served_from_the_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = SearchingSnipe([_assigned(1, name="Canary rig")])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    await p.search("canary", offset=0, limit=10)
    _change_setting(monkeypatch, p, "api_key", KEY)  # a settings event that changes nothing
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 1


async def _search_while_rotating(
    monkeypatch: pytest.MonkeyPatch, rotations: list[str]
) -> tuple[SearchingSnipe, SnipeITPlugin]:
    """Start a switch-off search, hold its first request, apply ``rotations``, then release it.

    Returns the fake and the plugin once the held search has finished. The first request is
    held on an event, so the settings change lands while the read is in flight.
    """
    fake = SearchingSnipe([_assigned(1, name="Canary rig")])
    entered, release = asyncio.Event(), asyncio.Event()
    held = False

    async def gated(request: httpx.Request) -> httpx.Response:
        nonlocal held
        if not held:
            held = True
            entered.set()
            await release.wait()
        return fake.handle(request)

    respx.route(host="snipe-it.example").mock(side_effect=gated)
    p = plugin(show_person=False)
    task = asyncio.create_task(p.search("canary", offset=0, limit=10))
    await entered.wait()
    for key in rotations:
        _change_setting(monkeypatch, p, "api_key", key)
    release.set()
    await task
    return fake, p


@respx.mock
async def test_a_read_in_flight_over_the_old_key_is_not_cached_for_the_new_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake, p = await _search_while_rotating(monkeypatch, ["rotated-canary-key-0123456789"])
    assert len(fake.reads("hardware")) == 1
    assert not p._private_cache
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 2


@respx.mock
async def test_a_read_in_flight_across_a_to_b_to_a_is_not_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake, p = await _search_while_rotating(monkeypatch, ["rotated-canary-key-0123456789", KEY])
    assert len(fake.reads("hardware")) == 1
    assert not p._private_cache
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 2


@respx.mock
async def test_the_cache_key_holds_no_part_of_the_api_key_nor_a_hash_of_it() -> None:
    fake = SearchingSnipe([_assigned(1, name="Canary rig")])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    await p.search("canary", offset=0, limit=10)
    digest = hashlib.sha256(KEY.encode()).hexdigest()
    assert p._private_cache
    for k in p._private_cache:
        assert KEY not in k
        assert KEY[:8] not in k
        assert digest[:16] not in k
        assert digest not in k


@respx.mock
async def test_the_cached_read_is_not_reused_after_the_connection_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = SearchingSnipe([_assigned(1, name="Canary rig")])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    respx.route(host="snipe-other.example").mock(side_effect=fake.handle)
    p = plugin(show_person=False)
    await p.search("canary", offset=0, limit=10)
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 1
    _change_setting(monkeypatch, p, "api_key", "another-canary-key-0123456789")
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 2
    _change_setting(monkeypatch, p, "url", "https://snipe-other.example")
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 3
    monkeypatch.setenv("LABELYARD_SNIPEIT_WEB_URL", "https://snipe.other-public.example")
    get_settings.cache_clear()
    await p.search("canary", offset=0, limit=10)
    assert len(fake.reads("hardware")) == 4
    # No cache key holds the credential itself.
    assert all(
        "canary-key" not in repr(k) and "another-canary" not in repr(k) for k in p._private_cache
    )


@respx.mock
async def test_blank_query_lists_as_before_with_switch_off() -> None:
    fake = SearchingSnipe([_assigned(1), _assigned(2)])
    respx.route(host="snipe-it.example").mock(side_effect=fake.handle)
    found = await plugin(show_person=False).search("", offset=0, limit=10)
    assert [h.id for h in found.hits] == ["AT-1", "AT-2"]
    assert found.total == 2
    assert all("filter" not in r and "search" not in r for r in fake.reads("hardware"))


# -- errors -----------------------------------------------------------------------------


@pytest.fixture
def registered() -> Iterator[SnipeITPlugin]:
    p = plugin()
    IntegrationRegistry.clear()
    IntegrationRegistry.register(p)
    yield p
    IntegrationRegistry.clear()


@respx.mock
async def test_details_unknown_asset_raises_not_found(registered: SnipeITPlugin) -> None:
    mount(FakeSnipe(None))
    with pytest.raises(AppLookupNotFoundError):
        await AppLookupService().details("snipeit", "AT-9999")


@pytest.mark.parametrize("status", [401, 403, 500])
@respx.mock
async def test_details_upstream_error_maps_to_lookup_failed(
    registered: SnipeITPlugin, status: int
) -> None:
    mount(FakeSnipe(full_asset(), status=status))
    with pytest.raises(LookupFailedError) as caught:
        await AppLookupService().details("snipeit", "AT-0042")
    for secret in (PERSON, BASE, KEY):
        assert secret not in str(caught.value)


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectError])
@respx.mock
async def test_details_network_error_maps_to_lookup_failed(
    registered: SnipeITPlugin, error: type[httpx.TransportError]
) -> None:
    respx.route(host="snipe-it.example").mock(side_effect=error(f"{BASE} {PERSON}"))
    with pytest.raises(LookupFailedError) as caught:
        await AppLookupService().details("snipeit", "AT-0042")
    assert PERSON not in str(caught.value) and BASE not in str(caught.value)


@respx.mock
async def test_details_issues_only_get_requests() -> None:
    fake = FakeSnipe(full_asset())
    mount(fake)
    await plugin().details("AT-0042")
    await plugin().details("loc:5")
    assert fake.calls and {c.method for c in fake.calls} == {"GET"}


class _Untouchable(dict[str, Any]):
    """An assignee whose name fields must not be read: reading one fails the test."""

    def get(self, key: str, default: Any = None) -> Any:
        if key in {"name", "first_name", "last_name", "username", "email"}:
            raise AssertionError(f"the person field {key!r} was read with the switch off")
        return super().get(key, default)

    def __getitem__(self, key: str) -> Any:
        return self.get(key)


async def test_person_value_never_read_with_switch_off() -> None:
    """The second layer (``build_fields`` masking) must not be the only one: the plugin itself
    does not read the name while the switch is off (spec 6.2, enforcement in the projection)."""
    row = full_asset(assigned_to=_Untouchable(id=9, name=PERSON))
    rows = SnipeITPlugin._asset_rows(row, show_person=False)
    assigned = next(r for r in rows if r.key == "assigned_to")
    assert assigned.person is True and assigned.value is not None and PERSON not in assigned.value
    with pytest.raises(AssertionError, match="was read"):
        SnipeITPlugin._asset_rows(row, show_person=True)
