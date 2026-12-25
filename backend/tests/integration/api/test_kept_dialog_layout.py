# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The print dialog of a Kept item chooses a style and a direction (1.9.0 P5b, #551).

A lookup-based print or preview has no stored line to carry a layout, so the request carries it
as ``kept_layout``: the same ``kept_style`` shape a line stores. The layout wins over the facts
(the kind's style and direction), as on every other print path.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from app.config import get_settings
from app.integrations import links
from app.integrations.kept.label import build_kept_facts
from app.printer_backends.snmp_helper import PreflightStatus
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import KeptLayout, LabelData
from app.schemas.label_layout import LabelOrientation
from app.schemas.print_request import PrintLookupRequest, PrintRequest
from app.services.layout_engine import LayoutEngine
from app.services.print_service import PrintService
from app.settings_store.registry import SETTINGS

from tests.helpers.fake_kept import BOX_CODE
from tests.helpers.web_url_hub import Hub, h, hub

pytestmark = pytest.mark.asyncio

__all__ = ["hub"]


async def _preview(hub: Hub, kept_layout: dict[str, Any] | None, *, tape_mm: int = 62):
    # A short address: the compact label's QR holds 42 bytes, the harness's own address more.
    hub.monkeypatch.setenv("LABELYARD_KEPT_WEB_URL", "https://k.example.invalid/")
    get_settings.cache_clear()
    body: dict[str, Any] = {
        "content_type": "kept_label",
        "tape_mm": tape_mm,
        "data": {},
        "item": {"app": "kept", "id": BOX_CODE},
    }
    if kept_layout is not None:
        body["kept_layout"] = kept_layout
    async with hub.running() as (client, keys):
        return await client.post("/api/v1/render/preview", json=body, headers=h(keys.admin))


def _variant(r: Any) -> dict[str, Any]:
    return json.loads(r.headers["x-labelyard-variant"])


async def test_the_preview_of_an_item_draws_the_style_the_dialog_chose(hub: Hub) -> None:
    default = await _preview(hub, None)
    chosen = await _preview(hub, {"kind": "kept_style", "style": "tower"})
    assert default.status_code == 200, default.text
    assert chosen.status_code == 200, chosen.text
    assert _variant(default)["style"] == "kept"  # the kind's style on a fresh install
    assert _variant(chosen)["style"] == "tower"
    assert chosen.content != default.content


async def test_the_preview_of_an_item_draws_the_direction_the_dialog_chose(hub: Hub) -> None:
    along = await _preview(hub, {"kind": "kept_style", "style": "kept", "orientation": "along"})
    across = await _preview(hub, {"kind": "kept_style", "style": "kept", "orientation": "across"})
    # The hub's printer holds a 62 mm roll: a Kept label prints across only there.
    assert _variant(along)["direction"] == "across"
    assert _variant(along)["direction_note"] == "ql62_across_only"
    assert _variant(across)["direction"] == "across"
    assert _variant(across)["id"] != _variant(along)["id"]  # stacked, against the automatic form


async def test_the_preview_takes_classic_with_its_content_type(hub: Hub) -> None:
    r = await _preview(
        hub,
        {
            "kind": "kept_style",
            "style": "classic",
            "classic": {"content_type": "qr_two_lines", "layout_preset": "compact"},
        },
    )
    assert r.status_code == 200, r.text
    assert _variant(r)["style"] == "classic"


@pytest.mark.parametrize(
    "layout",
    [
        {"kind": "kept_style", "style": "sparkle"},
        {"kind": "kept_style", "style": "tower", "orientation": "sideways"},
        {"kind": "kept_style", "style": "tower", "classic": {"content_type": "qr_only"}},
        {"kind": "content_type", "content_type": "qr_only"},
    ],
)
async def test_a_layout_this_version_does_not_know_is_refused_422(
    hub: Hub, layout: dict[str, Any]
) -> None:
    r = await _preview(hub, layout)
    assert r.status_code == 422, r.text


class _Settings:
    """The registry's defaults, and a web address for Kept."""

    def get(self, key: str) -> Any:
        if key == "integrations.kept.web_url":
            return "https://k.example.invalid/"
        if key == "integrations.kept.url":
            return "https://kept.example.invalid"
        return SETTINGS[key].default if key in SETTINGS else ""


@pytest.fixture
def bound() -> Iterator[None]:
    previous = links.bind_settings(_Settings())
    yield
    links.bind_settings(previous)


def _service() -> PrintService:
    backend = AsyncMock()
    backend.half_cut_supported = False
    backend.preflight_check = AsyncMock(
        return_value=PreflightStatus(hr_printer_status="idle", loaded_tape_mm=62, error_flags=[])
    )
    return PrintService(
        printer_id=UUID("bbbbbbbb-0000-0000-0000-000000000005"),
        backend=backend,
        queue=MagicMock(),
        store=MagicMock(),
        engine=MagicMock(wraps=LayoutEngine()),
    )


def _looked_up() -> LabelData:
    kept = build_kept_facts(
        "container",
        name="Box",
        brand=None,
        model=None,
        place_path=["Garage"],
        code=BOX_CODE,
        style=KeptStyle.KEPT,
        orientation=None,
    )
    return LabelData(
        source_app="kept",
        primary_id="Box",
        title="Box",
        qr_payload="https://kept.example.invalid/l/7KQ4MZ",
        kept=kept,
    )


async def test_a_print_by_lookup_carries_the_chosen_style_and_direction(bound: None) -> None:
    svc = _service()
    svc._lookup_service = MagicMock(lookup=AsyncMock(return_value=_looked_up()))
    request = PrintRequest(
        content_type=ContentType.KEPT_LABEL,
        lookup=PrintLookupRequest(app="kept", identifier=BOX_CODE),
        kept_layout=KeptLayout(style=KeptStyle.TOWER, orientation="across"),
    )
    label = await svc._resolve_label_data(request, tape_mm=62)
    assert label.kept is not None
    assert (label.kept.style, label.kept.orientation) == (
        KeptStyle.TOWER,
        LabelOrientation.ACROSS,
    )


async def test_a_print_by_lookup_without_a_layout_keeps_the_kinds_look(bound: None) -> None:
    svc = _service()
    svc._lookup_service = MagicMock(lookup=AsyncMock(return_value=_looked_up()))
    request = PrintRequest(
        content_type=ContentType.KEPT_LABEL,
        lookup=PrintLookupRequest(app="kept", identifier=BOX_CODE),
    )
    label = await svc._resolve_label_data(request, tape_mm=62)
    assert label.kept is not None
    assert label.kept.style is KeptStyle.KEPT


async def test_a_layout_without_an_orientation_keeps_the_kinds_direction() -> None:
    assert KeptLayout(style=KeptStyle.TOWER).model_dump(mode="json", exclude_none=True) == {
        "kind": "kept_style",
        "style": "tower",
    }


# The eight looks the 1.9.0 P5b review compared: every style, both explicit directions, Classic
# with two content types and presets. The direction is always written out, so the kind's own
# default (a setting) cannot differ between the two doors.
_MATRIX: list[dict[str, Any]] = [
    {"kind": "kept_style", "style": "kept", "orientation": "auto"},
    {"kind": "kept_style", "style": "tower", "orientation": "across"},
    {"kind": "kept_style", "style": "name_first", "orientation": "along"},
    {"kind": "kept_style", "style": "name_first", "orientation": "across"},
    {"kind": "kept_style", "style": "headline", "orientation": "auto"},
    {"kind": "kept_style", "style": "kind_bar", "orientation": "across"},
    {
        "kind": "kept_style",
        "style": "classic",
        "orientation": "auto",
        "classic": {"content_type": "qr_two_lines", "layout_preset": "compact"},
    },
    {
        "kind": "kept_style",
        "style": "classic",
        "orientation": "along",
        "classic": {"content_type": "qr_three_lines", "layout_preset": "standard"},
    },
]


def _print_service(tape_mm: int, queued: list[Any]) -> PrintService:
    """A print service on a printer with ``tape_mm`` loaded; every image it queues is kept."""
    backend = AsyncMock()
    backend.half_cut_supported = False
    backend.preflight_check = AsyncMock(
        return_value=PreflightStatus(
            hr_printer_status="idle", loaded_tape_mm=tape_mm, error_flags=[]
        )
    )

    async def _submit(_job_id: Any, _printer: Any, image: Any, **_kw: Any) -> None:
        queued.append(image)

    queue = MagicMock()
    queue.submit_with_id = AsyncMock(side_effect=_submit)
    store = MagicMock()
    store.save_queued = AsyncMock()
    return PrintService(
        printer_id=UUID("bbbbbbbb-0000-0000-0000-000000000005"),
        backend=backend,
        queue=queue,
        store=store,
        engine=LayoutEngine(),
    )


@pytest.mark.parametrize("tape_mm", [62, 12])
async def test_the_dialog_preview_is_the_label_the_print_draws(hub: Hub, tape_mm: int) -> None:
    """The picture of ``POST /render/preview`` and the image a print of the same request queues
    are the same pixels, for every look the dialog offers, on a QL 62 and a PT 12 roll.

    Both doors read the lookup of one stub, so only the layout path can make them differ."""
    import io

    from app.api.routes import print as print_routes
    from PIL import Image

    stub = MagicMock(lookup=AsyncMock(return_value=_looked_up()))
    hub.monkeypatch.setattr(print_routes, "_lookup_service", stub)
    hub.monkeypatch.setenv("LABELYARD_KEPT_WEB_URL", "https://k.example.invalid/")
    get_settings.cache_clear()
    previews: list[Image.Image] = []
    async with hub.running() as (client, keys):
        for layout in _MATRIX:
            r = await client.post(
                "/api/v1/render/preview",
                json={
                    "content_type": "kept_label",
                    "tape_mm": tape_mm,
                    "data": {},
                    "item": {"app": "kept", "id": BOX_CODE},
                    "kept_layout": layout,
                },
                headers=h(keys.admin),
            )
            assert r.status_code == 200, (layout, r.text)
            previews.append(Image.open(io.BytesIO(r.content)))

    previous = links.bind_settings(_Settings())
    try:
        for layout, preview in zip(_MATRIX, previews, strict=True):
            queued: list[Any] = []
            svc = _print_service(tape_mm, queued)
            svc._lookup_service = stub
            await svc.submit_print_job(
                PrintRequest(
                    content_type=ContentType.KEPT_LABEL,
                    lookup=PrintLookupRequest(app="kept", identifier=BOX_CODE),
                    kept_layout=KeptLayout.model_validate(layout),
                )
            )
            assert len(queued) == 1, layout
            printed = queued[0]
            assert printed.size == preview.size, (tape_mm, layout)
            assert printed.convert("RGB").tobytes() == preview.convert("RGB").tobytes(), (
                tape_mm,
                layout,
            )
    finally:
        links.bind_settings(previous)


# --- a tape swapped after the address check answers web_address_required (review M1) ------------


class _NoWebAddress(_Settings):
    def get(self, key: str) -> Any:
        return "" if key == "integrations.kept.web_url" else super().get(key)


def _data_request() -> PrintRequest:
    from app.schemas.print_request import RawLabelData

    facts = _looked_up().kept
    assert facts is not None
    return PrintRequest(
        content_type=ContentType.KEPT_LABEL, data=RawLabelData(kept=facts, primary_id="Box")
    )


@pytest.mark.parametrize("tape_mm", [12, 24, 62])
async def test_a_data_print_without_an_address_on_a_tape_that_needs_one_asks_for_the_address(
    tape_mm: int,
) -> None:
    """Checked on 9 mm (no address needed), printed on another tape: the answer is the one the
    check and the deferred job give, not ``content_type_data_mismatch``."""
    from app.services.errors import WebAddressRequiredError

    previous = links.bind_settings(_NoWebAddress())
    try:
        with pytest.raises(WebAddressRequiredError):
            await _service()._resolve_label_data(_data_request(), tape_mm=tape_mm)
    finally:
        links.bind_settings(previous)


async def test_a_data_print_takes_the_address_that_was_set_since() -> None:
    previous = links.bind_settings(_Settings())  # a web address now
    try:
        label = await _service()._resolve_label_data(_data_request(), tape_mm=12)
    finally:
        links.bind_settings(previous)
    assert label.qr_payload == f"https://k.example.invalid/l/{BOX_CODE}"


async def test_a_data_print_on_9_mm_needs_no_address() -> None:
    previous = links.bind_settings(_NoWebAddress())
    try:
        label = await _service()._resolve_label_data(_data_request(), tape_mm=9)
    finally:
        links.bind_settings(previous)
    assert label.qr_payload is None
