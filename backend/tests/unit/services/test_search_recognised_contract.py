# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Every text a plugin recognises resolves with the form it gives back (#343, review round 1).

The search looks up ``canonical_id(text)``, not the typed text. A plugin whose ``lookup`` does
not take its own canonical form would never give an exact hit for ``#12`` or a label link, and
a test with a fake plugin that accepts any text cannot see it. This runs the real plugins
against their own fake upstreams. All hosts, keys and ids are invented.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import httpx
import pytest
import respx
from app.config import get_settings
from app.integrations.base import RecognisingPlugin
from app.integrations.capabilities import LOOKUP_APPS
from app.integrations.grocy.plugin import GrocyPlugin
from app.integrations.kept.plugin import KeptPlugin
from app.integrations.snipeit.plugin import SnipeITPlugin
from app.integrations.spoolman.plugin import SpoolmanPlugin

from tests.helpers.fake_kept import BASE as KEPT_BASE
from tests.helpers.fake_kept import BOX, BOX_CODE, PLACE_GARAGE, TOKEN, FakeKept
from tests.unit.integrations._bound import bound

SNIPE, SNIPE_WEB = "https://snipe-it.example", "https://snipe.public.example"
GROCY, GROCY_WEB = "https://grocy.example", "https://pantry.public.example"
SPOOL = "https://spoolman.example"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name, value in {
        "SNIPEIT_URL": SNIPE,
        "SNIPEIT_WEB_URL": SNIPE_WEB,
        "SNIPEIT_API_KEY": "canary-snipe-key",
        "GROCY_URL": GROCY,
        "GROCY_WEB_URL": GROCY_WEB,
        "GROCY_API_KEY": "canary-grocy-key",
        "SPOOLMAN_URL": SPOOL,
        "KEPT_URL": KEPT_BASE,
        "KEPT_TOKEN": TOKEN,
    }.items():
        monkeypatch.setenv(f"LABELYARD_{name}", value)
        monkeypatch.setenv(f"LABELYARD_{name.split('_')[0]}_TIMEOUT", "5.0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _snipe(respx: respx.MockRouter) -> None:
    respx.get(f"{SNIPE}/api/v1/hardware/bytag/AT-0012").mock(
        return_value=httpx.Response(200, json={"id": 12, "asset_tag": "AT-0012", "name": "Laptop"})
    )
    respx.get(f"{SNIPE}/api/v1/hardware/bytag/12").mock(return_value=httpx.Response(404))
    respx.get(f"{SNIPE}/api/v1/hardware/12").mock(
        return_value=httpx.Response(200, json={"id": 12, "asset_tag": "AT-0012", "name": "Laptop"})
    )
    respx.get(f"{SNIPE}/api/v1/locations/5").mock(
        return_value=httpx.Response(200, json={"id": 5, "name": "SH-5 - Shelf"})
    )


def _grocy(respx: respx.MockRouter) -> None:
    respx.get(f"{GROCY}/api/objects/products/42").mock(
        return_value=httpx.Response(200, json={"id": 42, "name": "Milch"})
    )


def _spoolman(respx: respx.MockRouter) -> None:
    respx.get(f"{SPOOL}/api/v1/spool/12").mock(
        return_value=httpx.Response(
            200, json={"id": 12, "filament": {"vendor": {"name": "V"}, "name": "PLA"}}
        )
    )


#: plugin class, the upstream, and the texts a person types or scans for an item that exists.
CASES: dict[str, tuple[type, Callable[[respx.MockRouter], None], list[str]]] = {
    "snipeit": (
        SnipeITPlugin,
        _snipe,
        ["AT-0012", "12", "loc:5", f"{SNIPE_WEB}/hardware/12", f"{SNIPE_WEB}/locations/5"],
    ),
    "grocy": (GrocyPlugin, _grocy, ["42", f"{GROCY_WEB}/product/42"]),
    "spoolman": (SpoolmanPlugin, _spoolman, ["12", "#12", " #12 "]),
    "kept": (
        KeptPlugin,
        lambda router: None,  # FakeKept is mounted by the test
        [
            BOX_CODE,
            "7kq-4mz",
            f"{KEPT_BASE}/l/{BOX_CODE}",
            f"/t/{BOX}",
            BOX,
            f"place:{PLACE_GARAGE}",
        ],
    ),
}


def _cases() -> list[tuple[str, str]]:
    return [(app, text) for app, (_, _, texts) in CASES.items() for text in texts]


def test_every_integration_that_resolves_ids_has_a_case() -> None:
    """A new integration with a lookup must add its recognised forms here."""
    assert set(LOOKUP_APPS) <= set(CASES)


@pytest.mark.asyncio
@pytest.mark.parametrize(("app", "text"), _cases())
async def test_a_recognised_text_resolves_with_its_canonical_form(
    app: str, text: str, respx_mock: respx.MockRouter
) -> None:
    cls, mount, _ = CASES[app]
    mount(respx_mock)
    FakeKept(respx_mock)
    plugin: Any = bound(cls)
    assert isinstance(plugin, RecognisingPlugin)
    canonical = plugin.canonical_id(text)
    assert canonical is not None, f"{app} does not recognise {text!r}"
    label = await _lookup(plugin, canonical)
    assert label.source_app == app


async def _lookup(plugin: Any, identifier: str) -> Any:
    lookup: Callable[[str], Awaitable[Any]] = plugin.lookup
    return await lookup(identifier)


@pytest.mark.asyncio
async def test_the_typed_text_is_not_always_what_lookup_takes(respx_mock: respx.MockRouter) -> None:
    """The trap: Spoolman's lookup refuses ``#12`` itself, so the search must pass ``12``."""
    from app.services.errors import AppLookupNotFoundError

    _spoolman(respx_mock)
    plugin = bound(SpoolmanPlugin)
    with pytest.raises(AppLookupNotFoundError):
        await plugin.lookup("#12")
    assert respx_mock.calls.call_count == 0  # refused without a request
