# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The rig of the ASN job tests (1.9.0 P4, #151, Task 28).

The real app, lifespan, print queue and fake IPP page printer of the sheet print tests, a fake
Paperless that holds a set of numbers (it answers the list calls of the read client, the barcode
prefix and ``next_asn``), the connection ``archive`` with one series, and the keys. Every host,
token, number and code is invented.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
import pytest
import respx
from app.sheets import type_service as ts
from app.sheets.geometry import Geometry

from tests.integration.api.asn_support import (
    CANARY,
    HOST_B,
    Archive,
    make_connection,
    make_series,
    serve,
)
from tests.integration.api.test_sheet_print_api import Rig, running
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

PREVIEW = "/api/v1/asn/preview"
JOBS = "/api/v1/asn/jobs"
KEY = "acme-t1"  # the 48 cell type of the print tests
L4731 = "avery-l4731rev"  # the 189 cell type of the ASN size (25.4 x 10 mm)
L4731_GEOMETRY = Geometry(
    "A4", 21000, 29700, 2540, 1000, 7, 27, 2790, 1000, 1350, 860, 150, "rectangle"
)
NO_QR = "no-qr-sheet"  # the same geometry with QR codes switched off on the type
LOW, HIGH = 20001, 20100


def code_of(response: httpx.Response) -> str:
    return str(response.json()["detail"]["error_code"])


@dataclass
class JobArchive(Archive):
    """A Paperless that also answers the barcode prefix and the instance's own next number."""

    prefix: str | None = "ASN"
    all_requests: list[httpx.Request] = field(default_factory=list)

    async def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/config/":
            self.requests.append(request)
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 1,
                        "barcode_asn_prefix": self.prefix,
                        "externally_configured_variables": [],
                    }
                ],
            )
        if path == "/api/documents/next_asn/":
            self.requests.append(request)
            return httpx.Response(200, json=max(self.numbers, default=0) + 1)
        return await super().handler(request)

    def list_params(self) -> list[dict[str, str]]:
        return [dict(r.url.params) for r in self.lists()]


async def _types() -> None:
    async with _factory()() as s:
        await ts.create_type(
            s,
            ts.TypeFields(L4731, "Q4731", "Acme", ["Q4731-25"], None, True),
            L4731_GEOMETRY,
            actor="t",
        )
        await ts.create_type(
            s,
            ts.TypeFields(NO_QR, "N4731", "Acme", ["N4731-25"], None, False),
            L4731_GEOMETRY,
            actor="t",
        )


@dataclass
class JobRig:
    rig: Rig
    admin: dict[str, str]
    archive: JobArchive
    series_id: str
    router: respx.MockRouter

    @property
    def client(self) -> httpx.AsyncClient:
        return self.rig.client

    def body(self, **over: Any) -> dict[str, Any]:
        base: dict[str, Any] = {
            "connection": "archive",
            "series": self.series_id,
            "sheet_type": KEY,
            "printer_id": str(self.rig.printer_id),
            "mode": "new",
            "count": 3,
            "number_mode": "fill_gaps",
        }
        base.update(over)
        return {k: v for k, v in base.items() if v is not None}

    async def preview(self, **over: Any) -> httpx.Response:
        return await self.client.post(PREVIEW, json=self.body(**over), headers=self.rig.key)

    async def job(self, previewed: Any, **over: Any) -> httpx.Response:
        return await self.client.post(
            JOBS, json={**self.body(**over), "previewed": previewed}, headers=self.rig.key
        )

    async def preview_numbers(self, **over: Any) -> list[int]:
        response = await self.preview(**over)
        assert response.status_code == 200, response.text
        return list(response.json()["numbers"])

    async def new_series(self, **over: Any) -> str:
        """Another series on the connection (a range of its own)."""
        made = await make_series(self.rig, self.admin, "archive", **over)  # type: ignore[arg-type]
        return str(made["id"])


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


@asynccontextmanager
async def job_rig(
    router: respx.MockRouter,
    *,
    numbers: set[int] | None = None,
    range_from: int = LOW,
    range_to: int = HIGH,
    marker: str = "GEM",
    padding: int = 5,
    seeds: Callable[[], Awaitable[None]] | None = None,
) -> AsyncIterator[JobRig]:
    async def seed() -> None:
        await _types()
        if seeds is not None:
            await seeds()

    async with running(seeds=seed) as rig:
        admin = {"X-Label-Hub-Key": await _insert_key(["admin"])}
        archive = JobArchive(numbers=set(numbers or ()))
        serve(router, HOST_B, archive)
        await make_connection(rig, admin, "archive", HOST_B)  # type: ignore[arg-type]
        series = await make_series(
            rig,  # type: ignore[arg-type]
            admin,
            "archive",
            marker=marker,
            range_from=range_from,
            range_to=range_to,
            padding=padding,
        )
        yield JobRig(rig, admin, archive, str(series["id"]), router)


def uuid_of(value: str) -> UUID:
    return UUID(value)


__all__ = ["CANARY", "JOBS", "KEY", "L4731", "NO_QR", "PREVIEW", "JobRig", "code_of", "job_rig"]
