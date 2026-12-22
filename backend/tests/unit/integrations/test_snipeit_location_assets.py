# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Snipe-IT: the assets at a location (1.9.0 P4 Task 10, #236).

The fake upstream is ``tests/helpers/fake_snipe_locations.py``; every payload is invented.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
import respx
from app.config import get_settings
from app.integrations.base import LocationAssetsPlugin
from app.integrations.snipeit.plugin import (
    SnipeITAmbiguousLocationError,
    SnipeITLocationSearchTruncatedError,
    SnipeITNotFoundError,
    SnipeITPlugin,
)

from tests.helpers.fake_snipe_locations import FakeSnipeLocations, asset, place
from tests.unit.integrations._bound import bound

BASE = "https://snipe-it.example"
pytestmark = pytest.mark.asyncio

PARENT = place(10, "SH-A01 - Shelf A01")
D03 = place(11, "SH-A01-D03 - Drawer 3")
D04 = place(12, "SH-A01-D04")
OTHER = place(13, "SH-A010 - Other shelf")


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LABELYARD_SNIPEIT_URL", BASE)
    monkeypatch.setenv("LABELYARD_SNIPEIT_API_KEY", "canary-snipe-key-0123456789")
    monkeypatch.setenv("LABELYARD_SNIPEIT_TIMEOUT", "5.0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def shelf(**kw: bool) -> FakeSnipeLocations:
    assets = [asset(1, PARENT), asset(2, PARENT), asset(3, D03), asset(4, D04), asset(5, OTHER)]
    return FakeSnipeLocations([PARENT, D03, D04, OTHER], assets, **kw)


async def run(
    fake: FakeSnipeLocations,
    code: str = "SH-A01",
    *,
    offset: int = 0,
    limit: int = 50,
    sub: bool = False,
):
    with respx.mock:
        fake.mount(BASE)
        return await bound(SnipeITPlugin).location_assets(
            code, offset=offset, limit=limit, include_sublocations=sub
        )


async def test_plugin_has_the_location_assets_part() -> None:
    assert isinstance(bound(SnipeITPlugin), LocationAssetsPlugin)


async def test_assets_listed_with_name_tag_model_status_location() -> None:
    fake = shelf()
    found = await run(fake)
    assert (found.location.id, found.location.kind) == ("loc:10", "location")
    assert [h.name for h in found.hits] == ["Laptop 1", "Laptop 2"]
    first = found.hits[0]
    assert first.id == "AT-0001"
    assert {f.key: f.value for f in first.facts} == {
        "tag": "AT-0001",
        "model": "ThinkPad X1",
        "serial": "SN1",
        "status": "Ready to deploy",
        "location": "SH-A01 - Shelf A01",
    }
    assert found.total == 2 and found.truncated is False
    assert [p["location_id"] for p in fake.reads("hardware")] == ["10"]


async def test_paging_uses_offset_limit() -> None:
    assets = [asset(i, PARENT) for i in range(1, 6)]
    found = await run(FakeSnipeLocations([PARENT], assets), offset=2, limit=2)
    assert [h.name for h in found.hits] == ["Laptop 3", "Laptop 4"]
    assert found.total == 5


async def test_sublocations_listed_as_loc_links() -> None:
    found = await run(shelf())
    assert [(h.id, h.kind) for h in found.sublocations] == [
        ("loc:11", "location"),
        ("loc:12", "location"),
    ]


async def test_default_excludes_sublocations() -> None:
    found = await run(shelf())
    assert [h.name for h in found.hits] == ["Laptop 1", "Laptop 2"]


async def test_include_sublocations_adds_child_assets_with_child_code() -> None:
    fake = shelf()
    found = await run(fake, sub=True)
    assert [h.name for h in found.hits] == ["Laptop 1", "Laptop 2", "Laptop 3", "Laptop 4"]
    assert [h.location for h in found.hits] == [
        "SH-A01 - Shelf A01",
        "SH-A01 - Shelf A01",
        "SH-A01-D03",
        "SH-A01-D04",
    ]
    assert found.total == 4
    assert sorted(p["location_id"] for p in fake.reads("hardware")) == ["10", "11", "12"]


async def test_children_are_the_locations_named_with_the_code_prefix_and_a_dash() -> None:
    rows = [PARENT, D03, OTHER, place(14, "XSH-A01-D9 - not a child")]
    fake = FakeSnipeLocations(rows, [], loose_search=True)
    found = await run(fake)
    assert [h.id for h in found.sublocations] == ["loc:11"]  # SH-A010 and XSH-A01-D9 are not


async def test_child_bound_sets_truncated() -> None:
    children = [place(100 + i, f"SH-A01-D{i:03d}") for i in range(250)]
    fake = FakeSnipeLocations([PARENT, *children], [])
    found = await run(fake)
    assert len(found.sublocations) == 200
    assert found.truncated is True
    assert len(fake.reads("locations", search="SH-A01-")) == 2  # two reads of 100, no third


async def test_asset_bound_sets_truncated() -> None:
    assets = [asset(i, PARENT) for i in range(1, 1101)]
    fake = FakeSnipeLocations([PARENT], assets)
    found = await run(fake, limit=50)
    assert found.total == 1000 and found.truncated is True
    assert len(found.hits) == 50
    assert len(fake.reads("hardware")) <= 8


async def test_location_resolved_once_for_label_and_assets() -> None:
    fake = shelf()
    await run(fake)
    assert len(fake.reads("locations", search="SH-A01")) == 1


async def test_numeric_id_is_read_by_id_without_a_code_search() -> None:
    fake = shelf()
    found = await run(fake, "10")
    assert found.location.id == "loc:10"
    assert fake.reads("locations", search="10") == []


# -- outcomes -----------------------------------------------------------------------------


async def test_unknown_code_is_location_not_found_after_a_real_search() -> None:
    fake = shelf()
    with pytest.raises(SnipeITNotFoundError):
        await run(fake, "NOPE-1")
    assert len(fake.reads("locations", search="NOPE-1")) == 1
    assert fake.reads("hardware") == []


async def test_ambiguous_code_carries_structured_candidates_capped_at_ten_and_total() -> None:
    dups = [place(200 + i, f"DUP - {i}") for i in range(12)]
    with pytest.raises(SnipeITAmbiguousLocationError) as caught:
        await run(FakeSnipeLocations(dups, []), "DUP")
    assert len(caught.value.candidates) == 10 and caught.value.total == 12
    assert caught.value.candidates[0] == {"id": 200, "name": "DUP - 0"}


async def test_truncated_search_is_too_broad() -> None:
    rows = [place(i, f"SH-{i}") for i in range(2500)]
    with pytest.raises(SnipeITLocationSearchTruncatedError):
        await run(FakeSnipeLocations(rows, []), "SH")
