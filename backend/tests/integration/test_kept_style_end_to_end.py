# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ``kept_style`` layout through the rules API, the webhook and the inbox (1.9.0 P5b, Task 13).

A real hub: the rules read offers the six styles instead of generic layouts, the webhook parks a
line with a ``kept_style`` layout and the facts, and a parked line prints, refreshes, previews and
is checked through the same layout; the answers name the variant that draws, the directions the
medium offers and the hidden flag of a die-cut roll. Every name, code and host is invented.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from app.models.printer_status_cache import PrinterStatusCache

from tests.integration.api.inbox_support import FAKE_APP, Hub, item, running_hub, seed_line
from tests.integration.api.rules_support import BASE, decision
from tests.integration.api.test_inbox_preview import _png_size
from tests.integration.api.test_inbox_print_tape import Rig, _by_id, rig
from tests.integration.api.test_kept_label_webhook_routing import (
    INBOX,
    _fresh_cap,
    _fresh_clock,
    _tape_backend,
    body,
    items,
    now_t,
    rig_with_web,
    set_rules,
    set_store,
    snapshot_of,
)
from tests.unit.services.kept_label.conftest import ADDRESS, CODE, facts

pytestmark = pytest.mark.asyncio

# The fixtures this module borrows from the tests it builds on (the print rig, the webhook rig).
__all__ = ["_fresh_cap", "_fresh_clock", "_tape_backend", "rig"]

SIX = ["kept", "name_first", "headline", "kind_bar", "tower", "classic"]
TOWER = {"kind": "kept_style", "style": "tower", "orientation": "across"}
KEPT_LAYOUT = {"kind": "kept_style", "style": "kept"}


@pytest_asyncio.fixture
async def inbox_hub() -> AsyncIterator[Hub]:
    async with running_hub() as hub:
        yield hub


def _detail(response: Any) -> dict[str, Any]:
    detail: dict[str, Any] = response.json()["detail"]
    return detail


async def _kept_read(hub: Hub, headers: dict[str, str]) -> dict[str, Any]:
    response = await hub.client.get(BASE, headers=headers)
    assert response.status_code == 200, response.text
    [kept] = [i for i in response.json()["integrations"] if i["integration"] == "kept"]
    return dict(kept)


# -- the rules API ---------------------------------------------------------------------------


async def test_the_select_of_a_kept_line_offers_the_six_styles_and_no_generic_layout(
    inbox_hub: Hub,
) -> None:
    headers = await inbox_hub.make_key("admin")
    kept = await _kept_read(inbox_hub, headers)
    assert kept["layout_kind"] == "kept_style"
    assert kept["styles"] == SIX
    assert kept["layouts"] == []  # none of the generic layouts


async def test_the_rule_source_kept_offers_only_styles_and_the_rules_read_says_so(
    inbox_hub: Hub,
) -> None:
    headers = await inbox_hub.make_key("admin")
    kept = await _kept_read(inbox_hub, headers)
    assert kept["directions"] == ["auto", "across", "along"]
    assert kept["default"]["layout"] is None  # the preset prints the kind's own style
    put = await inbox_hub.client.put(
        f"{BASE}/kept/default",
        json={"version": 0, "decision": decision(layout=TOWER)},
        headers=headers,
    )
    assert put.status_code == 200, put.text
    generic = await inbox_hub.client.put(
        f"{BASE}/kept/default",
        json={"version": put.json()["version"], "decision": decision()},
        headers=headers,
    )
    assert generic.status_code == 422, generic.text  # a generic layout is not offered for Kept


async def test_another_source_still_offers_its_generic_layouts(inbox_hub: Hub) -> None:
    headers = await inbox_hub.make_key("admin")
    response = await inbox_hub.client.get(BASE, headers=headers)
    body_ = response.json()
    assert body_["layout_kinds"] == ["content_type", "kept_style"]
    [grocy] = [i for i in body_["integrations"] if i["integration"] == "grocy"]
    assert grocy["layout_kind"] == "content_type"
    assert grocy["styles"] == [] and grocy["directions"] == []
    assert grocy["layouts"][0] == "qr_only"


async def test_a_rule_that_names_a_generic_content_type_for_a_non_kept_source_is_unchanged(
    inbox_hub: Hub,
) -> None:
    headers = await inbox_hub.make_key("admin")
    ok = await inbox_hub.client.put(
        f"{BASE}/grocy/default", json={"version": 0, "decision": decision()}, headers=headers
    )
    assert ok.status_code == 200, ok.text
    style = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": ok.json()["version"], "decision": decision(layout=TOWER)},
        headers=headers,
    )
    assert style.status_code == 422, style.text  # a style belongs to Kept only


async def test_the_rules_read_offers_the_classic_content_types_and_presets(
    inbox_hub: Hub,
) -> None:
    headers = await inbox_hub.make_key("admin")
    kept = await _kept_read(inbox_hub, headers)
    assert kept["classic_content_types"] == [
        "qr_only",
        "qr_one_line",
        "qr_two_lines",
        "qr_three_lines",
    ]
    assert kept["classic_presets"] == ["compact", "small_qr", "standard"]


# -- the webhook ------------------------------------------------------------------------------


async def test_a_decision_without_a_layout_uses_the_kinds_style_and_direction(
    _tape_backend: Any,
) -> None:
    async with rig_with_web(_tape_backend) as rig_:
        await set_rules({"target": "inbox"})  # no layout: the kind's own style
        await set_store(
            rig_,
            {
                "integrations.kept.label.thing.style": "tower",
                "integrations.kept.label.thing.orientation": "along",
            },
        )
        resp = await rig_.send(body(), t=now_t(), delivery="d-kind-style")
    assert resp.status_code == 202, resp.text
    (line,) = await items()
    assert line.layout == {"kind": "kept_style", "style": "tower", "orientation": "along"}


async def test_a_parked_line_stores_the_kept_style_layout_and_the_facts(_tape_backend: Any) -> None:
    async with rig_with_web(_tape_backend) as rig_:
        await set_rules({"target": "inbox", "layout": TOWER})
        resp = await rig_.send(body(), t=now_t(), delivery="d-park-style")
    assert resp.status_code == 202, resp.text
    (line,) = await items()
    assert line.layout == TOWER
    stored = snapshot_of(line)
    assert stored["kept"]["code"] == "K7D2QX" and stored["kept"]["kind"] == "thing"
    assert stored.get("qr_payload") is None  # a parked line never holds a code


async def test_the_webhook_print_carries_the_layouts_style_over_the_facts(
    _tape_backend: Any,
) -> None:
    from tests.integration.api.test_kept_label_webhook_routing import jobs, outcome, print_now

    async with rig_with_web(_tape_backend) as rig_:
        tower = {"kind": "kept_style", "style": "tower"}
        await set_rules(INBOX, [([], outcome(print_now("tape-1", layout=tower)))])
        resp = await rig_.send(body(), t=now_t(), delivery="d-print-style")
        assert resp.status_code == 202, resp.text
        (job,) = await jobs()
    assert job.payload["content_type"] == "kept_label"
    assert job.payload["label_data"]["kept"]["style"] == "tower"


# -- the inbox ---------------------------------------------------------------------------------


def _facts_json(**changes: Any) -> dict[str, Any]:
    return json.loads(facts(**changes).model_dump_json())


async def _seed_kept_line(layout: dict[str, Any], **changes: Any) -> UUID:
    return await seed_line(
        "Cordless drill",
        source_app="kept",
        item_ref=CODE,
        layout=layout,
        extra={"kept": _facts_json(**changes), "qr_payload": ADDRESS},
    )


async def _tape(rig_: Rig, *, tape_mm: int = 12, media_raw: str | None = None) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        s.add(
            PrinterStatusCache(
                printer_id=rig_.printer.id,
                parsed={"online": True, "loaded_tape_mm": tape_mm, "media_raw": media_raw},
            )
        )
        await s.commit()


async def test_a_kept_style_line_prints_refreshes_and_previews(rig: Rig) -> None:
    hub = rig.hub
    await _tape(rig)
    reader = await hub.make_key("print")
    slug = rig.printer.slug
    seeded = await _seed_kept_line(TOWER)
    preview = await hub.client.post(
        "/api/v1/inbox/preview",
        json={"item_id": str(seeded), "printer_key": slug},
        headers=reader,
    )
    assert preview.status_code == 200, preview.text
    assert _png_size(preview)[0] > 0
    on_tape = json.loads(preview.headers["x-labelyard-variant"])
    assert (on_tape["style"], on_tape["fallback_from"]) == ("kept", "tower")  # no Tower on 12 mm
    # The size of the picture, at the 180 dpi of P-touch tape (327 x 70 dots for this item).
    assert _png_size(preview) == (327, 70)
    assert (on_tape["width_mm"], on_tape["height_mm"]) == (46.1, 9.9)

    # A refresh with a changed candidate draws the line's layout, not a generic one.
    from app.schemas.label_data import LabelData

    posted = await hub.post([item("1", layout=TOWER)], reader)
    assert posted.status_code == 200, posted.text
    (parked,) = [UUID(r["item_id"]) for r in posted.json()["results"]]
    hub.plugin.behaviour = lambda ident: LabelData(
        source_app=FAKE_APP,
        title="New",
        primary_id="Cordless drill",
        qr_payload=ADDRESS,
        kept=facts(name="Cordless drill 2"),
    )
    started = await hub.client.post("/api/v1/inbox/refresh", json={}, headers=reader)
    assert started.status_code == 200, started.text
    rid = started.json()["refresh_id"]
    drawn = await hub.client.get(
        f"/api/v1/inbox/refresh/{rid}/items/{parked}/render?side=after&printer={slug}",
        headers=reader,
    )
    assert drawn.status_code == 200, drawn.text
    assert json.loads(drawn.headers["x-labelyard-variant"])["fallback_from"] == "tower"

    # Printing: the queue gets a Kept label that carries the layout's style.
    printed = await rig.print([(seeded, 1)])
    assert printed.status_code == 202, printed.text
    (job,) = rig.jobs[:1]
    assert job.payload["content_type"] == "kept_label"
    assert job.payload["label_data"]["kept"]["style"] == "tower"
    assert await _by_id(seeded) is None


async def test_the_preview_names_the_variant_the_available_directions_and_the_hidden_flag(
    rig: Rig,
) -> None:
    hub = rig.hub
    await _tape(rig, tape_mm=62, media_raw="62mm x 100mm")  # a die-cut roll
    reader = await hub.make_key("read")
    seeded = await _seed_kept_line({"kind": "kept_style", "style": "name_first"})
    preview = await hub.client.post(
        "/api/v1/inbox/preview",
        json={"item_id": str(seeded), "printer_key": rig.printer.slug},
        headers=reader,
    )
    assert preview.status_code == 200, preview.text
    variant = json.loads(preview.headers["x-labelyard-variant"])
    directions = json.loads(preview.headers["x-labelyard-directions"])
    assert variant["style"] == "headline" and variant["id"]  # Name first stands in as Headline
    assert variant["fallback_from"] == "name_first"
    assert variant["short_code_qr"] is False
    assert directions["hidden"] is True
    assert directions["across"] == {"available": True, "reason": None}
    assert directions["along"] == {"available": False, "reason": "ql62_across_only"}
    checked = await hub.client.post(
        "/api/v1/inbox/check",
        json={"items": [{"id": str(seeded), "version": 1}], "printer_key": rig.printer.slug},
        headers=reader,
    )
    (result,) = checked.json()["results"]
    assert result["ok"] is True
    assert result["variant"]["fallback_from"] == "name_first"
    assert result["directions"]["hidden"] is True


async def test_a_stored_direction_the_medium_cannot_print_prints_the_other_and_says_so(
    rig: Rig,
) -> None:
    hub = rig.hub
    await _tape(rig, tape_mm=12)
    reader = await hub.make_key("read")
    seeded = await _seed_kept_line({**KEPT_LAYOUT, "orientation": "across"})
    checked = await hub.client.post(
        "/api/v1/inbox/check",
        json={"items": [{"id": str(seeded), "version": 1}], "printer_key": rig.printer.slug},
        headers=reader,
    )
    (result,) = checked.json()["results"]
    assert result["ok"] is True, result
    assert result["variant"]["direction"] == "along"
    assert result["variant"]["direction_note"] == "tape_too_narrow_for_across"
    assert result["directions"]["across"] == {
        "available": False,
        "reason": "tape_too_narrow_for_across",
    }
    assert result["directions"]["hidden"] is False


async def test_a_kept_style_line_without_facts_prints_its_generic_label(rig: Rig) -> None:
    await _tape(rig)
    legacy = await seed_line(
        "Fresh thing",
        source_app="kept",
        item_ref="3FHT9Z",
        layout=TOWER,
        extra={"secondary": ["Kept 3FH-T9Z"], "qr_payload": ADDRESS},
    )
    printed = await rig.print([(legacy, 1)])
    assert printed.status_code == 202, printed.text
    (job,) = rig.jobs[:1]
    assert job.payload["content_type"] in ("qr_two_lines", "qr_three_lines")


async def test_an_rc2_refreshable_line_prints_the_kept_variant_under_fresh_with_fallback(
    rig: Rig,
) -> None:
    """A line parked before styles (no Kept facts in the snapshot) is looked up again and drawn."""
    from app.schemas.label_data import LabelData

    await _tape(rig)
    rig.hub.plugin.behaviour = lambda ident: LabelData(
        source_app=FAKE_APP,
        title="Cordless drill",
        primary_id="Cordless drill",
        qr_payload=ADDRESS,
        kept=facts(),
    )
    rc2 = await seed_line(
        "Cordless drill",
        source_app=FAKE_APP,
        item_ref=CODE,
        layout=TOWER,
        refreshable=True,
        extra={"secondary": [f"Kept {CODE}"], "qr_payload": ADDRESS},
    )
    printed = await rig.print([(rc2, 1)])
    assert printed.status_code == 202, printed.text
    (job,) = rig.jobs[:1]
    assert job.payload["content_type"] == "kept_label"
    assert job.payload["label_data"]["kept"]["style"] == "tower"


async def test_under_the_snapshot_setting_an_rc2_line_shows_the_note_and_prints_generic(
    rig: Rig,
) -> None:
    """``inbox.freshness = snapshot`` never looks the item up: no Kept facts, no editor."""
    import app.db.engine as engine_module

    await _tape(rig)
    reader = await rig.hub.make_key("print")
    rc2 = await seed_line(
        "Cordless drill",
        source_app="kept",
        item_ref=CODE,
        layout=TOWER,
        refreshable=True,
        extra={"secondary": [f"Kept {CODE}"], "qr_payload": ADDRESS},
    )

    async def has_kept_facts() -> bool:
        read = await rig.hub.client.get("/api/v1/inbox", headers=reader)
        assert read.status_code == 200, read.text
        (line,) = [i for i in read.json()["items"] if i["id"] == str(rc2)]
        return bool(line["has_kept_facts"])

    assert await has_kept_facts() is True  # the default looks it up again: editor shown
    async with engine_module.async_session() as s:
        await rig.hub.app.state.settings_store.set_many(s, {"inbox.freshness": "snapshot"})
    assert await has_kept_facts() is False  # the note, no editor
    printed = await rig.print([(rc2, 1)])
    assert printed.status_code == 202, printed.text
    (job,) = rig.jobs[:1]
    assert job.payload["content_type"] in ("qr_two_lines", "qr_three_lines")


async def test_a_line_with_a_stored_generic_layout_still_prints_as_stored(rig: Rig) -> None:
    await _tape(rig)
    stored = await _seed_kept_line({"kind": "content_type", "content_type": "qr_two_lines"})
    printed = await rig.print([(stored, 1)])
    assert printed.status_code == 202, printed.text
    (job,) = rig.jobs[:1]
    assert job.payload["content_type"] == "qr_two_lines"


async def test_the_kept_default_without_a_layout_saves_back_unchanged(inbox_hub: Hub) -> None:
    """The rules read gives the preset default with no layout; the editor sends it back (I2)."""
    headers = await inbox_hub.make_key("admin")
    kept = await _kept_read(inbox_hub, headers)
    assert kept["default"]["layout"] is None
    saved = await inbox_hub.client.put(
        f"{BASE}/kept/default",
        json={"version": kept["version"], "decision": kept["default"]},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["default"]["layout"] is None
    grocy = await inbox_hub.client.put(
        f"{BASE}/grocy/default",
        json={"version": 0, "decision": decision(layout=None)},
        headers=headers,
    )
    assert grocy.status_code == 422, grocy.text  # a generic source still needs a layout
