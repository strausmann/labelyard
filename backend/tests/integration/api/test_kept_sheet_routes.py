# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A Kept item on a label sheet, without a web address (1.9.0 P4, #173, Codex on #545).

The real routes, the real Kept plugin and a fake Kept (GET only). The web address check follows
what the destination sheet draws (spec 12.5): a sheet type without QR draws a QR layout as text,
which needs no address; a sheet type with QR still refuses. Every host and code is invented.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
import respx
from app.config import get_settings

from tests.helpers.fake_kept import BASE, BOX_CODE, DRILL_CODE, TOKEN, FakeKept
from tests.integration.api.test_sheet_print_api import (
    G_SMALL,
    Rig,
    _err,
    _sheet,
    _type,
    running,
)

pytestmark = pytest.mark.asyncio

QR_TYPE = "acme-t1"  # the rig's own type: it draws QR codes
TEXT_TYPE = "acme-small"


@pytest.fixture(autouse=True)
def _kept_without_web_address(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LABELYARD_KEPT_URL", BASE)
    monkeypatch.setenv("LABELYARD_KEPT_TOKEN", TOKEN)
    monkeypatch.delenv("LABELYARD_KEPT_WEB_URL", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@asynccontextmanager
async def hub() -> AsyncIterator[Rig]:
    from app.integrations import _discover_plugins
    from app.integrations.registry import IntegrationRegistry

    if not IntegrationRegistry.names():
        _discover_plugins()

    async def seeds() -> None:
        await _type(TEXT_TYPE, "SM1", G_SMALL, allow_qr=False)

    with respx.mock(assert_all_called=False) as router:
        FakeKept(router)
        async with running(seeds=seeds) as rig:
            yield rig


def _kept(content_type: str, code: str = BOX_CODE) -> dict[str, Any]:
    return {"content_type": content_type, "lookup": {"app": "kept", "identifier": code}}


async def _preview(rig: Rig, body: dict[str, Any]) -> Any:
    return await rig.client.post(f"{rig.url()}/preview", json=body, headers=rig.reader)


async def test_a_text_only_sheet_takes_a_kept_qr_layout_without_the_web_address() -> None:
    async with hub() as rig:
        code = await _sheet(key=TEXT_TYPE)
        body = {"items": [_kept("qr_two_lines")], "placements": [{"sheet": code}]}
        previewed = await _preview(rig, body)
        printed = await rig.print(body)
        assert previewed.status_code == 200, previewed.text
        (cell,) = [c for c in previewed.json()["pages"][0]["cells"] if c["item_index"] == 0]
        assert cell["mapped"] is True
        assert printed.status_code == 202, printed.text
        payload = await rig.job_payload(printed.json()["pages"][0]["job_id"])
        assert [c["content_type"] for c in payload["detail"]["cells"]] == ["text_two_lines"]


async def test_a_qr_sheet_still_refuses_a_kept_qr_layout_without_the_web_address() -> None:
    async with hub() as rig:
        code = await _sheet(key=QR_TYPE)
        body = {"items": [_kept("qr_two_lines")], "placements": [{"sheet": code}]}
        previewed = await _preview(rig, body)
        printed = await rig.print(body)
    for refused in (previewed, printed):
        assert refused.status_code == 422, refused.text
        assert _err(refused)["error_code"] == "web_address_required"


async def test_the_refusal_names_the_item_that_draws_a_code() -> None:
    """Two items on a QR sheet: a text layout of Kept prints, the QR layout after it does not,
    and the answer says which one (the item order the per-sheet list is built in)."""
    async with hub() as rig:
        code = await _sheet(key=QR_TYPE)
        text_only = {"items": [_kept("text_two_lines")], "placements": [{"sheet": code}]}
        both = {
            "items": [_kept("text_two_lines"), _kept("qr_two_lines", DRILL_CODE)],
            "placements": [{"sheet": code}],
        }
        accepted = await _preview(rig, text_only)
        refused = await _preview(rig, both)
    assert accepted.status_code == 200, accepted.text
    assert refused.status_code == 422, refused.text
    assert _err(refused)["error_code"] == "web_address_required"
    assert _err(refused)["error_detail"]["item_index"] == 1


# --- the Kept label itself (1.9.0 P5b, ADR 0090) -------------------------------------------------


def _kept_label(code: str = BOX_CODE) -> dict[str, Any]:
    return _kept("kept_label", code)


async def test_a_qr_sheet_with_a_kept_item_and_no_address_is_refused_before_any_cell_is_reserved() -> (  # noqa: E501
    None
):
    """Every cell form of the Kept label carries the address: on a sheet that draws codes a Kept
    item without one is refused before a cell is reserved (it drew text only before ADR 0090)."""
    from app.models.job import Job

    from tests.integration.api.test_sheet_print_api import _count

    async with hub() as rig:
        code = await _sheet(key=QR_TYPE)
        previewed = await _preview(rig, {"items": [_kept_label()], "placements": [{"sheet": code}]})
        printed = await rig.print({"items": [_kept_label()], "placements": [{"sheet": code}]})
        jobs = await _count(Job)
    for refused in (previewed, printed):
        assert refused.status_code == 422, refused.text
        assert _err(refused)["error_code"] == "web_address_required"
        assert _err(refused)["error_detail"]["item_index"] == 0
    assert jobs == 0


async def test_a_sheet_item_with_allow_qr_false_and_no_address_prints_text() -> None:
    async with hub() as rig:
        code = await _sheet(key=TEXT_TYPE)
        body = {"items": [_kept_label()], "placements": [{"sheet": code}]}
        previewed = await _preview(rig, body)
        printed = await rig.print(body)
    assert previewed.status_code == 200, previewed.text
    assert printed.status_code == 202, printed.text


async def test_a_sheet_cell_that_draws_the_address_without_one_refuses_with_web_address_required() -> (  # noqa: E501
    None
):
    """The refusal asks the variant of the cell: on a sheet that draws codes the text item before
    it prints, the Kept label whose cell draws the address is named."""
    async with hub() as rig:
        code = await _sheet(key=QR_TYPE)
        text_first = {
            "items": [_kept("text_two_lines"), _kept_label(DRILL_CODE)],
            "placements": [{"sheet": code}],
        }
        refused = await _preview(rig, text_first)
    assert refused.status_code == 422, refused.text
    assert _err(refused)["error_code"] == "web_address_required"
    assert _err(refused)["error_detail"]["item_index"] == 1
