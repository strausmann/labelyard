# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Spoolman spool details (1.9.0 P4 Task 9, #244, ADR 0080).

Payloads are invented and shaped like Spoolman's ``/api/v1/spool/<id>`` answer. The comment and
the extra fields carry a canary person: neither may reach the details. The fake upstream fails
on anything but GET.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import respx
from app.config import get_settings
from app.integrations.base import DetailsPlugin
from app.integrations.spoolman.plugin import SpoolmanNotFoundError, SpoolmanPlugin

from tests.unit.integrations._bound import bound

BASE = "https://spoolman-details.example"
PERSON = "Zed Canary"

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LABELYARD_SPOOLMAN_URL", BASE)
    monkeypatch.setenv("LABELYARD_SPOOLMAN_TIMEOUT", "5.0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def spool(**over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": 3,
        "filament": {
            "id": 1,
            "name": "PLA Matte Red",
            "material": "PLA",
            "color_hex": "ff0000",
            "vendor": {"id": 1, "name": "Acme"},
            "comment": f"ordered by {PERSON}",
        },
        "remaining_weight": 850.5,
        "location": "Shelf 2",
        "lot_nr": "LOT-77",
        "comment": f"belongs to {PERSON}",
        "extra": {"owner": PERSON},
    }
    row.update(over)
    return row


class FakeSpoolman:
    def __init__(self, answer: dict[str, Any] | None = None) -> None:
        self.answer = spool() if answer is None else answer
        self.calls: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        assert request.method == "GET", f"{request.method} {request.url.path}"
        path = request.url.path
        if path == "/api/v1/spool/3":
            return httpx.Response(200, json=self.answer)
        if path == "/api/v1/spool/401":
            return httpx.Response(401, json={"message": f"denied for {PERSON}"})
        if path == "/api/v1/spool/500":
            return httpx.Response(500, json={"message": f"boom {PERSON}"})
        if path == "/api/v1/spool/504":
            raise httpx.ReadTimeout(f"timed out {BASE}{path}")
        return httpx.Response(404, json={"message": "Spool not found"})


def mount(fake: FakeSpoolman) -> None:
    respx.route(host="spoolman-details.example").mock(side_effect=fake.handle)


def plugin() -> SpoolmanPlugin:
    return bound(SpoolmanPlugin)


async def test_plugin_is_a_details_plugin_without_a_person_key() -> None:
    p = plugin()
    assert isinstance(p, DetailsPlugin)
    assert p.person_fact_keys == frozenset()


@respx.mock
async def test_fields_in_fixed_order() -> None:
    mount(FakeSpoolman())
    details = await plugin().details("3")
    assert (details.title, details.kind, details.image) == ("Acme PLA Matte Red", "spool", True)
    assert [(f.key, f.value, f.kind) for f in details.fields] == [
        ("vendor", "Acme", "text"),
        ("filament", "PLA Matte Red", "text"),
        ("material", "PLA", "text"),
        ("colour", "#FF0000", "text"),
        ("remaining", "851 g", "quantity"),
        ("location", "Shelf 2", "text"),
        ("lot_number", "LOT-77", "text"),
    ]
    assert details.restricted == []


@respx.mock
async def test_missing_fields_omitted() -> None:
    mount(FakeSpoolman({"id": 3, "filament": {"name": " "}, "location": "", "lot_nr": None}))
    details = await plugin().details("3")
    assert details.fields == []
    assert details.image is False
    text = details.model_dump_json()
    assert "None" not in text and '"null"' not in text


@respx.mock
async def test_spool_comment_never_in_details() -> None:
    mount(FakeSpoolman())
    text = (await plugin().details("3")).model_dump_json()
    for part in ("Zed", "Canary", "belongs", "ordered", "owner", "comment"):
        assert part not in text


@respx.mock
async def test_multi_colour_filament_lists_every_colour() -> None:
    answer = spool()
    answer["filament"]["multi_color_hexes"] = "ff0000,00ff00"
    mount(FakeSpoolman(answer))
    got = {f.key: f.value for f in (await plugin().details("3")).fields}
    assert got["colour"] == "#FF0000, #00FF00"


@respx.mock
async def test_details_error_paths() -> None:
    mount(FakeSpoolman())
    with pytest.raises(SpoolmanNotFoundError):
        await plugin().details("404")
    for ident in ("401", "500"):
        with pytest.raises(httpx.HTTPStatusError) as err:
            await plugin().details(ident)
        assert PERSON not in str(err.value)
    with pytest.raises(httpx.TimeoutException):
        await plugin().details("504")


@respx.mock
async def test_details_get_only() -> None:
    fake = FakeSpoolman()
    mount(fake)
    await plugin().details("3")
    assert {c.method for c in fake.calls} == {"GET"}
    assert [c.url.path for c in fake.calls] == ["/api/v1/spool/3"]
