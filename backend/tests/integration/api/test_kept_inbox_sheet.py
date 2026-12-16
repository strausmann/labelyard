# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A Kept line of the inbox on a label sheet, without a web address (1.9.0 P4, #173).

Like ``test_kept_sheet_routes.py`` for the inbox route: the check follows what the destination
sheet draws. A line whose layout is a QR layout prints as text on a sheet type without QR.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

import httpx
import pytest
import respx
from app.config import get_settings
from app.sheets import type_service as ts

from tests.helpers.fake_kept import BASE, BOX_CODE, TOKEN
from tests.integration.api.inbox_support import seed_line
from tests.integration.api.test_inbox_print_sheet import (
    _code,
    _factory,
    _park,
    _set_freshness,
    _sheet,
    running,
)
from tests.integration.api.test_sheet_print_api import G_SMALL

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _kept_without_web_address(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LABELYARD_KEPT_URL", BASE)
    monkeypatch.setenv("LABELYARD_KEPT_TOKEN", TOKEN)
    monkeypatch.delenv("LABELYARD_KEPT_WEB_URL", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def _text_sheet() -> str:
    async with _factory()() as s:
        await ts.create_type(
            s, ts.TypeFields("acme-small", "SM1", "Acme", ["T-1"], None, False), G_SMALL, actor="t"
        )
    from tests.integration.api.test_sheet_print_api import _sheet as sheet_of_type

    return await sheet_of_type(key="acme-small")


async def test_a_text_only_sheet_takes_a_kept_qr_line_without_the_web_address() -> None:
    async with running() as rig:
        line = await _park("Box", source_app="kept", ref=BOX_CODE, qr=False)
        code = await _text_sheet()
        previewed = await rig.preview([line], code)
        printed = await rig.print([line], code)
    assert previewed.status_code == 200, previewed.text
    assert printed.status_code == 202, printed.text


async def test_a_qr_sheet_still_refuses_a_kept_qr_line_without_the_web_address() -> None:
    async with running() as rig:
        line = await _park("Box", source_app="kept", ref=BOX_CODE, qr=False)
        code = await _sheet()
        previewed = await rig.preview([line], code)
        printed = await rig.print([line], code)
    for refused in (previewed, printed):
        assert refused.status_code == 422, refused.text
        assert _code(refused) == "web_address_required"


# -- the name of a Kept line (Codex on #545): line 2 of the label is no name --------------------


async def _kept_line(name: str, second_line: str) -> Any:
    """A parked Kept line as the lookup stores it: name in ``primary_id``, line 2 in ``title``."""
    return await seed_line(
        second_line,
        source_app="kept",
        item_ref=BOX_CODE,
        extra={"primary_id": name},
    )


@pytest.mark.parametrize(
    ("name", "second_line"),
    [("Hammer", "In Garage"), ("BOX-022-001", "IKEA SAMLA 22 l")],
)
async def test_the_inbox_shows_the_kept_name_not_the_second_line(
    name: str, second_line: str
) -> None:
    async with running() as rig:
        await _kept_line(name, second_line)
        listed = await rig.hub.client.get("/api/v1/inbox", headers=rig.reader)
    (line,) = listed.json()["items"]
    assert line["title"] == name
    assert line["snapshot"]["title"] == name
    assert line["snapshot"]["primary_id"] == second_line


async def test_another_app_keeps_its_title() -> None:
    async with running() as rig:
        await _park("Milk")
        listed = await rig.hub.client.get("/api/v1/inbox", headers=rig.reader)
    (line,) = listed.json()["items"]
    assert line["title"] == "Milk"


async def test_the_sheet_item_map_names_the_kept_item() -> None:
    async with running() as rig:
        line = await _kept_line("Hammer", "In Garage")
        code = await _text_sheet()
        previewed = await rig.preview([(line, 1)], code)
    assert previewed.status_code == 200, previewed.text
    assert [e["title"] for e in previewed.json()["item_map"]] == ["Hammer"]


# -- a Kept line written without a lookup keeps Kept's own order (name in primary_id) -----------

_LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}


@contextmanager
def _kept_down() -> Iterator[None]:
    with respx.mock(assert_all_called=False) as router:
        router.route(host="kept.example.invalid").mock(side_effect=httpx.ConnectError("down"))
        yield


async def _add_while_down(rig: Any) -> None:
    key = await rig.hub.make_key("inbox")
    resp = await rig.hub.client.post(
        "/api/v1/inbox/items",
        json={
            "items": [
                {
                    "layout": _LAYOUT,
                    "copies": 1,
                    "lookup": {"app": "kept", "identifier": BOX_CODE},
                    "data": {"title": "Hammer", "primary_id": BOX_CODE},
                }
            ]
        },
        headers=key,
    )
    assert resp.status_code == 200, resp.text


async def _import_while_down(rig: Any) -> None:
    key = await rig.hub.make_key("read")
    resp = await rig.hub.client.post(
        "/api/v1/inbox/import",
        json={
            "device_id": "device-1",
            "lines": [
                {
                    "app": "kept",
                    "id": BOX_CODE,
                    "name": "Hammer",
                    "content_type": "qr_two_lines",
                    "copies": 1,
                }
            ],
        },
        headers=key,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["results"][0]["snapshot_complete"] is False


@pytest.mark.parametrize("write", [_add_while_down, _import_while_down])
async def test_a_kept_line_written_while_kept_is_down_shows_the_name_everywhere(write: Any) -> None:
    with _kept_down():
        async with running() as rig:
            await write(rig)
            await _set_freshness(rig.hub, "snapshot")  # Kept is down: print the stored data
            listed = (await rig.hub.client.get("/api/v1/inbox", headers=rig.reader)).json()
            (line,) = listed["items"]
            code = await _text_sheet()
            previewed = await rig.preview([(UUID(line["id"]), line["version"])], code)
            printed = await rig.print([(UUID(line["id"]), line["version"])], code)
            assert printed.status_code == 202, printed.text
            await rig.until_cells_used(code, 1)
            sheet = (await rig.hub.client.get(f"/api/v1/sheets/{code}", headers=rig.reader)).json()
    assert line["title"] == "Hammer" and line["snapshot"]["title"] == "Hammer"
    assert [e["title"] for e in previewed.json()["item_map"]] == ["Hammer"]
    assert [c["purpose"] for c in sheet["cells"] if c["state"] == "used"] == ["Hammer"]
