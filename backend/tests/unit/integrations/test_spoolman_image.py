# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Spoolman picture is a colour swatch the hub draws itself (ADR 0078, spec 7)."""

from __future__ import annotations

import io
from collections.abc import Callable

import httpx
import pytest
from app.images.source import Generated
from app.integrations.base import ImagePlugin, ImageTargetPlugin
from app.integrations.spoolman.plugin import SpoolmanNotFoundError, SpoolmanPlugin
from PIL import Image

from tests.unit.integrations._bound import bound


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_SPOOLMAN_URL", "https://spoolman.example.invalid")
    from app.config import get_settings

    get_settings.cache_clear()


def _plugin(handler: Callable[[httpx.Request], httpx.Response]) -> SpoolmanPlugin:
    plugin = bound(SpoolmanPlugin)
    plugin._slot.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return plugin


def _spool(color_hex: str | None, **filament: object) -> dict[str, object]:
    return {"id": 7, "filament": {"name": "Canary Red", "color_hex": color_hex, **filament}}


@pytest.mark.asyncio
async def test_swatch_is_valid_png_matching_color_hex() -> None:
    plugin = _plugin(lambda _r: httpx.Response(200, json=_spool("ff5f00")))
    source = await plugin.image("7")
    assert isinstance(source, Generated)
    with Image.open(io.BytesIO(source.png)) as picture:
        picture.load()
        assert picture.format == "PNG"
        assert picture.convert("RGB").getpixel((0, 0)) == (0xFF, 0x5F, 0x00)
        assert picture.size[0] > 0 and picture.size[1] > 0


@pytest.mark.asyncio
async def test_swatch_is_drawn_at_the_thumb_and_detail_edges() -> None:
    plugin = _plugin(lambda _r: httpx.Response(200, json=_spool("ff5f00")))
    source = await plugin.image("7")
    assert isinstance(source, Generated)
    assert source.detail_png is not None
    with Image.open(io.BytesIO(source.png)) as thumb:
        assert thumb.size == (160, 160)
    with Image.open(io.BytesIO(source.detail_png)) as detail:
        assert detail.size == (640, 640)


@pytest.mark.asyncio
async def test_multi_colour_spool_uses_the_first_colour() -> None:
    plugin = _plugin(
        lambda _r: httpx.Response(
            200,
            json=_spool(None, multi_color_hexes="00FF00,0000FF", multi_color_direction="coaxial"),
        )
    )
    source = await plugin.image("7")
    assert isinstance(source, Generated)
    with Image.open(io.BytesIO(source.png)) as picture:
        assert picture.convert("RGB").getpixel((0, 0)) == (0x00, 0xFF, 0x00)


@pytest.mark.asyncio
async def test_spool_without_color_has_no_image() -> None:
    plugin = _plugin(lambda _r: httpx.Response(200, json=_spool(None)))
    assert await plugin.image("7") is None


@pytest.mark.asyncio
async def test_unknown_spool_is_not_found() -> None:
    plugin = _plugin(lambda _r: httpx.Response(404))
    with pytest.raises(SpoolmanNotFoundError):
        await plugin.image("7")


@pytest.mark.asyncio
async def test_non_numeric_spool_id_is_not_found_without_a_request() -> None:
    def no_request(_r: httpx.Request) -> httpx.Response:
        pytest.fail("a malformed id must not reach Spoolman")

    plugin = _plugin(no_request)
    with pytest.raises(SpoolmanNotFoundError):
        await plugin.image("../x")


@pytest.mark.asyncio
async def test_upstream_error_is_not_swallowed() -> None:
    plugin = _plugin(lambda _r: httpx.Response(500))
    with pytest.raises(httpx.HTTPStatusError):
        await plugin.image("7")


def test_spoolman_is_an_image_plugin_with_no_fetch_target() -> None:
    plugin = bound(SpoolmanPlugin)
    assert isinstance(plugin, ImagePlugin)
    assert not isinstance(plugin, ImageTargetPlugin)
