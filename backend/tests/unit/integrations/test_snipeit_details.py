# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Snipe-IT item details and the person-names switch (1.9.0 P4 Task 8b, #244, ADR 0080).

All payloads are invented and shaped like Snipe-IT's ``/hardware`` and ``/locations`` answers;
the key, the addresses and the person are canaries. The fake upstream fails on anything but GET.
"""

from __future__ import annotations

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
    assert fields["purchase_cost"] == ("1234.50", "money", "EUR", False)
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
    for app in ("grocy", "spoolman", "kept", "paperless", "nope"):
        assert person_switch_key(app) is None


# -- searching by a person's name -------------------------------------------------------


@respx.mock
async def test_person_name_does_not_find_assets_with_switch_off() -> None:
    fake = FakeSnipe()
    # Snipe-IT matched both rows on the assignee only: the hub must not answer them.
    fake.assets = [full_asset(id=1, asset_tag="AT-1"), full_asset(id=2, asset_tag="AT-2")]
    mount(fake)
    found = await plugin(show_person=False).search("zed canary", offset=0, limit=10)
    assert found.hits == ()
    assert found.total == 0


@respx.mock
async def test_person_name_finds_assets_with_switch_on() -> None:
    fake = FakeSnipe()
    fake.assets = [full_asset(id=1, asset_tag="AT-1"), full_asset(id=2, asset_tag="AT-2")]
    mount(fake)
    found = await plugin(show_person=True).search("zed canary", offset=0, limit=10)
    assert [h.id for h in found.hits] == ["AT-1", "AT-2"]
    assert found.total == 2


@respx.mock
async def test_text_matching_another_field_still_found_with_switch_off() -> None:
    fake = FakeSnipe()
    fake.assets = [
        full_asset(id=1, asset_tag="AT-1", name="Canary test rig"),
        full_asset(id=2, asset_tag="AT-2"),
    ]
    mount(fake)
    found = await plugin(show_person=False).search("canary", offset=0, limit=10)
    assert [h.id for h in found.hits] == ["AT-1"]
    # A person-only row was dropped: the total cannot count beyond what is shown.
    assert found.total == 1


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
