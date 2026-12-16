# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A Kept line of the inbox on a label sheet, without a web address (1.9.0 P4, #173).

Like ``test_kept_sheet_routes.py`` for the inbox route: the check follows what the destination
sheet draws. A line whose layout is a QR layout prints as text on a sheet type without QR.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from app.config import get_settings
from app.sheets import type_service as ts

from tests.helpers.fake_kept import BASE, BOX_CODE, TOKEN
from tests.integration.api.inbox_support import seed_line
from tests.integration.api.test_inbox_print_sheet import _code, _factory, _park, _sheet, running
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
