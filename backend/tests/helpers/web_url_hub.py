# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A running hub for the web address tests (#247, ADR 0033).

The app and its lifespan run against a temp database with one tape printer (a recording
``MockPrinterBackend``); the three lookup integrations are the real plugins, their upstreams are
answered by ``respx``. Addresses, names and keys are invented. The internal base addresses are
configured through the environment, as an operator would.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import app.models  # noqa: F401
import bcrypt
import httpx
import pytest
import respx
from app.config import get_settings
from app.models.api_key import ApiKey
from app.models.printer import Printer
from app.printer_backends.mock_backend import MockPrinterBackend
from app.services.backend_router import BackendRouter
from app.services.rate_limiter import _rate_limiter
from httpx import ASGITransport, AsyncClient

from tests.helpers.fake_kept import BASE as KEPT
from tests.helpers.fake_kept import TOKEN as KEPT_TOKEN
from tests.helpers.fake_kept import FakeKept
from tests.helpers.fake_snipe_locations import FakeSnipeLocations, asset, place

SNIPE = "http://snipe.internal.example.invalid"
GROCY = "http://grocy.internal.example.invalid:9283"
SPOOL = "http://spool.internal.example.invalid:7912"
INTERNAL = {"snipeit": SNIPE, "grocy": GROCY, "spoolman": SPOOL}
WEB = {
    "snipeit": "https://inventory.example.invalid/snipe",
    "grocy": "https://pantry.example.invalid",
    "spoolman": "https://spools.example.invalid/sm/",
    "kept": "https://kept-public.example.invalid/k/",
}
#: The person of the detailed asset: a canary that must not leave the hub while the switch is off.
ASSIGNEE = "Zed Canary"
DETAILED_ASSET = {
    "id": 77,
    "name": "Laptop Seven",
    "asset_tag": "D-1",
    "status_label": {"id": 4, "name": "Deployed", "status_meta": "deployed"},
    "assigned_to": {"id": 9, "name": ASSIGNEE, "username": "zcanary", "type": "user"},
}
DETAILED_PRODUCT = {
    "product": {
        "id": 7,
        "name": "Oat Flakes",
        "product_group_id": 3,
        "description": f"bought by {ASSIGNEE}",
        "userfields": {"owner": ASSIGNEE},
    },
    "location": {"id": 2, "name": "Pantry"},
    "stock_amount": 2,
    "quantity_unit_stock": {"name": "Pack", "name_plural": "Packs"},
    "product_barcodes": [{"barcode": "4001234567890", "note": ASSIGNEE}],
}
ITEM = {"snipeit": "A-1", "grocy": "7", "spoolman": "3"}
PATH = {"snipeit": "/hardware/42", "grocy": "/product/7", "spoolman": "/spool/show/3"}


def _upstream(router: respx.MockRouter) -> None:
    router.get(f"{SNIPE}/api/v1/hardware/bytag/A-1").respond(
        200, json={"id": 42, "name": "Laptop Nine", "asset_tag": "A-1"}
    )
    router.get(f"{SNIPE}/api/v1/hardware/bytag/MISSING").respond(404, json={})
    # The error text names the internal address: it must reach no answer (CWE-209).
    router.get(f"{SNIPE}/api/v1/hardware/bytag/SLOW").mock(
        side_effect=httpx.ReadTimeout(f"timed out reading {SNIPE}/api/v1/hardware/bytag/SLOW")
    )
    # Item details (1.9.0 P4 Task 8b): an asset with an assignee, and two failing upstreams.
    router.get(f"{SNIPE}/api/v1/hardware/bytag/D-1").respond(200, json=DETAILED_ASSET)
    router.get(f"{SNIPE}/api/v1/hardware/bytag/DENIED").respond(
        401, json={"messages": f"Unauthenticated at {SNIPE}"}
    )
    router.get(f"{SNIPE}/api/v1/hardware/bytag/BROKEN").respond(
        500, json={"messages": f"stack trace for {ASSIGNEE}"}
    )
    # The assets at a location (1.9.0 P4 Task 10): a shelf, one drawer and an asset in each.
    shelf, drawer = place(10, "SH-A01 - Shelf A01"), place(11, "SH-A01-D03 - Drawer 3")
    FakeSnipeLocations([shelf, drawer], [asset(1, shelf), asset(2, drawer)]).mount(SNIPE, router)
    router.get(f"{GROCY}/api/objects/products/7").respond(200, json={"id": 7, "name": "Oat Flakes"})
    # Item details (1.9.0 P4 Task 9): a product with a person in its user field and its note, a
    # product group, and failing upstreams (barcode form, as an id of letters is a barcode).
    router.get(f"{GROCY}/api/stock/products/7").respond(200, json=DETAILED_PRODUCT)
    router.get(f"{GROCY}/api/objects/product_groups/3").respond(200, json={"name": "Breakfast"})
    router.get(f"{GROCY}/api/stock/products/by-barcode/MISSING").respond(
        400, json={"error_message": "no such barcode"}
    )
    router.get(f"{GROCY}/api/stock/products/by-barcode/DENIED").respond(
        401, json={"error_message": f"Unauthenticated at {GROCY}"}
    )
    router.get(f"{GROCY}/api/stock/products/by-barcode/BROKEN").respond(
        500, json={"error_message": f"stack trace for {ASSIGNEE}"}
    )
    router.get(f"{GROCY}/api/stock/products/by-barcode/SLOW").mock(
        side_effect=httpx.ReadTimeout(f"timed out reading {GROCY}/api/stock/products/by-barcode")
    )
    router.get(f"{SPOOL}/api/v1/spool/404").respond(404, json={"message": "Spool not found"})
    router.get(f"{SPOOL}/api/v1/spool/401").respond(
        401, json={"message": f"Unauthenticated at {SPOOL}"}
    )
    router.get(f"{SPOOL}/api/v1/spool/500").respond(
        500, json={"message": f"stack trace for {ASSIGNEE}"}
    )
    router.get(f"{SPOOL}/api/v1/spool/504").mock(
        side_effect=httpx.ReadTimeout(f"timed out reading {SPOOL}/api/v1/spool/504")
    )
    router.get(f"{GROCY}/api/batteries/4").respond(
        200, json={"battery": {"name": "Smoke Alarm"}, "charge_cycles_count": 2}
    )
    router.get(f"{GROCY}/api/chores/7").respond(200, json={"chore": {"name": "Water Plants"}})
    # The listing (#243): two spools, newest first; Spoolman reports the total in a header.
    router.get(f"{SPOOL}/api/v1/spool").respond(
        200,
        json=[
            {"id": 3, "filament": {"name": "PLA", "vendor": {"name": "Acme"}}},
            {"id": 2, "filament": {"name": "PETG", "vendor": {"name": "Acme"}}},
        ],
        headers={"x-total-count": "2"},
    )
    router.get(f"{SPOOL}/api/v1/spool/3").respond(
        200,
        json={
            "id": 3,
            "filament": {"name": "PLA", "vendor": {"name": "Acme"}},
            "comment": f"belongs to {ASSIGNEE}",
            "extra": {"owner": ASSIGNEE},
        },
    )


@dataclass
class Keys:
    admin: str
    print: str
    read: str
    read_id: UUID
    print_id: UUID


@dataclass
class Hub:
    monkeypatch: pytest.MonkeyPatch
    backend: MockPrinterBackend
    printer_id: UUID
    #: The fake Kept of the running hub (set by ``running``); it records every request.
    kept: FakeKept | None = None
    #: The respx router of the running hub (set by ``running``): it records every request.
    router: respx.MockRouter | None = None

    def web(self, *apps: str) -> None:
        for name in apps:
            self.monkeypatch.setenv(f"LABELYARD_{name.upper()}_WEB_URL", WEB[name])
        get_settings.cache_clear()

    @asynccontextmanager
    async def running(self) -> AsyncIterator[tuple[AsyncClient, Keys]]:
        from app.integrations import (  # type: ignore[attr-defined]
            IntegrationRegistry,
            _discover_plugins,
        )
        from app.main import create_app

        if not IntegrationRegistry.names():
            _discover_plugins()
        app = create_app()
        inner = app._app
        keys = await _keys()
        with respx.mock(assert_all_called=False) as router:
            _upstream(router)
            self.router = router
            self.kept = FakeKept(router)
            async with (
                inner.router.lifespan_context(inner),
                AsyncClient(transport=ASGITransport(app=inner), base_url="http://t") as client,
            ):
                yield client, keys


async def _key(scopes: list[str]) -> tuple[str, UUID]:
    import app.db.engine as eng

    plaintext = f"lh_pat_{uuid4().hex}"
    hashed = bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode()
    row = ApiKey(
        name=f"web-url-{uuid4().hex[:6]}",
        key_hash=hashed,
        key_prefix=plaintext[:16],
        scopes=scopes,
        allowed_printer_ids=[],
        enabled=True,
        rate_limit_per_minute=600,
    )
    async with eng.async_session() as s:
        s.add(row)
        await s.commit()
        return plaintext, row.id


async def _keys() -> Keys:
    admin, _ = await _key(["admin"])
    printer, print_id = await _key(["print"])
    reader, read_id = await _key(["read"])
    return Keys(admin=admin, print=printer, read=reader, read_id=read_id, print_id=print_id)


def h(key: str) -> dict[str, str]:
    return {"X-Label-Hub-Key": key}


@pytest.fixture
async def hub(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Hub]:
    import app.db.engine as eng

    monkeypatch.setenv("LABELYARD_SNIPEIT_URL", SNIPE)
    monkeypatch.setenv("LABELYARD_SNIPEIT_API_KEY", "snipe-fake-token")
    monkeypatch.setenv("LABELYARD_GROCY_URL", GROCY)
    monkeypatch.setenv("LABELYARD_GROCY_API_KEY", "grocy-fake-key")
    monkeypatch.setenv("LABELYARD_SPOOLMAN_URL", SPOOL)
    monkeypatch.setenv("LABELYARD_KEPT_URL", KEPT)
    monkeypatch.setenv("LABELYARD_KEPT_TOKEN", KEPT_TOKEN)
    get_settings.cache_clear()
    _rate_limiter.clear()
    backend = MockPrinterBackend()
    monkeypatch.setattr(BackendRouter, "_build_one", staticmethod(lambda _cfg: backend))
    monkeypatch.setattr(
        "app.services.printer_runtime._resolve_model_id_from_config",
        AsyncMock(return_value="PT-P750W"),
    )

    async with eng.async_session() as s:
        printer = Printer(
            name="Tape",
            slug="tape-1",
            model="PT-P750W",
            backend="ptouch",
            connection={"host": "198.51.100.10", "port": 9100},
            enabled=True,
        )
        s.add(printer)
        await s.commit()
        printer_id = printer.id
    yield Hub(monkeypatch=monkeypatch, backend=backend, printer_id=printer_id)
    _rate_limiter.clear()
    get_settings.cache_clear()


def internal_strings() -> list[str]:
    hosts = [httpx.URL(u).host for u in INTERNAL.values()]
    return [*INTERNAL.values(), *hosts]


def assert_no_internal(where: str, body: str) -> None:
    for marker in internal_strings():
        assert marker not in body, f"{where} answers an internal address"
