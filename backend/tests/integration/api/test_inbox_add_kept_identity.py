# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""One Kept item is one inbox line, whichever form it was added by (review of 1.9.0 P4 task 7).

A place added from the search carries the id ``place:<uuid>``, the same place added from a scan
its short code; a thing added by a ``/t/<uuid>`` link or its code is the same. The line's
reference is the folded short code when the lookup knows it, so both adds merge.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import respx
from app.config import get_settings
from app.integrations.kept.plugin import KeptPlugin
from app.integrations.registry import IntegrationRegistry

from tests.helpers.fake_kept import BASE as KEPT_BASE
from tests.helpers.fake_kept import (
    BOX,
    BOX_CODE,
    DRILL,
    DRILL_CODE,
    GARAGE_CODE,
    PLACE_GARAGE,
    TOKEN,
    FakeKept,
)
from tests.integration.api.inbox_support import LAYOUT, all_items
from tests.unit.integrations._bound import bound

pytestmark = pytest.mark.asyncio


@pytest.fixture
def kept(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeKept]:
    monkeypatch.setenv("LABELYARD_KEPT_URL", KEPT_BASE)
    monkeypatch.setenv("LABELYARD_KEPT_TOKEN", TOKEN)
    monkeypatch.setenv("LABELYARD_KEPT_TIMEOUT", "5.0")
    get_settings.cache_clear()
    saved = IntegrationRegistry._plugins.get("kept")
    with respx.mock(assert_all_called=False) as router:
        fake = FakeKept(router)
        IntegrationRegistry._plugins["kept"] = bound(KeptPlugin)
        yield fake
    if saved is None:
        IntegrationRegistry._plugins.pop("kept", None)
    else:
        IntegrationRegistry._plugins["kept"] = saved
    get_settings.cache_clear()


def _kept(identifier: str, **extra: Any) -> dict[str, Any]:
    return {
        "layout": LAYOUT,
        "lookup": {"app": "kept", "identifier": identifier},
        "copies": 1,
        **extra,
    }


@pytest.mark.parametrize(
    ("first", "code"),
    [
        (f"place:{PLACE_GARAGE}", GARAGE_CODE),  # added from the search
        (f"/t/{DRILL}", DRILL_CODE),  # a thing by its page link
        (f"/t/{BOX}", BOX_CODE),  # a container by its page link
    ],
)
async def test_one_item_by_its_search_or_link_form_and_by_its_code_is_one_line(
    inbox_hub, kept: FakeKept, first: str, code: str
) -> None:
    headers = await inbox_hub.make_key("inbox")
    one = (await inbox_hub.post([_kept(first)], headers)).json()
    two = (await inbox_hub.post([_kept(code.lower())], headers)).json()
    assert one["results"][0]["outcome"] == "parked"
    assert two["results"][0]["outcome"] == "merged"
    [line] = await all_items()
    assert line.copies == 2
    assert line.item_ref == code


async def test_different_items_stay_different_lines(inbox_hub, kept: FakeKept) -> None:
    """Counter-test: the canonical reference merges one item, not two."""
    headers = await inbox_hub.make_key("inbox")
    await inbox_hub.post([_kept(DRILL_CODE)], headers)
    await inbox_hub.post([_kept(BOX_CODE)], headers)
    assert sorted(line.item_ref or "" for line in await all_items()) == sorted(
        [DRILL_CODE, BOX_CODE]
    )
