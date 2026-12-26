# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Snipe-IT search, facts, image source and ``recognises`` (1.9.0 P4 Task 4, #242).

All payloads are invented; the keys and addresses are canaries. The fake upstream answers like
Snipe-IT's list routes (``total`` and a slice of ``rows``) and fails on anything but a GET.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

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
from app.integrations.registry import IntegrationRegistry
from app.integrations.snipeit.plugin import TEXT_MAX, SnipeITPlugin
from app.services.errors import LookupFailedError
from app.services.lookup_service import AppLookupService

from tests.unit.integrations._bound import bound

BASE = "https://snipe-it.example"
WEB = "https://snipe.public.example"
KEY = "canary-snipe-key-0123456789"
QUERY_CANARY = "query-canary-7f3a"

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


def asset(i: int, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": i,
        "name": f"Laptop {i}",
        "asset_tag": f"AT-{i:04d}",
        "serial": f"SN{i}",
        "model": {"id": 1, "name": "ThinkPad X1"},
        "status_label": {"id": 2, "name": "Ready to deploy", "status_meta": "deployable"},
        "location": {"id": 5, "name": "SH-A"},
        "image": "",
    }
    row.update(over)
    return row


def place(i: int, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": i,
        "name": f"SH-{i} - Shelf {i}",
        "parent": {"id": 1, "name": "Cellar"},
        "assigned_assets_count": 4,
        "assets_count": 4,
        "image": "",
    }
    row.update(over)
    return row


class FakeSnipe:
    """Snipe-IT's two list routes plus the single-item routes, GET only."""

    def __init__(
        self,
        locations: list[Any] | None = None,
        assets: list[Any] | None = None,
        *,
        assets_total: int | None = None,
    ) -> None:
        self.locations = locations or []
        self.assets = assets or []
        self.assets_total = assets_total
        self.calls: list[httpx.Request] = []

    def _list(self, request: httpx.Request, rows: list[Any], total: int | None) -> httpx.Response:
        params = request.url.params
        limit, offset = int(params.get("limit", "50")), int(params.get("offset", "0"))
        return httpx.Response(
            200,
            json={
                "total": len(rows) if total is None else total,
                "rows": rows[offset : offset + limit],
            },
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        assert request.method == "GET", f"{request.method} {request.url.path}"
        if request.url.path.endswith("/locations"):
            return self._list(request, self.locations, None)
        return self._list(request, self.assets, self.assets_total)

    def reads(self, kind: str) -> list[httpx.QueryParams]:
        return [c.url.params for c in self.calls if c.url.path.endswith(f"/{kind}")]


def mount(fake: FakeSnipe) -> None:
    respx.get(f"{BASE}/api/v1/locations").mock(side_effect=fake.handle)
    respx.get(f"{BASE}/api/v1/hardware").mock(side_effect=fake.handle)


def _with_names() -> SnipeITPlugin:
    """The plugin with the person switch on: Snipe-IT's own search, as these tests describe.

    With the switch off (the default) a search asks other routes; that path is tested in
    ``test_snipeit_details.py`` (ADR 0080).
    """
    plugin = bound(SnipeITPlugin)
    assert plugin._store is not None
    plugin._store._values["integrations.snipeit.show_person_names"] = True
    return plugin


async def search(
    query: str = "", *, offset: int = 0, limit: int = 50, plugin: SnipeITPlugin | None = None
):
    return await (plugin or _with_names()).search(query, offset=offset, limit=limit)


# -- contract ---------------------------------------------------------------------------


async def test_plugin_has_the_search_image_and_recognise_parts() -> None:
    plugin = bound(SnipeITPlugin)
    assert isinstance(plugin, SearchablePlugin)
    assert isinstance(plugin, ImagePlugin)
    assert isinstance(plugin, ImageTargetPlugin)
    assert isinstance(plugin, RecognisingPlugin)


# -- search -----------------------------------------------------------------------------


@respx.mock
async def test_search_passes_query_limit_offset() -> None:
    fake = FakeSnipe([place(1), place(2)], [asset(i) for i in range(1, 4)])
    mount(fake)
    found = await search("lap", offset=0, limit=10)
    assert [h.kind for h in found.hits] == ["location", "location", "asset", "asset", "asset"]
    locations, hardware = fake.reads("locations"), fake.reads("hardware")
    assert [(p["search"], p["limit"], p.get("offset")) for p in locations] == [
        ("lap", "1", None),
        ("lap", "2", "0"),
    ]
    assert [(p["search"], p["limit"], p["offset"], p["sort"], p["order"]) for p in hardware] == [
        ("lap", "8", "0", "updated_at", "desc")
    ]


@respx.mock
async def test_hits_carry_kind_and_decision_facts() -> None:
    fake = FakeSnipe([place(5)], [asset(7)])
    mount(fake)
    found = await search()
    loc, ast = found.hits
    assert (loc.kind, loc.id, loc.url) == ("location", "loc:5", f"{BASE}/locations/5")
    assert {f.key: (f.value, f.kind) for f in loc.facts} == {
        "code": ("SH-5", "text"),
        "parent": ("Cellar", "text"),
        "asset_count": ("4", "quantity"),
    }
    assert (ast.kind, ast.id, ast.name, ast.url) == (
        "asset",
        "AT-0007",
        "Laptop 7",
        f"{BASE}/hardware/7",
    )
    assert ast.location == "SH-A"
    assert {f.key: (f.value, f.kind) for f in ast.facts} == {
        "tag": ("AT-0007", "text"),
        "model": ("ThinkPad X1", "text"),
        "serial": ("SN7", "text"),
        "status": ("Ready to deploy", "badge"),
        "location": ("SH-A", "text"),
    }


@respx.mock
async def test_asset_without_image_has_image_false() -> None:
    fake = FakeSnipe(
        [],
        [
            asset(1, image=""),
            asset(2, image=None),
            asset(3, image=f"{WEB}/uploads/assets/a.png"),
            asset(4, image="https://elsewhere.example/a.png"),
        ],
    )
    mount(fake)
    found = await search()
    assert [h.image for h in found.hits] == [False, False, True, False]


@respx.mock
async def test_paging_across_the_location_asset_boundary() -> None:
    fake = FakeSnipe([place(i) for i in (1, 2, 3)], [asset(i) for i in range(1, 8)])
    mount(fake)
    plugin = _with_names()
    first = await search(offset=0, limit=5, plugin=plugin)
    assert [h.id for h in first.hits] == ["loc:1", "loc:2", "loc:3", "AT-0001", "AT-0002"]
    fake.calls.clear()
    second = await search(offset=5, limit=5, plugin=plugin)
    assert [h.id for h in second.hits] == [f"AT-000{i}" for i in range(3, 8)]
    # A page that starts inside the assets reads no location rows, only the location total.
    assert [p["limit"] for p in fake.reads("locations")] == ["1"]
    assert [p["offset"] for p in fake.reads("hardware")] == ["2"]
    # A page that starts inside the locations takes the rest of them, then the first assets.
    middle = await search(offset=2, limit=5, plugin=plugin)
    assert [h.id for h in middle.hits] == ["loc:3", "AT-0001", "AT-0002", "AT-0003", "AT-0004"]
    seen = [h.id for h in first.hits] + [h.id for h in second.hits]
    assert len(seen) == len(set(seen)) == 10


@respx.mock
async def test_total_is_the_same_on_every_page() -> None:
    fake = FakeSnipe([place(i) for i in (1, 2, 3)], [asset(i) for i in range(1, 8)])
    mount(fake)
    plugin = bound(SnipeITPlugin)
    totals = [(await search(offset=o, limit=2, plugin=plugin)).total for o in (0, 2, 4, 6, 40)]
    assert totals == [10] * 5


@respx.mock
async def test_query_with_ampersand_equals_hash_is_quoted() -> None:
    fake = FakeSnipe([place(1)], [asset(1)])
    mount(fake)
    await search("a&b=c#d")
    assert len(fake.calls) == 3
    for call in fake.calls:
        assert b"search=a%26b%3Dc%23d" in call.url.query
        assert call.url.params["search"] == "a&b=c#d"
        assert call.url.fragment == ""


@respx.mock
async def test_total_counts_upstream_not_slice() -> None:
    fake = FakeSnipe([place(1)], [asset(i) for i in range(1, 4)], assets_total=500)
    mount(fake)
    found = await search(offset=0, limit=2)
    assert len(found.hits) == 2
    assert found.total == 501


@respx.mock
async def test_text_bounded_like_label_text() -> None:
    long = "x" * 10_000
    fake = FakeSnipe(
        [place(1, name="A‮B​C" + long, parent={"name": long})],
        [
            asset(
                1,
                name=long,
                serial=long,
                model={"name": long},
                status_label={"name": long},
                location={"name": long},
            )
        ],
    )
    mount(fake)
    found = await search()
    loc, ast = found.hits
    assert "‮" not in loc.name and "​" not in loc.name
    texts = [loc.name, ast.name, ast.location, *(f.value for h in found.hits for f in h.facts)]
    assert texts and all(t is not None and len(t) <= TEXT_MAX for t in texts)


@respx.mock
async def test_malformed_rows_are_skipped_not_crash() -> None:
    fake = FakeSnipe(
        [None, "x", {"name": "no id"}, {"id": True, "name": "bool"}, place(2)],
        [7, {"id": "12"}, {"id": 3.5}, asset(4), {"id": 5, "name": None, "asset_tag": None}],
    )
    mount(fake)
    found = await search()
    assert [h.id for h in found.hits] == ["loc:2", "AT-0004", "id:5"]
    assert found.hits[2].name == "Asset 5"


@respx.mock
async def test_search_hit_has_no_person_fact() -> None:
    person = "Erika Beispielfrau"
    fake = FakeSnipe(
        [place(1, assigned_to={"name": person})],
        [asset(1, assigned_to={"id": 9, "name": person, "type": "user"}, assigned_user=person)],
    )
    mount(fake)
    found = await search()
    assert not any(f.person for h in found.hits for f in h.facts)
    assert person not in found.hits[0].model_dump_json() + found.hits[1].model_dump_json()
    assert "assigned_to" not in {f.key for h in found.hits for f in h.facts}


@respx.mock
async def test_search_issues_only_get_requests() -> None:
    fake = FakeSnipe([place(1)], [asset(1)])
    mount(fake)
    await search("x")
    await search("", offset=1, limit=1)
    assert fake.calls and {c.method for c in fake.calls} == {"GET"}


# -- errors -----------------------------------------------------------------------------


@pytest.fixture
def registered() -> Iterator[SnipeITPlugin]:
    plugin = bound(SnipeITPlugin)
    IntegrationRegistry.clear()
    IntegrationRegistry.register(plugin)
    yield plugin
    IntegrationRegistry.clear()


@pytest.mark.parametrize("status", [401, 403, 429, 500])
@respx.mock
async def test_search_upstream_401_403_429_500_map_to_lookup_failed(
    registered: SnipeITPlugin, status: int
) -> None:
    respx.get(f"{BASE}/api/v1/locations").mock(return_value=httpx.Response(status))
    respx.get(f"{BASE}/api/v1/hardware").mock(return_value=httpx.Response(status))
    with pytest.raises(LookupFailedError) as caught:
        await AppLookupService().search("snipeit", QUERY_CANARY, offset=0, limit=10)
    for secret in (KEY, BASE, QUERY_CANARY):
        assert secret not in str(caught.value)


@pytest.mark.parametrize(
    "failure",
    [httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow"), httpx.ConnectError("refused")],
)
@respx.mock
async def test_search_timeout_and_connect_error_map_to_lookup_failed(
    registered: SnipeITPlugin, failure: Exception
) -> None:
    respx.get(f"{BASE}/api/v1/locations").mock(side_effect=failure)
    respx.get(f"{BASE}/api/v1/hardware").mock(side_effect=failure)
    with pytest.raises(LookupFailedError) as caught:
        await AppLookupService().search("snipeit", "x", offset=0, limit=10)
    assert KEY not in str(caught.value) and BASE not in str(caught.value)


@respx.mock
async def test_query_not_echoed_in_error(registered: SnipeITPlugin) -> None:
    payloads: list[Any] = [{"total": 1, "rows": "nope"}, {"rows": []}, ["x"]]
    for payload in payloads:
        respx.get(f"{BASE}/api/v1/locations").mock(return_value=httpx.Response(200, json=payload))
        respx.get(f"{BASE}/api/v1/hardware").mock(return_value=httpx.Response(200, json=payload))
        with pytest.raises(LookupFailedError) as caught:
            await AppLookupService().search("snipeit", QUERY_CANARY, offset=0, limit=10)
        assert QUERY_CANARY not in str(caught.value) and QUERY_CANARY not in repr(caught.value)


# -- recognises -------------------------------------------------------------------------


@respx.mock(assert_all_called=False)
async def test_recognises_tag_id_and_loc_prefix_without_network() -> None:
    plugin = bound(SnipeITPlugin)  # no route is mounted: any request would raise
    for text, canonical in {
        "12": "12",
        "AT-0042": "AT-0042",
        " AT-0042 ": "AT-0042",
        "loc:12": "loc:12",
        "loc:SH-A01-D03": "loc:SH-A01-D03",
    }.items():
        assert plugin.canonical_id(text) == canonical
        assert plugin.recognises(text) is True
    for text in ("", "   ", "..", "a b", "a/b", "loc:", "loc:a/b", "loc:..", "x" * 65, "12\n13"):
        assert plugin.canonical_id(text) is None
        assert plugin.recognises(text) is False
    assert respx.calls.call_count == 0


async def test_location_canonical_id_keeps_loc_prefix() -> None:
    plugin = bound(SnipeITPlugin)
    assert plugin.canonical_id("loc:12") == "loc:12"
    assert plugin.canonical_id("12") == "12"
    assert plugin.canonical_id("loc:12") != plugin.canonical_id("12")


async def test_label_links_under_web_url_are_recognised() -> None:
    plugin = bound(SnipeITPlugin)
    assert plugin.canonical_id(f"{WEB}/hardware/12") == "id:12"
    assert plugin.canonical_id(f"{WEB}/hardware/12/") == "id:12"
    assert plugin.canonical_id(f"{WEB}/locations/17") == "loc:17"
    for other in (
        f"{WEB}/hardware/12/audit",
        f"{WEB}/hardware/abc",
        f"{WEB}/users/12",
        "https://evil.example/hardware/12",
        "http://snipe.public.example/hardware/12",
        "https://snipe.public.example:8443/hardware/12",
        f"{WEB}.evil.example/hardware/12",
        f"{WEB}/hardware/12?x=1",
    ):
        assert plugin.canonical_id(other) is None, other


async def test_an_asset_id_form_is_never_a_tag_or_a_word() -> None:
    plugin = bound(SnipeITPlugin)
    assert plugin.canonical_id(" id:12 ") == "id:12"
    assert plugin.could_be_a_word("id:12") is False
    for other in ("id:", "id:AT-1", "id:1/2", "id:..", "id:" + "1" * 21):
        assert plugin.canonical_id(other) is None, other


@respx.mock
async def test_a_link_names_the_asset_id_even_when_another_asset_has_that_tag() -> None:
    """``/hardware/1001`` is asset 1001, not the asset whose tag happens to be 1001."""
    by_tag = respx.get(f"{BASE}/api/v1/hardware/bytag/1001").mock(
        return_value=httpx.Response(200, json=asset(7, asset_tag="1001", name="Other"))
    )
    respx.get(f"{BASE}/api/v1/hardware/1001").mock(
        return_value=httpx.Response(200, json=asset(1001, asset_tag="AT-9", name="Linked"))
    )
    plugin = bound(SnipeITPlugin)
    canonical = plugin.canonical_id(f"{WEB}/hardware/1001")
    assert canonical is not None
    label = await plugin.lookup(canonical)
    assert (label.title, label.primary_id) == ("Linked", "AT-9")
    assert (await plugin.details(canonical)).title == "Linked"
    await plugin.image(canonical)
    assert not by_tag.called


@respx.mock
async def test_an_asset_id_form_prints_the_plain_number_without_a_tag() -> None:
    respx.get(f"{BASE}/api/v1/hardware/12").mock(
        return_value=httpx.Response(200, json=asset(12, asset_tag="", name=""))
    )
    label = await bound(SnipeITPlugin).lookup("id:12")
    assert (label.title, label.primary_id) == ("12", "12")
    assert (await bound(SnipeITPlugin).details("id:12")).title == "12"


async def test_label_links_need_a_web_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_SNIPEIT_WEB_URL", "")
    get_settings.cache_clear()
    assert bound(SnipeITPlugin).canonical_id(f"{WEB}/hardware/12") is None


# -- image target -----------------------------------------------------------------------


@respx.mock
async def test_image_target_carries_the_bearer_header() -> None:
    fake = FakeSnipe([], [asset(1)])
    mount(fake)
    plugin = bound(SnipeITPlugin)
    target = plugin.image_target()
    assert isinstance(target, ImageTarget)
    assert target.base_url == BASE
    await search(plugin=plugin)
    sent = fake.calls[-1].headers["authorization"]
    assert dict(target.auth_headers())["Authorization"] == sent == f"Bearer {KEY}"


async def test_image_target_repr_never_contains_the_key() -> None:
    target = bound(SnipeITPlugin).image_target()
    assert target is not None
    for shown in (repr(target), str(target), f"{target}", target.base_key):
        assert KEY not in shown
    assert len(target.base_key) == 64


async def test_image_target_follows_the_credential_not_its_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = bound(SnipeITPlugin).image_target()
    monkeypatch.setenv("LABELYARD_SNIPEIT_URL", "https://other.example")
    get_settings.cache_clear()
    second = bound(SnipeITPlugin).image_target()
    assert first is not None and second is not None and first.base_key != second.base_key


async def test_image_target_none_when_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_SNIPEIT_URL", "")
    get_settings.cache_clear()
    assert bound(SnipeITPlugin).image_target() is None


# -- image ------------------------------------------------------------------------------


def mount_asset(image: object, tag: str = "AT-1") -> respx.Route:
    return respx.get(f"{BASE}/api/v1/hardware/bytag/{tag}").mock(
        return_value=httpx.Response(200, json=asset(1, asset_tag=tag, image=image))
    )


@respx.mock
async def test_image_under_web_url_is_rejoined_to_the_internal_base() -> None:
    mount_asset(f"{WEB}/uploads/assets/a.png")
    assert await bound(SnipeITPlugin).image("AT-1") == UpstreamImage("/uploads/assets/a.png")


@respx.mock
async def test_image_under_base_url_accepted() -> None:
    mount_asset(f"{BASE}/uploads/assets/a.png")
    assert await bound(SnipeITPlugin).image("AT-1") == UpstreamImage("/uploads/assets/a.png")


@respx.mock
async def test_image_on_another_host_is_none_and_never_fetched() -> None:
    route = mount_asset("")
    plugin = bound(SnipeITPlugin)
    for url in (
        "https://evil.example/uploads/a.png",
        "http://snipe.public.example/uploads/a.png",
        "https://snipe.public.example:8443/uploads/a.png",
        "https://snipe.public.example.evil.example/uploads/a.png",
        "//evil.example/uploads/a.png",
        "https://user@snipe.public.example/uploads/a.png",
    ):
        route.mock(return_value=httpx.Response(200, json=asset(1, asset_tag="AT-1", image=url)))
        assert await plugin.image("AT-1") is None, url
    assert {c.request.url.host for c in respx.calls} == {"snipe-it.example"}


@respx.mock
async def test_image_relative_path_with_dotdot_is_none() -> None:
    route = mount_asset("")
    plugin = bound(SnipeITPlugin)
    for url in (
        "/uploads/../../api/v1/users",
        "/uploads/%2e%2e/api/v1/users",
        f"{WEB}/uploads/../api/v1/users",
        "/uploads\\..\\x",
        "uploads/a.png",
        "/uploads/a.png",
    ):
        route.mock(return_value=httpx.Response(200, json=asset(1, asset_tag="AT-1", image=url)))
        assert await plugin.image("AT-1") is None, url
    route.mock(
        return_value=httpx.Response(
            200, json=asset(1, asset_tag="AT-1", image=f"{WEB}/uploads/a.png")
        )
    )
    assert await plugin.image("AT-1") == UpstreamImage("/uploads/a.png")


@respx.mock
async def test_image_empty_value_is_none() -> None:
    for value in ("", None, 5, "  "):
        respx.clear()
        mount_asset(value)
        assert await bound(SnipeITPlugin).image("AT-1") is None


@respx.mock
async def test_image_of_a_location_and_of_a_numeric_asset() -> None:
    respx.get(f"{BASE}/api/v1/locations/5").mock(
        return_value=httpx.Response(200, json=place(5, image=f"{WEB}/uploads/locations/l.png"))
    )
    respx.get(f"{BASE}/api/v1/hardware/bytag/12").mock(return_value=httpx.Response(404))
    respx.get(f"{BASE}/api/v1/hardware/12").mock(
        return_value=httpx.Response(200, json=asset(12, image=f"{WEB}/uploads/assets/b.png"))
    )
    plugin = bound(SnipeITPlugin)
    assert await plugin.image("loc:5") == UpstreamImage("/uploads/locations/l.png")
    assert await plugin.image("12") == UpstreamImage("/uploads/assets/b.png")


@respx.mock
async def test_image_of_an_unknown_item_raises_not_found() -> None:
    from app.integrations.snipeit.plugin import SnipeITNotFoundError

    respx.get(f"{BASE}/api/v1/hardware/bytag/NOPE").mock(return_value=httpx.Response(404))
    with pytest.raises(SnipeITNotFoundError):
        await bound(SnipeITPlugin).image("NOPE")


# -- review round 1 ---------------------------------------------------------------------


class ClampedSnipe(FakeSnipe):
    """Snipe-IT with a lower ``MAX_RESULTS``: it answers at most ``cap`` rows per page."""

    cap = 2

    def _list(self, request: httpx.Request, rows: list[Any], total: int | None) -> httpx.Response:
        params = request.url.params
        limit, offset = (
            min(int(params.get("limit", "50")), self.cap),
            int(params.get("offset", "0")),
        )
        return httpx.Response(
            200,
            json={
                "total": len(rows) if total is None else total,
                "rows": rows[offset : offset + limit],
            },
        )


@respx.mock
async def test_location_page_cut_short_is_a_failure(registered: SnipeITPlugin) -> None:
    mount(ClampedSnipe([place(i) for i in range(1, 6)], [asset(1), asset(2), asset(3)]))
    with pytest.raises(LookupFailedError):
        await AppLookupService().search("snipeit", "", offset=0, limit=5)


@respx.mock
async def test_location_page_within_the_clamp_is_served() -> None:
    mount(ClampedSnipe([place(i) for i in range(1, 6)], [asset(1)]))
    found = await search(offset=0, limit=2)
    assert [h.id for h in found.hits] == ["loc:1", "loc:2"]


@respx.mock
async def test_image_path_the_proxy_would_refuse_is_none() -> None:
    route = mount_asset("")
    plugin = bound(SnipeITPlugin)
    for url in (f"{WEB}/uploads/a b.png", f"{WEB}/uploads/a\x7fb.png"):
        route.mock(return_value=httpx.Response(200, json=asset(1, asset_tag="AT-1", image=url)))
        assert await plugin.image("AT-1") is None, url


@respx.mock
async def test_asset_hit_with_a_refused_picture_path_says_no_image() -> None:
    mount(FakeSnipe([], [asset(1, image=f"{WEB}/uploads/a b.png")]))
    found = await search()
    assert [h.image for h in found.hits] == [False]


@respx.mock
async def test_image_of_a_relative_path_is_none() -> None:
    mount_asset("/uploads/a.png")
    assert await bound(SnipeITPlugin).image("AT-1") is None


@respx.mock
async def test_image_of_an_ambiguous_location_code_is_none() -> None:
    respx.get(f"{BASE}/api/v1/locations").mock(
        side_effect=FakeSnipe([place(1, name="SH-1"), place(2, name="SH-1 \u2013 Again")]).handle
    )
    assert await bound(SnipeITPlugin).image("loc:SH-1") is None
