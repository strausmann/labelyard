# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A picture is asked for by the item's canonical id. It may join two spellings only when the
plugin itself resolves both to the same item (else one item shows another one's picture)."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
import respx
from app.config import get_settings
from app.images.service import _item_id
from app.images.source import Generated, UpstreamImage
from app.integrations.grocy.plugin import GrocyNotFoundError, GrocyPlugin
from app.integrations.snipeit.plugin import SnipeITNotFoundError, SnipeITPlugin
from app.integrations.spoolman.plugin import SpoolmanPlugin

from tests.unit.integrations._bound import bound

GROCY = "https://grocy.example"
SNIPE = "https://snipe-it.example"
SPOOLMAN = "https://spoolman.example"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name, value in {
        "GROCY_URL": GROCY,
        "GROCY_API_KEY": "canary-grocy-key",
        "SNIPEIT_URL": SNIPE,
        "SNIPEIT_API_KEY": "canary-snipe-key",
        "SPOOLMAN_URL": SPOOLMAN,
    }.items():
        monkeypatch.setenv(f"LABELYARD_{name}", value)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
@respx.mock(assert_all_called=False)
async def test_grocy_keeps_the_leading_zeros_of_a_barcode(respx_mock: respx.MockRouter) -> None:
    """``0012`` is product 12 when there is one, else barcode ``0012``, never barcode ``12``."""
    for spelling in ("0012", "12"):
        respx_mock.get(f"{GROCY}/api/objects/products/{spelling}").mock(
            return_value=httpx.Response(400)
        )
    respx_mock.get(f"{GROCY}/api/stock/products/by-barcode/0012").mock(
        return_value=httpx.Response(200, json={"product": {"id": 3, "name": "own"}})
    )
    other = respx_mock.get(f"{GROCY}/api/stock/products/by-barcode/12").mock(
        return_value=httpx.Response(
            200, json={"product": {"id": 4, "name": "other", "picture_file_name": "other.png"}}
        )
    )
    plugin = bound(GrocyPlugin)

    assert _item_id(plugin, "0012") == "0012"
    assert _item_id(plugin, " 12 ") == "12"
    assert await plugin.image(_item_id(plugin, "0012")) is None
    assert not other.called


@pytest.mark.asyncio
@respx.mock(assert_all_called=False)
async def test_grocy_reads_a_hash_as_part_of_a_barcode_which_it_cannot_be(
    respx_mock: respx.MockRouter,
) -> None:
    plugin = bound(GrocyPlugin)
    assert _item_id(plugin, "#12") == "#12"
    with pytest.raises(GrocyNotFoundError):
        await plugin.image("#12")
    assert _item_id(plugin, "4006381333931") == "4006381333931"
    assert respx_mock.calls.call_count == 0


@pytest.mark.asyncio
@respx.mock(assert_all_called=False)
async def test_snipeit_joins_no_spellings_of_a_number(respx_mock: respx.MockRouter) -> None:
    """``05`` is first an asset tag of its own."""
    respx_mock.get(f"{SNIPE}/api/v1/hardware/bytag/05").mock(
        return_value=httpx.Response(
            200, json={"id": 9, "asset_tag": "05", "image": f"{SNIPE}/uploads/five.png"}
        )
    )
    plugin = bound(SnipeITPlugin)

    assert [_item_id(plugin, text) for text in ("05", "5", "id:05", "#5", "loc:05")] == [
        "05",
        "5",
        "id:05",
        "#5",
        "loc:05",
    ]
    assert await plugin.image("05") == UpstreamImage("/uploads/five.png")
    with pytest.raises(SnipeITNotFoundError):
        await plugin.image("#5")


@pytest.mark.asyncio
@respx.mock(assert_all_called=False)
async def test_spoolman_ids_are_numbers_however_they_are_written(
    respx_mock: respx.MockRouter,
) -> None:
    """Spoolman's id is an integer and nothing else: it has no tags or barcodes to mix up."""
    asked = respx_mock.get(f"{SPOOLMAN}/api/v1/spool/5").mock(
        return_value=httpx.Response(200, json={"id": 5, "filament": {"color_hex": "FF0000"}})
    )
    plugin = bound(SpoolmanPlugin)

    assert [_item_id(plugin, text) for text in ("5", "05", "#5", "#005")] == ["5"] * 4
    assert isinstance(await plugin.image("5"), Generated)
    assert asked.call_count == 1
