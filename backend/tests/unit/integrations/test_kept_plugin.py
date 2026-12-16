# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept plugin: lookup by code, link and id, search, details, image (1.9.0 P4, #173).

Kept is read-only for the hub (ADR 0081): the fake refuses any request that is not a GET. All
hosts, names, ids and tokens are invented; ``OWNER`` stands for a person's name that must never
reach a label, a fact or a snapshot.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

import httpx
import pytest
import respx
from app.config import get_settings
from app.images.source import UpstreamImage
from app.inbox.lookup import lookup_snapshot
from app.inbox.snapshot import to_snapshot
from app.integrations.base import (
    DetailsPlugin,
    ImagePlugin,
    ImageTargetPlugin,
    RecognisingPlugin,
    SearchablePlugin,
)
from app.integrations.kept.plugin import KeptNotFoundError, KeptPlugin
from app.integrations.registry import IntegrationRegistry
from app.services.errors import AppLookupNotFoundError, IntegrationNotConfiguredError
from app.services.lookup_gate import BatchDeadline
from app.services.lookup_service import LOOKUP_DEADLINE_S, AppLookupService

from tests.helpers.fake_kept import (
    BASE,
    BOX,
    BOX_CODE,
    DRILL,
    DRILL_CODE,
    GARAGE_CODE,
    OWNER,
    PENDING,
    PLACE_GARAGE,
    PLACE_SHELF,
    SHELF_CODE,
    TOKEN,
    FakeKept,
)
from tests.unit.integrations._bound import bound

WEB = "https://kept.example.invalid"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LABELYARD_KEPT_URL", BASE)
    monkeypatch.setenv("LABELYARD_KEPT_TOKEN", TOKEN)
    monkeypatch.setenv("LABELYARD_KEPT_TIMEOUT", "5.0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def kept() -> Iterator[FakeKept]:
    with respx.mock(assert_all_called=False) as router:
        yield FakeKept(router)


def plugin() -> KeptPlugin:
    return bound(KeptPlugin)


def test_the_plugin_has_the_optional_parts() -> None:
    p = plugin()
    for protocol in (
        SearchablePlugin,
        DetailsPlugin,
        ImagePlugin,
        ImageTargetPlugin,
        RecognisingPlugin,
    ):
        assert isinstance(p, protocol)
    assert p.person_fact_keys == frozenset()  # Kept exposes no person (no switch)
    assert p.name == "kept"


# -- kinds --------------------------------------------------------------------------------


async def test_classifies_container_place_thing(kept: FakeKept) -> None:
    p = plugin()
    box = await p.details(BOX_CODE)
    shelf = await p.details(SHELF_CODE)
    drill = await p.details(DRILL_CODE)
    assert (box.kind, shelf.kind, drill.kind) == ("container", "place", "thing")
    assert box.title == "Box Cables (14 \u00d7 18 \u00d7 10 cm)"
    assert shelf.title == "Shelf 2"


# -- lookup -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "identifier",
    [
        BOX_CODE,
        "7kq-4mz",
        "7KQ\u20114MZ",
        f"{WEB}/l/7KQ-4MZ",
        f"https://elsewhere.example.invalid/prefix/l/{BOX_CODE}/",
        f"/t/{BOX}",
        f"{WEB}/t/{BOX.upper()}",
        BOX,
    ],
)
async def test_lookup_by_short_code_link_and_thing_id(kept: FakeKept, identifier: str) -> None:
    label = await plugin().lookup(identifier)
    assert label.source_app == "kept"
    # Line 1 of the label is the name, line 3 the code (the line rules: test_kept_lines.py).
    assert label.primary_id == "Box Cables (14 \u00d7 18 \u00d7 10 cm)"
    assert label.item_name == label.primary_id
    assert label.secondary == ("Kept 7KQ-4MZ",)
    # The QR address is the item's /l/ address under the configured address (the route rebases
    # it onto the web address, ADR 0033).
    assert label.qr_payload == f"{BASE}/l/{BOX_CODE}"


async def test_lookup_of_a_place_by_code_and_by_id(kept: FakeKept) -> None:
    by_code = await plugin().lookup(SHELF_CODE)
    by_id = await plugin().lookup(f"place:{PLACE_SHELF}")
    assert by_code == by_id
    assert by_code.primary_id == "Shelf 2"
    assert by_code.qr_payload == f"{BASE}/l/{SHELF_CODE}"
    # A top-level place has no path line: the code moves up into line 2 ("fewer lines").
    garage = await plugin().lookup(f"/p/{PLACE_GARAGE}")
    assert garage.title == "Kept 5NP-Q2R"
    assert garage.secondary == ()


async def test_lookup_of_a_thing_without_code_links_by_id(kept: FakeKept) -> None:
    label = await plugin().lookup(PENDING)
    assert label.primary_id == "Fresh Thing"
    assert not any(line.startswith("Kept ") for line in label.secondary)
    assert label.qr_payload == f"{BASE}/t/{PENDING}"


@pytest.mark.parametrize("identifier", ["", "zzz zzz", "ZZZZZZ", "loc:12", "7KQ4M"])
async def test_unknown_identifier_is_not_found(kept: FakeKept, identifier: str) -> None:
    with pytest.raises(AppLookupNotFoundError):
        await plugin().lookup(identifier)


async def test_a_code_no_item_has_is_not_found(kept: FakeKept) -> None:
    with pytest.raises(KeptNotFoundError):
        await plugin().lookup("ZZZZZ2")
    # An item found by name or a legacy code is not the item with this short code.
    kept.things[BOX]["name"] = "ZZZZZ2"
    with pytest.raises(KeptNotFoundError):
        await plugin().lookup("ZZZZZ2")


async def test_not_configured_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LABELYARD_KEPT_TOKEN")
    get_settings.cache_clear()
    p = plugin()
    assert p.is_configured() is False
    with pytest.raises(IntegrationNotConfiguredError):
        await p.lookup(BOX_CODE)
    assert p.image_target() is None


# -- canonical id -------------------------------------------------------------------------


def test_canonical_id_for_short_code_links_and_thing_id() -> None:
    p = plugin()
    assert p.canonical_id("7kq-4mz") == BOX_CODE
    assert p.canonical_id(f"{WEB}/l/7KQ-4MZ") == BOX_CODE
    assert p.canonical_id(f"{WEB}/t/{BOX.upper()}") == BOX
    assert p.canonical_id(BOX) == BOX
    # A place keeps its kind: a place id and a thing id are both UUIDs.
    assert p.canonical_id(f"{WEB}/p/{PLACE_SHELF}") == f"place:{PLACE_SHELF}"
    assert p.canonical_id(f"place:{PLACE_SHELF}") == f"place:{PLACE_SHELF}"
    assert p.canonical_id("loc:12") is None
    assert p.canonical_id("hello world") is None
    assert p.canonical_id("007123") == "007123"  # a code keeps its leading zeros
    assert p.recognises("7kq-4mz") is True
    assert p.recognises("hello world") is False
    # Known property 1: any six characters of the code alphabet are recognised, a word included
    # (as Kept's own scanner does); only a lookup says whether an item has the code.
    assert p.recognises("garage") is True
    assert p.canonical_id("garage") == "GARAGE"


async def test_a_thing_link_and_its_search_hit_name_the_item_differently(kept: FakeKept) -> None:
    """Known property 2: ``/t/<uuid>`` canonicalises to the uuid, the hit carries the short code."""
    p = plugin()
    hit = (await p.search("box", offset=0, limit=5)).hits[0]
    assert p.canonical_id(f"{WEB}/t/{BOX}") == BOX
    assert hit.id == BOX_CODE != BOX
    assert (await p.lookup(hit.id)) == (await p.lookup(f"{WEB}/t/{BOX}"))


# -- search -------------------------------------------------------------------------------


async def test_search_facts_kind_name_place_path_tags_lifecycle(kept: FakeKept) -> None:
    found = await plugin().search("box", offset=0, limit=10)
    assert [h.id for h in found.hits] == [BOX_CODE]
    hit = found.hits[0]
    assert (hit.kind, hit.name) == ("container", "Box Cables (14 \u00d7 18 \u00d7 10 cm)")
    assert hit.url == f"{BASE}/l/{BOX_CODE}"
    assert hit.location == "Garage \u203a Shelf 2"
    assert hit.image is True
    facts = {f.key: f for f in hit.facts}
    assert facts["place_path"].value == "Garage \u203a Shelf 2"
    assert facts["tags"].value == "cables, spare"
    assert facts["lifecycle"].kind == "badge"
    assert all(f.person is False for f in hit.facts)
    assert found.total == 1 and found.truncated is False


async def test_search_lists_places_before_things_with_a_kind_qualified_id(kept: FakeKept) -> None:
    found = await plugin().search("shelf", offset=0, limit=10)
    assert [(h.kind, h.id) for h in found.hits] == [("place", f"place:{PLACE_SHELF}")]
    assert found.hits[0].url == f"{BASE}/p/{PLACE_SHELF}"
    assert found.hits[0].image is True  # the cover photo's thumbnail is in the row


async def test_search_by_code_finds_the_item_first(kept: FakeKept) -> None:
    found = await plugin().search(DRILL_CODE, offset=0, limit=10)
    assert found.hits[0].id == DRILL_CODE


async def test_blank_search_lists_things_newest_first_and_pages(kept: FakeKept) -> None:
    kept.add_things(30)
    p = plugin()
    first = await p.search("", offset=0, limit=10)
    second = await p.search("", offset=10, limit=10)
    assert len(first.hits) == len(second.hits) == 10
    assert {h.id for h in first.hits}.isdisjoint(h.id for h in second.hits)
    assert first.total > 10  # "show more" is offered
    # Only GET /things was asked for (a blank text lists, it does not search).
    assert all(
        path.startswith("/api/v1/things") for path in (q.split("?")[0] for q in kept.paths())
    )


async def test_search_pages_over_kept_cursors_and_reports_the_end(kept: FakeKept) -> None:
    kept.add_things(450)  # more than one Kept page (200)
    found = await plugin().search("Bulk", offset=300, limit=100)
    assert len(found.hits) == 100
    last = await plugin().search("Bulk", offset=400, limit=100)
    assert len(last.hits) == 50 and last.total == 450


async def test_search_stops_at_the_cap_and_says_so(kept: FakeKept) -> None:
    kept.add_things(1300)
    found = await plugin().search("Bulk", offset=950, limit=50)
    assert found.truncated is True


async def test_search_texts_are_cut(kept: FakeKept) -> None:
    kept.things[DRILL]["name"] = "N" * 5000
    kept.things[DRILL]["tags"] = [{"id": "t", "name": "T" * 5000, "colour": None}]
    found = await plugin().search(DRILL_CODE, offset=0, limit=5)
    assert len(found.hits[0].name) <= 200
    assert all(len(f.value or "") <= 200 for f in found.hits[0].facts)


# -- details ------------------------------------------------------------------------------


async def test_details_have_no_person_fields(kept: FakeKept) -> None:
    p = plugin()
    everything = []
    for identifier in (BOX_CODE, DRILL_CODE, SHELF_CODE):
        details = await p.details(identifier)
        assert details.restricted == []
        assert all(f.person is False for f in details.fields)
        everything.append(details.model_dump_json())
    everything.append((await p.lookup(DRILL_CODE)).model_dump_json())
    everything.append((await p.search("", offset=0, limit=50)).hits.__repr__())
    # Kept's search without a kind also answers ``people`` (display names): never read.
    assert (await p._read(f"/api/v1/search?q={BOX_CODE}"))[0]["people"][0]["displayName"] == OWNER
    assert OWNER not in " ".join(everything)
    assert "Canary" not in " ".join(everything)


async def test_thing_details_facts(kept: FakeKept) -> None:
    details = await plugin().details(DRILL_CODE)
    facts = {f.key: f.value for f in details.fields}
    assert facts["brand"] == "Acme"
    assert facts["model"] == "DR-18"
    assert facts["place_path"] == "Garage \u203a Shelf 2"
    assert facts["lifecycle"] == "in_use"
    assert "contents_count" not in facts  # only a container has contents
    assert details.image is False  # the drill has no picture


async def test_container_details_include_contents_count(kept: FakeKept) -> None:
    details = await plugin().details(BOX_CODE)
    facts = {f.key: (f.value, f.kind) for f in details.fields}
    assert facts["contents_count"] == ("7", "quantity")
    assert facts["brand"] == ("Acme", "text")
    assert facts["tags"] == ("cables, spare", "text")
    assert details.image is True


async def test_place_details_facts(kept: FakeKept) -> None:
    details = await plugin().details(SHELF_CODE)
    facts = {f.key: f.value for f in details.fields}
    assert facts["place_path"] == "Garage"  # the place's own step is the title, not the path
    assert facts["things_count"] == "5"
    assert facts["places_count"] == "0"
    assert details.image is True


# -- image --------------------------------------------------------------------------------


async def test_image_path_under_base(kept: FakeKept) -> None:
    p = plugin()
    assert await p.image(BOX_CODE) == UpstreamImage("/f/signed-box-thumb")
    assert await p.image(SHELF_CODE) == UpstreamImage("/f/signed-shelf-thumb")  # the cover
    assert await p.image(DRILL_CODE) is None  # no picture
    # An absolute address is taken only when it lies under the configured address ...
    kept.things[DRILL]["thumbUrl"] = f"{BASE}/f/abs-thumb?x=1"
    assert await p.image(DRILL_CODE) == UpstreamImage("/f/abs-thumb?x=1")
    # ... and a signed address on another host (an object store) gives no picture.
    kept.things[DRILL]["thumbUrl"] = "https://objects.example.invalid/bucket/thumb.jpg?sig=1"
    assert await p.image(DRILL_CODE) is None
    kept.things[DRILL]["thumbUrl"] = f"{BASE}.evil.example.invalid/f/x"
    assert await p.image(DRILL_CODE) is None
    kept.things[DRILL]["thumbUrl"] = "//other.example.invalid/f/x"
    assert await p.image(DRILL_CODE) is None


@pytest.mark.parametrize("hostile", [7, {"id": "x"}, "photo", True])
async def test_a_hostile_attachments_value_gives_no_picture_not_a_crash(
    kept: FakeKept, hostile: object
) -> None:
    kept.places[PLACE_SHELF]["attachments"] = hostile
    assert await plugin().image(SHELF_CODE) is None


async def test_image_target_carries_the_token_header_and_its_repr_hides_it(
    kept: FakeKept,
) -> None:
    p = plugin()
    target = p.image_target()
    assert target is not None
    assert target.base_url == BASE
    assert target.auth_headers() == {"Authorization": f"Bearer {TOKEN}"}
    for text in (repr(target), str(target), f"{target!r}"):
        assert TOKEN not in text
        assert target.base_key not in text
        assert "Authorization" not in text


async def test_image_target_key_follows_address_and_token(monkeypatch: pytest.MonkeyPatch) -> None:
    first = plugin().image_target()
    monkeypatch.setenv("LABELYARD_KEPT_TOKEN", "kpt_another-token-0123456789")
    get_settings.cache_clear()
    other_token = plugin().image_target()
    monkeypatch.setenv("LABELYARD_KEPT_URL", "https://kept2.example.invalid")
    get_settings.cache_clear()
    other_url = plugin().image_target()
    assert first and other_token and other_url
    assert len({first.base_key, other_token.base_key, other_url.base_key}) == 3
    assert TOKEN not in first.base_key and "kpt_" not in first.base_key


async def test_image_target_without_a_store_is_none_not_an_assertion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guard is a return, so ``python -O`` cannot turn it into an AttributeError."""
    p = KeptPlugin()  # never bound: no store to read a credential id from
    monkeypatch.setattr(p, "is_configured", lambda: True)
    assert p.image_target() is None


async def test_image_target_key_follows_a_saved_token_and_is_not_derived_from_it(
    async_session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cache scope is the credential id the store keeps with the sealed token: a new token
    gives a new scope on the same plugin, and the scope is not a function of the token."""
    from app.security.secret_box import SecretBox
    from app.settings_store import SettingsStore

    monkeypatch.delenv("LABELYARD_KEPT_URL")  # saved in the store, not set by the environment
    monkeypatch.delenv("LABELYARD_KEPT_TOKEN")
    get_settings.cache_clear()
    store = SettingsStore(SecretBox(b"test-secret-key-0123456789abcdef"))
    p = KeptPlugin()
    p.bind(store)
    async with async_session_factory() as s:
        await store.set_many(s, {"integrations.kept.url": BASE, "integrations.kept.token": TOKEN})
    first = p.image_target()
    async with async_session_factory() as s:
        await store.set_many(s, {"integrations.kept.token": TOKEN})  # even the same value
    second = p.image_target()
    assert first and second
    assert first.base_key != second.base_key
    # Another store (another hub) with the same token has another scope: nothing is derived from it.
    other = SettingsStore(SecretBox(b"test-secret-key-0123456789abcdef"))
    q = KeptPlugin()
    q.bind(other)
    async with async_session_factory() as s:
        await other.set_many(s, {"integrations.kept.url": BASE, "integrations.kept.token": TOKEN})
    third = q.image_target()
    assert third and third.base_key not in {first.base_key, second.base_key}


# -- errors -------------------------------------------------------------------------------

#: Every outbound call the plugin makes, by the operation that makes it.
_OPERATIONS = {
    "lookup-by-code": lambda p: p.lookup(BOX_CODE),  # search, then the thing page
    "lookup-by-id": lambda p: p.lookup(BOX),  # the thing page
    "lookup-place": lambda p: p.lookup(f"place:{PLACE_SHELF}"),  # the place page
    "search-text": lambda p: p.search("box", offset=0, limit=5),  # places and things
    "search-blank": lambda p: p.search("", offset=0, limit=5),  # the things list
    "details": lambda p: p.details(DRILL_CODE),
    "image": lambda p: p.image(BOX_CODE),
}
_PATHS = {
    "lookup-by-code": ["/api/v1/search", "/api/v1/things/"],
    "lookup-by-id": ["/api/v1/things/"],
    "lookup-place": ["/api/v1/places/"],
    "search-text": ["/api/v1/search"],
    "search-blank": ["/api/v1/things"],
    "details": ["/api/v1/search", "/api/v1/things/"],
    "image": ["/api/v1/search", "/api/v1/things/"],
}


@pytest.mark.parametrize("operation", list(_OPERATIONS))
@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
async def test_error_paths_401_404_429_500_timeout(
    kept: FakeKept, operation: str, status: int
) -> None:
    for prefix in _PATHS[operation]:  # fail each call of the operation in turn
        kept.fail = {prefix: status}
        with pytest.raises(httpx.HTTPStatusError) as raised:
            await _OPERATIONS[operation](plugin())
        assert raised.value.response.status_code == status
        assert TOKEN not in str(raised.value) and TOKEN not in repr(raised.value)


@pytest.mark.parametrize("operation", ["lookup-by-id", "lookup-place", "details"])
async def test_a_missing_page_is_not_found(kept: FakeKept, operation: str) -> None:
    kept.things.clear()
    kept.places.clear()
    with pytest.raises(AppLookupNotFoundError):
        await _OPERATIONS[operation](plugin())


@pytest.mark.parametrize("operation", list(_OPERATIONS))
@pytest.mark.parametrize(
    "failure",
    [httpx.ConnectTimeout("slow"), httpx.ReadTimeout("slow"), httpx.ConnectError("boom")],
)
async def test_network_failures_surface(kept: FakeKept, operation: str, failure: Exception) -> None:
    kept.raise_on = {"/api/v1/": failure}
    with pytest.raises(httpx.HTTPError):
        await _OPERATIONS[operation](plugin())


@pytest.mark.parametrize("body", [[], "text", 7, None])
async def test_a_page_that_is_not_an_object_is_a_clean_error(body: object) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route(host="kept.example.invalid").respond(200, json=body)
        with pytest.raises(ValueError):  # the lookup service maps it to a 502
            await plugin().lookup(BOX)


async def test_the_service_maps_failures_to_fixed_errors(kept: FakeKept) -> None:
    """Through the lookup service: 5xx and a stalled Kept are lookup failures, not leaks."""
    from app.services.errors import LookupFailedError

    IntegrationRegistry.clear()
    IntegrationRegistry.register(plugin())
    try:
        kept.fail = {"/api/v1/": 500}
        with pytest.raises(LookupFailedError) as failed:
            await AppLookupService().lookup("kept", BOX_CODE)
        assert TOKEN not in str(failed.value) and BASE not in str(failed.value)
    finally:
        IntegrationRegistry.clear()
    assert LOOKUP_DEADLINE_S > 0


# -- read-only and secrecy ----------------------------------------------------------------


async def test_kept_receives_only_get_requests(kept: FakeKept) -> None:
    p = plugin()
    await p.lookup(BOX_CODE)
    await p.lookup(f"place:{PLACE_SHELF}")
    await p.details(DRILL_CODE)
    await p.search("box", offset=0, limit=5)
    await p.search("", offset=0, limit=5)
    await p.image(BOX_CODE)
    assert kept.requests, "the plugin made no request"
    assert kept.methods == {"GET"}  # a non-GET request makes the fake raise


async def test_every_request_carries_the_token(kept: FakeKept) -> None:
    await plugin().lookup(BOX_CODE)
    assert kept.requests  # the fake answers 401 to a request without the bearer token


async def test_the_wrong_token_is_refused_by_kept(kept: FakeKept) -> None:
    kept.token = "kpt_not-the-token"
    with pytest.raises(httpx.HTTPStatusError) as raised:
        await plugin().lookup(BOX_CODE)
    assert raised.value.response.status_code == 401


async def test_token_never_in_errors_logs_or_responses(
    kept: FakeKept, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    p = plugin()
    texts: list[str] = [repr(p), str(p)]
    for call in (
        p.lookup(BOX_CODE),
        p.details(BOX_CODE),
        p.search("box", offset=0, limit=5),
        p.image(BOX_CODE),
    ):
        out = await call
        texts.append(repr(out))
    kept.fail = {"/api/v1/": 500}
    with pytest.raises(httpx.HTTPStatusError) as raised:
        await p.lookup(BOX_CODE)
    texts += [str(raised.value), repr(raised.value)]
    texts.append(caplog.text)
    assert all(TOKEN not in t for t in texts)
    assert all("kpt_" not in t for t in texts)


# -- the inbox ----------------------------------------------------------------------------


async def test_inbox_refresh_uses_the_kept_lookup_and_snapshot_has_no_owner_names(
    kept: FakeKept,
) -> None:
    IntegrationRegistry.clear()
    IntegrationRegistry.register(plugin())
    try:
        label = await lookup_snapshot(AppLookupService(), "kept", BOX_CODE, BatchDeadline(10.0))
    finally:
        IntegrationRegistry.clear()
    assert label.source_app == "kept"
    assert label.primary_id == "Box Cables (14 \u00d7 18 \u00d7 10 cm)"
    snapshot = to_snapshot(label.model_dump(mode="json"))
    dumped = snapshot.model_dump_json()
    assert OWNER not in dumped and "Canary" not in dumped
    assert kept.methods == {"GET"}
    # The garage code only appears in the search ranking, not in the snapshot.
    assert GARAGE_CODE not in dumped


# -- reads per item (the token allows 120 reads a minute) -------------------------------------


def _gets(kept: FakeKept, prefix: str) -> int:
    return sum(1 for path in kept.paths() if path.startswith(prefix))


async def test_code_lookup_reads_at_most_one_place_page(kept: FakeKept) -> None:
    kept.add_places_named(SHELF_CODE, 4)  # five place rows match the text; the exact code is first
    await plugin().lookup(SHELF_CODE)
    assert _gets(kept, "/api/v1/places/") == 1
    kept.requests.clear()
    with pytest.raises(KeptNotFoundError):
        await plugin().lookup("ZZZZZ2")  # no item has this code, but places are named like it
    assert _gets(kept, "/api/v1/places/") <= 1


async def test_a_code_that_only_names_places_is_not_found_with_one_page_read(
    kept: FakeKept,
) -> None:
    kept.add_places_named("ZZZZZ2", 4)
    with pytest.raises(KeptNotFoundError):
        await plugin().lookup("ZZZZZ2")
    assert _gets(kept, "/api/v1/places/") == 1


async def test_image_of_a_listed_hit_reads_one_kept_page(kept: FakeKept) -> None:
    p = plugin()
    hit = (await p.search("box", offset=0, limit=5)).hits[0]
    kept.requests.clear()
    assert await p.image(hit.id) == UpstreamImage("/f/signed-box-thumb")
    assert len(kept.requests) == 1
    assert kept.requests[0][1].startswith(f"/api/v1/things/{BOX}")


async def test_a_code_is_resolved_once_and_remembered(kept: FakeKept) -> None:
    p = plugin()
    await p.lookup(SHELF_CODE)
    kept.requests.clear()
    await p.details(SHELF_CODE)
    assert [path.split("?")[0] for path in kept.paths()] == [f"/api/v1/places/{PLACE_SHELF}"]


async def test_the_memo_is_bounded() -> None:
    p = plugin()
    for i in range(2000):
        p._remember(f"{i:06d}", "thing", f"id-{i}", p._memo_scope)
    assert len(p._codes) <= 1024


async def test_a_remembered_item_that_is_gone_falls_back_to_the_search(kept: FakeKept) -> None:
    p = plugin()
    await p.lookup(DRILL_CODE)
    # The thing moved to a new id (a copy): the remembered page is gone, the search finds the item.
    moved = kept.things.pop(DRILL)
    new_id = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a99"
    kept.things[new_id] = {**moved, "id": new_id}
    assert (await p.lookup(DRILL_CODE)).primary_id == "Cordless Drill"


async def test_memo_cleared_when_address_changes(
    kept: FakeKept, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = plugin()
    await p.lookup(BOX_CODE)
    assert p._codes
    monkeypatch.setenv("LABELYARD_KEPT_URL", "https://kept2.example.invalid")
    get_settings.cache_clear()
    await p.reconfigure()
    assert not p._codes
    monkeypatch.setenv("LABELYARD_KEPT_URL", BASE)
    get_settings.cache_clear()
    await p.reconfigure()
    await p.lookup(BOX_CODE)
    assert p._codes
    monkeypatch.setenv("LABELYARD_KEPT_TOKEN", "kpt_another-token-0123456789")
    get_settings.cache_clear()
    await p.reconfigure()
    assert not p._codes  # another token may see other items


async def test_a_request_that_spans_a_token_change_leaves_no_entry(
    kept: FakeKept, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = plugin()

    def change_token(path: str) -> None:
        if path == "/api/v1/search":
            monkeypatch.setenv("LABELYARD_KEPT_TOKEN", "kpt_another-token-0123456789")
            get_settings.cache_clear()
            p._refresh()
            kept.token = "kpt_another-token-0123456789"
            kept.on_request = None

    kept.on_request = change_token
    await p.lookup(BOX_CODE)
    assert (
        not p._codes
    )  # the answer belongs to the old scope: nothing is remembered for the new one


async def test_a_listing_that_spans_an_address_change_leaves_no_entry(
    kept: FakeKept, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = plugin()

    def change_url(path: str) -> None:
        # The same fake answers under the new address (another scheme, same host).
        monkeypatch.setenv("LABELYARD_KEPT_URL", BASE.replace("https:", "http:"))
        get_settings.cache_clear()
        p._refresh()
        kept.on_request = None

    kept.on_request = change_url
    await p.search("box", offset=0, limit=5)
    assert not p._codes


async def test_a_remembered_code_that_now_names_another_item_is_searched_again(
    kept: FakeKept,
) -> None:
    p = plugin()
    await p.lookup(DRILL_CODE)
    # The code moved with a merge: the old page stays readable but carries another code.
    kept.things[DRILL]["shortCode"] = "ZZZZZ2"
    other = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a77"
    kept.things[other] = {
        **kept.things[DRILL],
        "id": other,
        "shortCode": DRILL_CODE,
        "name": "Merged",
    }
    assert (await p.lookup(DRILL_CODE)).primary_id == "Merged"


async def test_the_memo_evicts_the_least_recently_used_code(kept: FakeKept) -> None:
    p = plugin()
    scope = p._memo_scope
    p._remember(BOX_CODE, "thing", BOX, scope)  # the oldest entry ...
    for i in range(1023):
        p._remember(f"{i:06d}", "thing", f"id-{i}", scope)
    await p.lookup(BOX_CODE)  # ... is used, so it is the newest now
    p._remember("AAAAAA", "thing", "id-new", scope)
    assert BOX_CODE in p._codes
    assert "000000" not in p._codes  # the least recently used one went
