# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The fakes of the e2e app answer like the real plugins do (1.9.0 P4 Task 11b).

The e2e hub registers invented stand-ins for Snipe-IT, Grocy and Spoolman (and the real Kept
plugin against its fake). They must offer the same optional parts as the real plugins, or the
browser tests would drive a hub that cannot search, show details or serve pictures.
"""

from __future__ import annotations

import inspect
import io
import socket
import threading
from collections.abc import Generator, Iterator
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from app.integrations import base as plugin_protocols
from app.integrations.registry import IntegrationRegistry
from app.integrations.snipeit.plugin import SnipeITNotFoundError
from app.services.errors import (
    AmbiguousLookupError,
    LookupFailedError,
    LookupRefusedError,
    LookupTooBroadError,
)
from PIL import Image

from tests import e2e_app
from tests.helpers.fake_image_server import FakeImageServer, start_fake_image_server


def _e2e_registry() -> Generator[None]:
    """The e2e registry, built the way ``build_e2e_app`` builds it, and put back afterwards."""
    saved = IntegrationRegistry.all()
    IntegrationRegistry.clear()
    e2e_app.register_e2e_integrations("http://127.0.0.1:9")
    try:
        yield
    finally:
        e2e_app.reset_e2e_state()
        IntegrationRegistry.clear()
        for plugin in saved.values():
            IntegrationRegistry.register(plugin)


@pytest.fixture
def registry() -> Iterator[None]:
    yield from _e2e_registry()


def test_the_registry_fixture_leaves_no_state_behind() -> None:
    """A test that fails half way (state set, no reset) must not leak into the next one."""
    before = IntegrationRegistry.all()
    fixture = _e2e_registry()
    next(fixture)
    e2e_app._set_location_state(e2e_app._LocationState(state="down", truncated=True))
    fixture.close()  # what pytest does at teardown, also after a failed test
    assert (e2e_app._LOCATION_STATE, e2e_app._LOCATION_TRUNCATED) == ("ok", False)
    assert e2e_app._IMAGE_BASE is None
    assert IntegrationRegistry.all() == before


class _Store:
    """Just enough of the settings store for a fake: a ``get``."""

    def __init__(self, **values: bool) -> None:
        self.values = {f"integrations.{k}.show_person_names": v for k, v in values.items()}

    def get(self, key: str) -> Any:
        return self.values.get(key)

    def credential_id(self, key: str) -> str:
        return "cred"


def _protocols() -> list[type]:
    """Every optional contract of the plugin base: derived, so a new one is covered at once."""
    found = [
        obj
        for _, obj in inspect.getmembers(plugin_protocols, inspect.isclass)
        if getattr(obj, "_is_protocol", False) and obj.__module__ == plugin_protocols.__name__
    ]
    assert len(found) >= 10, "the protocol list must not be empty by accident"
    return found


def _real_plugins() -> dict[str, type]:
    from app.integrations.grocy.plugin import GrocyPlugin
    from app.integrations.kept.plugin import KeptPlugin
    from app.integrations.snipeit.plugin import SnipeITPlugin
    from app.integrations.spoolman.plugin import SpoolmanPlugin

    return {
        "snipeit": SnipeITPlugin,
        "grocy": GrocyPlugin,
        "spoolman": SpoolmanPlugin,
        "kept": KeptPlugin,
    }


def _members(protocol: type) -> frozenset[str]:
    return frozenset(protocol.__protocol_attrs__)  # type: ignore[attr-defined]


def _offers(plugin: Any, protocol: type) -> bool:
    return all(hasattr(plugin, member) for member in _members(protocol))


def test_e2e_fakes_satisfy_the_plugin_protocols(registry: None) -> None:
    plugins = IntegrationRegistry.all()
    assert set(plugins) == {"snipeit", "grocy", "spoolman", "kept"}  # Kept is the real plugin
    for name, real in _real_plugins().items():
        for protocol in _protocols():
            if _offers(real, protocol):
                assert _offers(plugins[name], protocol), f"{name} lacks {protocol.__name__}"
                if getattr(protocol, "_is_runtime_protocol", False):
                    assert isinstance(plugins[name], protocol), (name, protocol.__name__)


def test_fake_signatures_match_the_real_plugins(registry: None) -> None:
    """Same parameter names and kinds, so a keyword call cannot work on the fake only."""
    for name, real in _real_plugins().items():
        fake = IntegrationRegistry.get(name)
        for protocol in _protocols():
            if not _offers(real, protocol):
                continue
            for member in _members(protocol):
                real_member = getattr(real, member)
                if not callable(real_member) or isinstance(real_member, property):
                    continue
                want = list(inspect.signature(real_member).parameters.values())[1:]
                have = list(inspect.signature(getattr(fake, member)).parameters.values())
                assert [(p.name, p.kind) for p in have] == [(p.name, p.kind) for p in want], (
                    name,
                    member,
                )
                assert inspect.iscoroutinefunction(real_member) == inspect.iscoroutinefunction(
                    getattr(fake, member)
                ), (name, member)


async def test_fake_search_returns_invented_hits_only(registry: None) -> None:
    snipe = IntegrationRegistry.get("snipeit")
    hits = (await snipe.search("", offset=0, limit=50)).hits  # type: ignore[attr-defined]
    assert {h.kind for h in hits} == {"asset", "location"}
    assert any("Dell" in h.name for h in hits)
    spools = (await IntegrationRegistry.get("spoolman").search("", offset=0, limit=50)).hits  # type: ignore[attr-defined]
    assert spools, "a spool"
    products = (await IntegrationRegistry.get("grocy").search("", offset=0, limit=50)).hits  # type: ignore[attr-defined]
    assert products, "a product"
    for hit in (*hits, *spools, *products):
        assert hit.url is None or "example.invalid" in hit.url
    narrowed = await snipe.search("dell", offset=0, limit=50)  # type: ignore[attr-defined]
    assert 0 < narrowed.total < len(hits)


async def test_fake_snipeit_asset_hits_carry_the_facts_of_the_real_plugin(registry: None) -> None:
    """The browser tests read the decision line and the badge from the facts."""
    from app.integrations.snipeit.plugin import _asset_hit

    snipe = IntegrationRegistry.get("snipeit")
    hits = (await snipe.search("dell", offset=0, limit=50)).hits  # type: ignore[attr-defined]
    real = _asset_hit(
        {
            "id": 1,
            "asset_tag": "AT-0001",
            "name": "x",
            "serial": "S",
            "model": {"name": "m"},
            "status_label": {"name": "Deployed"},
            "location": {"name": "l"},
        },
        "https://snipeit.example.invalid",
        (),
    )
    assert real is not None
    assets = [h for h in hits if h.kind == "asset"]
    assert assets
    for hit in assets:
        assert [f.key for f in hit.facts] == [f.key for f in real.facts]
        by_key = {f.key: f for f in hit.facts}
        assert by_key["tag"].value == hit.id
        assert by_key["status"].kind == "badge"
        assert all(f.value for f in hit.facts)
        assert not any(f.person for f in hit.facts)


@pytest.fixture
def image_server() -> Iterator[FakeImageServer]:
    with start_fake_image_server() as server:
        yield server


def test_fake_image_server_serves_a_valid_jpeg_and_a_304(image_server: FakeImageServer) -> None:
    base = image_server.base_url
    first = httpx.get(f"{base}/img/AT-0001.jpg")
    assert first.status_code == 200
    assert first.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(first.content)).format == "JPEG"
    etag = first.headers["etag"]
    again = httpx.get(f"{base}/img/AT-0001.jpg", headers={"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b""
    other = httpx.get(f"{base}/img/AT-0001.jpg", headers={"If-None-Match": '"nope"'})
    assert other.status_code == 200
    kinds = {
        "png": ("image/png", "PNG"),
        "webp": ("image/webp", "WEBP"),
    }
    for ext, (content_type, fmt) in kinds.items():
        got = httpx.get(f"{base}/img/x.{ext}")
        assert got.headers["content-type"] == content_type
        assert Image.open(io.BytesIO(got.content)).format == fmt
    svg = httpx.get(f"{base}/img/x.svg")
    assert svg.headers["content-type"] == "image/svg+xml" and b"<svg" in svg.content
    assert httpx.get(f"{base}/img/missing.gif").status_code == 404


def test_fake_image_server_answers_head_like_get_and_asks_for_revalidation(
    image_server: FakeImageServer,
) -> None:
    base = image_server.base_url
    got = httpx.get(f"{base}/img/AT-0001.jpg")
    head = httpx.head(f"{base}/img/AT-0001.jpg")
    assert head.status_code == 200 and head.content == b""
    assert head.headers["content-type"] == got.headers["content-type"]
    assert head.headers["etag"] == got.headers["etag"]
    assert int(head.headers["content-length"]) == len(got.content)
    assert got.headers["cache-control"] == "private, max-age=0, must-revalidate"
    assert httpx.head(f"{base}/img/missing.gif").status_code == 404


@pytest.fixture
def control(monkeypatch: pytest.MonkeyPatch, registry: None, async_session_factory: Any) -> Any:
    """The e2e wrapper over a stub hub whose settings store is a real ``SettingsStore``."""
    import app.db.engine as engine
    from app.settings_store import SettingsStore

    store = SettingsStore()
    monkeypatch.setattr(engine, "async_session", async_session_factory)
    inner = SimpleNamespace(state=SimpleNamespace(settings_store=store))
    inner._app = inner
    app = e2e_app.E2EApp(inner)
    for name in ("snipeit", "grocy"):
        IntegrationRegistry.get(name).bind(store)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://e2e")
    return SimpleNamespace(client=client, store=store)


async def test_person_names_control_route_switches_the_setting(control: Any) -> None:
    store, client = control.store, control.client
    for name in ("snipeit", "grocy"):
        key = f"integrations.{name}.show_person_names"
        assert store.get(key) is False
        on = await client.post("/__e2e/person-names", json={"app": name, "show": True})
        assert on.status_code == 200 and on.json() == {"app": name, "show": True}
        assert store.get(key) is True
        await client.post("/__e2e/person-names", json={"app": name, "show": False})
        assert store.get(key) is False
    assert store.get("integrations.snipeit.show_person_names") is False  # each app on its own
    await client.post("/__e2e/person-names", json={"app": "grocy", "show": True})
    assert store.get("integrations.snipeit.show_person_names") is False
    for body in ({"app": "kept", "show": True}, {"app": "snipeit"}, {"show": True}):
        assert (await client.post("/__e2e/person-names", json=body)).status_code == 422


async def test_the_switch_decides_whether_the_fake_names_the_person(control: Any) -> None:
    snipe, grocy = IntegrationRegistry.get("snipeit"), IntegrationRegistry.get("grocy")
    off = await snipe.details("AT-0001")  # type: ignore[attr-defined]
    (fact,) = [f for f in off.fields if f.key == "assigned_to"]
    assert fact.person is True and fact.value is None and off.restricted == ["assigned_to"]
    assert "Alex Example" not in off.model_dump_json()
    assert "checked_out" not in {f.key for f in off.fields}  # the day follows the person
    assert "2026-11-03" not in off.model_dump_json()
    chore = await grocy.chore("3")  # type: ignore[attr-defined]
    assert chore.assigned_to is None and chore.restricted == ["assigned_to"]
    await control.client.post("/__e2e/person-names", json={"app": "snipeit", "show": True})
    await control.client.post("/__e2e/person-names", json={"app": "grocy", "show": True})
    on = await snipe.details("AT-0001")  # type: ignore[attr-defined]
    assert [f.value for f in on.fields if f.key == "assigned_to"] == ["Alex Example"]
    assert on.restricted == []
    assert [(f.value, f.kind) for f in on.fields if f.key == "checked_out"] == [
        ("2026-11-03", "date")
    ]
    assert (await grocy.chore("3")).assigned_to == "Alex Example"  # type: ignore[attr-defined]


async def test_the_fake_asset_carries_the_facts_the_item_page_shows(control: Any) -> None:
    """Serial, typed dates and a cost with a currency: the item page formats them from these."""
    snipe = IntegrationRegistry.get("snipeit")
    details = await snipe.details("AT-0001")  # type: ignore[attr-defined]
    by_key = {f.key: f for f in details.fields}
    assert by_key["serial"].value == "SN00001"
    assert (by_key["purchase_date"].kind, by_key["purchase_date"].value) == ("date", "2025-03-14")
    assert (by_key["purchase_cost"].currency, by_key["purchase_cost"].value) == ("EUR", "1249.00")
    unknown = await snipe.details("AT-9999")  # type: ignore[attr-defined]
    assert not {"serial", "purchase_date", "purchase_cost"} & {f.key for f in unknown.fields}


async def test_the_switch_off_branch_never_reads_the_person(
    registry: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Untouchable:
        def __bool__(self) -> bool:
            return True

        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"the person was read ({name})")

    snipe = IntegrationRegistry.get("snipeit")
    snipe.bind(_Store(snipeit=False))  # type: ignore[arg-type]
    monkeypatch.setattr(e2e_app, "_ASSIGNEES", {"AT-0001": Untouchable()})
    off = await snipe.details("AT-0001")  # type: ignore[attr-defined]
    assert off.restricted == ["assigned_to"]


async def test_location_state_control_route_switches_the_answer(control: Any) -> None:
    snipe, client = IntegrationRegistry.get("snipeit"), control.client

    async def ask(code: str = "DE-HAM-01") -> Any:
        return await snipe.location_assets(  # type: ignore[attr-defined]
            code, offset=0, limit=50, include_sublocations=True
        )

    ok = await ask()
    assert ok.location.id == "loc:1" and ok.hits and ok.sublocations and ok.truncated is False
    assert all("example.invalid" in (h.url or "example.invalid") for h in ok.hits)
    expected: dict[str, type[Exception]] = {
        "several": AmbiguousLookupError,
        "notfound": SnipeITNotFoundError,
        "down": LookupFailedError,
        "too-broad": LookupTooBroadError,
    }
    for state, error in expected.items():
        answer = await client.post("/__e2e/location-state", json={"state": state})
        assert answer.json() == {"state": state, "truncated": False, "extra_assets": 0}
        with pytest.raises(error) as raised:
            await ask()
        if state == "down":
            assert not isinstance(raised.value, LookupRefusedError)  # an outage, not a refusal
        if state == "several":
            assert raised.value.total == 2 and len(raised.value.candidates) == 2  # type: ignore[attr-defined]
    await client.post("/__e2e/location-state", json={"state": "ok", "truncated": True})
    assert (await ask()).truncated is True
    await client.post("/__e2e/location-state", json={"state": "ok"})
    assert (await ask()).truncated is False
    with pytest.raises(LookupRefusedError) as invalid:  # not a code: nothing was asked
        await ask("a b/../c")
    assert invalid.value.code == "location_code_invalid"
    assert (await client.post("/__e2e/location-state", json={"state": "x"})).status_code == 422

    # A long list for the browser tests: extra assets at the first place, so it pages.
    long = await client.post("/__e2e/location-state", json={"state": "ok", "extra_assets": 97})
    assert long.json()["extra_assets"] == 97
    full = await snipe.location_assets(  # type: ignore[attr-defined]
        "DE-HAM-01", offset=0, limit=100, include_sublocations=False
    )
    assert full.total == 100 and len(full.hits) == 100
    assert len({h.id for h in full.hits}) == 100
    page_two = await snipe.location_assets(  # type: ignore[attr-defined]
        "DE-HAM-01", offset=50, limit=50, include_sublocations=False
    )
    assert len(page_two.hits) == 50 and page_two.location.facts[2].value == "100"
    await client.post("/__e2e/location-state", json={"state": "ok"})
    assert (await ask()).total == 4
    too_many = await client.post(
        "/__e2e/location-state", json={"state": "ok", "extra_assets": 1001}
    )
    assert too_many.status_code == 422


async def test_the_location_fake_carries_the_facts_the_page_reads(registry: None) -> None:
    """A location hit has a code, a parent and an asset count, like the real plugin's."""
    snipe = IntegrationRegistry.get("snipeit")
    answer = await snipe.location_assets(  # type: ignore[attr-defined]
        "DE-HAM-01", offset=0, limit=50, include_sublocations=False
    )

    def facts(hit: Any) -> dict[str, str | None]:
        return {f.key: f.value for f in hit.facts}

    assert facts(answer.location) == {
        "code": "DE-HAM-01",
        "parent": "Hamburg site",
        "asset_count": "3",
    }
    (child,) = answer.sublocations
    assert facts(child) == {
        "code": "DE-HAM-01-A",
        "parent": "DE-HAM-01 Server room",
        "asset_count": "1",
    }
    assert all(f.person is False for h in (answer.location, child) for f in h.facts)

    # The child is a page of its own, by id (the link on the parent's page) or by code.
    for value in ("2", "loc:2", "de-ham-01-a"):
        own = await snipe.location_assets(  # type: ignore[attr-defined]
            value, offset=0, limit=50, include_sublocations=True
        )
        assert own.location.id == "loc:2", value
        assert own.sublocations == [] and [h.id for h in own.hits] == ["AT-0004"], value


def test_fakes_declare_person_fact_keys_and_image_targets(registry: None) -> None:
    snipe, grocy, spool = (IntegrationRegistry.get(n) for n in ("snipeit", "grocy", "spoolman"))
    assert snipe.person_fact_keys == {"assigned_to"}  # type: ignore[attr-defined]
    assert grocy.person_fact_keys == {"assigned_to"}  # type: ignore[attr-defined]
    assert spool.person_fact_keys == frozenset()  # type: ignore[attr-defined]
    snipe.bind(_Store())  # type: ignore[arg-type]
    for plugin in (snipe, grocy):
        target = plugin.image_target()  # type: ignore[attr-defined]
        assert target is not None and target.base_url == "http://127.0.0.1:9"
        assert dict(target.auth_headers()) == {}
    assert not hasattr(spool, "image_target")  # a swatch is drawn, nothing is fetched


async def test_the_pictures_come_from_the_image_server_or_are_drawn(registry: None) -> None:
    from app.images.source import Generated, UpstreamImage

    snipe, spool = IntegrationRegistry.get("snipeit"), IntegrationRegistry.get("spoolman")
    first = await snipe.image("AT-0001")  # type: ignore[attr-defined]
    assert isinstance(first, UpstreamImage) and first.path.startswith("/img/")
    assert await snipe.image("AT-0004") is None  # an asset without a picture  # type: ignore[attr-defined]
    drawn = await spool.image("37")  # type: ignore[attr-defined]
    assert isinstance(drawn, Generated) and Image.open(io.BytesIO(drawn.png)).format == "PNG"


def test_the_fakes_recognise_their_own_identifiers(registry: None) -> None:
    snipe = IntegrationRegistry.get("snipeit")
    assert snipe.canonical_id("AT-0001") == "AT-0001"  # type: ignore[attr-defined]
    assert snipe.canonical_id("loc:1") == "loc:1"  # type: ignore[attr-defined]
    assert snipe.canonical_id("two words") is None  # type: ignore[attr-defined]
    assert IntegrationRegistry.get("spoolman").canonical_id("#37") == "37"  # type: ignore[attr-defined]
    assert IntegrationRegistry.get("grocy").recognises("12")  # type: ignore[attr-defined]


def test_the_image_server_stops_and_lets_go_of_its_port() -> None:
    server = start_fake_image_server()
    port = server.port
    thread = next(t for t in threading.enumerate() if t.name == "e2e-fake-images")
    assert thread.is_alive() and httpx.get(f"{server.base_url}/img/x.png").status_code == 200
    server.stop()
    assert not thread.is_alive()
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", port), timeout=1):
        pass
    server.stop()  # a second stop is harmless


def test_snipeit_fake_knows_which_texts_may_be_words(registry: None) -> None:
    from app.integrations.snipeit.plugin import SnipeITPlugin

    fake: Any = IntegrationRegistry.get("snipeit")
    real: Any = SnipeITPlugin()
    # The same rule as the real plugin, on the identifiers both recognise.
    for text, word in (("AT-0001", True), ("42", False), ("loc:1", False), ("two words", False)):
        assert fake.could_be_a_word(text) is word, text
        assert real.could_be_a_word(text) is word, text


async def test_the_location_fake_parses_a_code_like_the_real_plugin(registry: None) -> None:
    snipe = IntegrationRegistry.get("snipeit")

    async def ask(code: str) -> Any:
        return await snipe.location_assets(  # type: ignore[attr-defined]
            code, offset=0, limit=5, include_sublocations=False
        )

    for good in ("loc:1", "1", "DE-HAM-01", "a.b", "loc:DE-HAM-01", "9" * 20, "A" * 64):
        assert (await ask(good)).location.id == "loc:1", good
    for bad in ("...", "loc:", "", "a b", "9" * 21 + "x" * 50, "loc:a/b", "A" * 65):
        with pytest.raises(LookupRefusedError) as raised:
            await ask(bad)
        assert raised.value.code == "location_code_invalid", bad


def test_reset_puts_every_module_state_back(registry: None) -> None:
    e2e_app._set_location_state(e2e_app._LocationState(state="down", truncated=True))
    e2e_app._ASSIGNEES.clear()
    e2e_app._IMAGE_BASE = None
    e2e_app.reset_e2e_state()
    assert (e2e_app._LOCATION_STATE, e2e_app._LOCATION_TRUNCATED) == ("ok", False)
    assert set(e2e_app._ASSIGNEES) == {"AT-0001", "AT-0002"}
    assert e2e_app._IMAGE_BASE is None  # the registry fixture's address is gone with the fixture


async def test_search_state_control_route_makes_a_fake_answer_with_a_failure(control: Any) -> None:
    """``POST /__e2e/search-state``: the named fakes fail their search like a slow or dead app."""
    client = control.client
    grocy = IntegrationRegistry.get("grocy")
    snipe = IntegrationRegistry.get("snipeit")
    assert (await grocy.search("oat", offset=0, limit=5)).total == 1  # type: ignore[attr-defined]

    expected: dict[str, type[BaseException]] = {
        "timeout": httpx.ReadTimeout,
        "unreachable": httpx.ConnectError,
        "error": RuntimeError,
    }
    for failure, error in expected.items():
        answer = await client.post(
            "/__e2e/search-state", json={"down": ["grocy"], "failure": failure}
        )
        assert answer.json() == {"down": ["grocy"], "failure": failure}
        with pytest.raises(error):
            await grocy.search("oat", offset=0, limit=5)  # type: ignore[attr-defined]
        # Only the named app: the others keep answering.
        assert (await snipe.search("dell", offset=0, limit=5)).total == 4  # type: ignore[attr-defined]

    await client.post("/__e2e/search-state", json={"down": []})
    assert (await grocy.search("oat", offset=0, limit=5)).total == 1  # type: ignore[attr-defined]
    # The default failure is a timeout, and every fake with a search honours the switch.
    everything = ["snipeit", "grocy", "spoolman", "kept"]
    await client.post("/__e2e/search-state", json={"down": everything})
    for name in ("snipeit", "grocy", "spoolman", "kept"):
        with pytest.raises(httpx.ReadTimeout):
            await IntegrationRegistry.get(name).search("pla", offset=0, limit=5)  # type: ignore[attr-defined]
    # Kept searches under a deadline (the aggregate's way in): the switch holds there too.
    with pytest.raises(httpx.ReadTimeout):
        await IntegrationRegistry.get("kept").search_until(  # type: ignore[attr-defined]
            "pla", offset=0, limit=5, deadline=0.0
        )
    # Not an app of the fakes, or an unknown field: nothing is switched.
    for body in ({"down": ["nope"]}, {"down": ["grocy"], "failure": "x"}, {"other": 1}):
        assert (await client.post("/__e2e/search-state", json=body)).status_code == 422
    with pytest.raises(httpx.ReadTimeout):  # a refused body leaves the state as it was
        await grocy.search("oat", offset=0, limit=5)  # type: ignore[attr-defined]


def test_reset_clears_the_search_state_too(registry: None) -> None:
    e2e_app._set_search_state(e2e_app._SearchState(down=["grocy"], failure="error"))
    e2e_app.reset_e2e_state()
    assert not e2e_app._SEARCH_DOWN
    assert e2e_app._SEARCH_FAILURE == "timeout"


# --- the two fake Paperless servers (1.9.0 P4, Task 30) ---


def test_the_fake_paperless_holds_the_numbers_of_the_mockups() -> None:
    held = e2e_app.e2e_paperless_numbers()
    default = held["default"]
    assert len(default) == 237
    # The gaps below the highest number (460, the hub rows) and the two lost numbers.
    assert not default & {107, 112, 118, 119, 120, 121, 56, 90}
    assert max(default) == 245
    # The second archive is another number space with its own next free number.
    assert held["second"] == set(range(1, 812))


def test_the_fake_paperless_answers_the_calls_of_the_read_client() -> None:
    from tests.helpers.fake_paperless import FakePaperless

    fake = FakePaperless("tok", {1, 2, 3, 10, 11}, prefix="BIZ")
    auth = {"authorization": "Token tok"}

    status, _h, body = fake.answer(
        "GET",
        "/api/documents/?archive_serial_number__gt=2&ordering=archive_serial_number&page_size=2",
        auth,
    )
    assert status == 200
    import json

    page = json.loads(body)
    assert page["count"] == 3
    assert [row["archive_serial_number"] for row in page["results"]] == [3, 10]
    # The highest, by descending order, within a range.
    _s, _h, top = fake.answer(
        "GET",
        "/api/documents/?ordering=-archive_serial_number&archive_serial_number__lte=10&page_size=2",
        auth,
    )
    assert [r["archive_serial_number"] for r in json.loads(top)["results"]] == [10, 3]
    assert json.loads(fake.answer("GET", "/api/documents/next_asn/", auth)[2]) == 12
    assert json.loads(fake.answer("GET", "/api/config/", auth)[2])[0]["barcode_asn_prefix"] == "BIZ"
    assert (
        json.loads(fake.answer("GET", "/api/ui_settings/", auth)[2])["user"]["is_superuser"] is True
    )
    assert json.loads(fake.answer("GET", "/api/statistics/", auth)[2])["documents_total"] == 5


def test_the_fake_paperless_knows_its_own_token_and_never_writes() -> None:
    from tests.helpers.fake_paperless import FakePaperless

    fake = FakePaperless("tok", {1})
    assert fake.answer("GET", "/api/documents/", {"authorization": "Token other"})[0] == 401
    assert fake.answer("GET", "/api/documents/", {})[0] == 401
    assert fake.answer("POST", "/api/documents/", {"authorization": "Token tok"})[0] == 405
    assert fake.answer("DELETE", "/api/documents/1/", {"authorization": "Token tok"})[0] == 405
    assert fake.numbers == {1}


def test_the_fake_paperless_can_be_switched_down_and_reset() -> None:
    from tests.helpers.fake_paperless import FakePaperless

    fake = FakePaperless("tok", {1, 2})
    fake.down = True
    assert fake.answer("GET", "/api/documents/", {"authorization": "Token tok"})[0] == 503
    fake.reset({7})
    assert fake.down is False
    assert fake.numbers == {7}
    assert fake.answer("GET", "/api/documents/", {"authorization": "Token tok"})[0] == 200


def test_the_fake_paperless_clamps_a_page_like_the_real_one_and_says_there_is_more() -> None:
    import json

    from tests.helpers.fake_paperless import PAGE_CAP, FakePaperless

    fake = FakePaperless("tok", set(range(1, 251)))
    auth = {"authorization": "Token tok"}
    first = json.loads(
        fake.answer("GET", "/api/documents/?ordering=archive_serial_number&page_size=1000", auth)[2]
    )
    assert len(first["results"]) == PAGE_CAP
    assert first["count"] == 250
    assert first["next"] is not None
    # The cursor goes on where the page ended; the last page has no next.
    last_seen = first["results"][-1]["archive_serial_number"]
    rest = json.loads(
        fake.answer(
            "GET",
            f"/api/documents/?ordering=archive_serial_number&page_size=1000&archive_serial_number__gt={last_seen}",
            auth,
        )[2]
    )
    assert rest["count"] == 150 and len(rest["results"]) == PAGE_CAP
    tail = json.loads(
        fake.answer(
            "GET",
            "/api/documents/?ordering=archive_serial_number&page_size=1000&archive_serial_number__gt=200",
            auth,
        )[2]
    )
    assert len(tail["results"]) == 50 and tail["next"] is None


def test_the_fake_paperless_can_be_a_user_who_does_not_see_everything_and_late() -> None:
    import json

    from tests.helpers.fake_paperless import FakePaperless

    fake = FakePaperless("tok", {1})
    auth = {"authorization": "Token tok"}
    fake.superuser = False
    assert (
        json.loads(fake.answer("GET", "/api/ui_settings/", auth)[2])["user"]["is_superuser"]
        is False
    )
    fake.delay_s = 9.0
    fake.reset({1})
    assert fake.superuser is True and fake.delay_s == 0.0


def test_the_paperless_control_state_changes_what_the_fake_does_and_fails_loudly_without_the_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.helpers.fake_paperless import FakePaperless

    monkeypatch.setitem(e2e_app._PAPERLESS_FAKES, "default", FakePaperless("tok", {1}))
    body = e2e_app._PaperlessState.model_validate(
        {"connection": "default", "delay_s": 9, "superuser": False}
    )
    app = SimpleNamespace(
        state=SimpleNamespace(
            paperless_connections=SimpleNamespace(
                _clients={"default": SimpleNamespace(_cached={"k": 1})}
            )
        )
    )
    answer = e2e_app._set_paperless_state(app, body)
    assert answer == {"connection": "default", "down": False, "delay_s": 9.0, "superuser": False}
    assert app.state.paperless_connections._clients["default"]._cached == {}
    # A hub whose holder has no `_clients` any more is a loud failure, not a silently kept cache.
    broken = SimpleNamespace(state=SimpleNamespace(paperless_connections=SimpleNamespace()))
    with pytest.raises(AttributeError, match="_clients"):
        e2e_app._set_paperless_state(broken, body)


def test_the_two_fakes_have_their_own_tokens() -> None:
    assert e2e_app.E2E_PAPERLESS_TOKEN != e2e_app.E2E_PAPERLESS_SECOND_TOKEN
    assert len(e2e_app.E2E_PAPERLESS_TOKEN) >= 16


def test_a_third_fake_paperless_waits_for_the_connection_a_spec_adds() -> None:
    """The spec of the settings adds a third connection through the page: it needs an address and
    a token of a Paperless nobody uses yet. The fake exists from the start and is never switched
    down or seeded."""
    held = e2e_app.e2e_paperless_numbers()
    assert set(held) == {"default", "second", "third"}
    assert 0 < len(held["third"]) < 100
    tokens = {
        e2e_app.E2E_PAPERLESS_TOKEN,
        e2e_app.E2E_PAPERLESS_SECOND_TOKEN,
        e2e_app.E2E_PAPERLESS_THIRD_TOKEN,
    }
    assert len(tokens) == 3  # each fake refuses the token of the others
    # Invented, from a prefix and a repeated word: nothing in the file looks like a credential.
    assert e2e_app.E2E_PAPERLESS_THIRD_TOKEN == "e2e-paperless-token-" + "third" * 3


def test_the_paperless_control_state_refuses_an_unknown_connection() -> None:
    with pytest.raises(Exception, match="connection"):
        e2e_app._PaperlessState.model_validate({"connection": "third", "down": True})
