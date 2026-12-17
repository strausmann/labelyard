# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The label preview names the Kept variant and the directions of the tape (1.9.0 P5b, #551).

The settings page draws a Kept label for the tape of a printer and shows what the hub says about
it: the variant that is drawn, its size, and which direction the tape cannot do. The answer is the
one of the print (the same pure functions), in two JSON headers next to the PNG.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.helpers.web_url_hub import Hub, h, hub

pytestmark = pytest.mark.asyncio

__all__ = ["hub"]


def _facts(style: str, orientation: str | None = None) -> dict[str, Any]:
    return {
        "kind": "container",
        "code": "B4N-9TW",
        "name": "Christmas decorations",
        "place_path": ["Cellar", "Shelf 3"],
        "brand_model": "IKEA SAMLA 22 l",
        "style": style,
        "orientation": orientation,
        "classic": None,
    }


async def _preview(hub: Hub, tape_mm: int, kept: dict[str, Any] | None, **extra: Any):
    body: dict[str, Any] = {
        "content_type": "kept_label" if kept else "qr_two_lines",
        "tape_mm": tape_mm,
        "data": {"kept": kept, "qr_payload": "https://kept.example.invalid/l/B4N9TW"}
        if kept
        else {"primary_id": "A", "title": "B", "qr_payload": "https://kept.example.invalid/l/A"},
        **extra,
    }
    async with hub.running() as (client, keys):
        return await client.post("/api/v1/render/preview", json=body, headers=h(keys.read))


def _answer(r) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    return json.loads(r.headers["x-labelyard-variant"]), json.loads(
        r.headers["x-labelyard-directions"]
    )


async def test_tower_on_a_ql_62_roll_is_stacked_and_says_along_is_not_drawn(hub: Hub) -> None:
    r = await _preview(hub, 62, _facts("tower"))
    assert r.status_code == 200, r.text
    variant, directions = _answer(r)
    assert variant["id"] == "tower"
    assert variant["style"] == "tower"
    assert variant["arrangement"] == "stacked"
    assert directions["across"] == {"available": True, "reason": None}
    assert directions["along"] == {"available": False, "reason": "tower_is_stacked"}


async def test_the_size_on_a_ql_62_roll_is_the_image_at_300_dpi(hub: Hub) -> None:
    from io import BytesIO

    from PIL import Image

    r = await _preview(hub, 62, _facts("kept"))
    variant, _ = _answer(r)
    # The pixels are pinned, so a change of the drawing or of the dpi shows here.
    assert Image.open(BytesIO(r.content)).size == (696, 272)
    assert (variant["width_mm"], variant["height_mm"]) == (58.9, 23.0)


async def test_the_size_on_p_touch_12_mm_tape_is_the_image_at_180_dpi(hub: Hub) -> None:
    from io import BytesIO

    from PIL import Image

    r = await _preview(hub, 12, _facts("kept"))
    variant, _ = _answer(r)
    assert Image.open(BytesIO(r.content)).size == (275, 70)
    assert (variant["width_mm"], variant["height_mm"]) == (38.8, 9.9)


async def test_tower_on_p_touch_12_mm_tape_names_what_the_tape_cannot_do(hub: Hub) -> None:
    r = await _preview(hub, 12, _facts("tower"))
    assert r.status_code == 200, r.text
    variant, directions = _answer(r)
    assert (variant["id"], variant["style"], variant["fallback_from"]) == (
        "kept_tape_12",
        "kept",
        "tower",
    )
    assert directions["along"] == {"available": True, "reason": None}
    assert directions["across"] == {"available": False, "reason": "tape_too_narrow_for_across"}


async def test_headline_on_a_narrow_tape_falls_back_and_says_what_it_fell_back_from(
    hub: Hub,
) -> None:
    r = await _preview(hub, 12, _facts("headline"))
    assert r.status_code == 200, r.text
    variant, _ = _answer(r)
    assert (variant["id"], variant["style"], variant["fallback_from"]) == (
        "name_first_tape",
        "name_first",
        "headline",
    )


async def test_classic_on_a_ql_29_roll_is_drawn_as_the_kept_style(hub: Hub) -> None:
    r = await _preview(hub, 29, {**_facts("classic"), "classic": {"content_type": "qr_two_lines"}})
    assert r.status_code == 200, r.text
    variant, _ = _answer(r)
    assert (variant["id"], variant["style"], variant["fallback_from"]) == (
        "kept_ql29",
        "kept",
        "classic",
    )


async def test_a_label_that_is_not_kept_gets_no_variant_headers(hub: Hub) -> None:
    r = await _preview(hub, 62, None, orientation="across")
    assert r.status_code == 200, r.text
    assert "x-labelyard-variant" not in r.headers
    assert "x-labelyard-directions" not in r.headers


async def test_the_headers_are_declared_in_the_openapi_answer(hub: Hub) -> None:
    async with hub.running() as (client, _keys):
        spec = (await client.get("/openapi.json")).json()
    headers = spec["paths"]["/api/v1/render/preview"]["post"]["responses"]["200"]["headers"]
    assert {"X-Labelyard-Variant", "X-Labelyard-Directions"} <= set(headers)
