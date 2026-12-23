# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Helpers of the Paperless connection and ASN series API tests (1.9.0 P4, #151).

Every host and token is invented. ``CANARY`` is the token whose absence from any answer, log line
and error the tests assert.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import httpx
import respx
from app.models.asn import AsnReservation, AsnSeries
from app.repositories.write_lock import write_transaction

from tests.integration.api.inbox_support import Hub

CONNECTIONS = "/api/v1/asn/connections"
HOST_A = "https://paperless-a.example.invalid"
HOST_B = "https://paperless-b.example.invalid"
HOST_C = "https://paperless-c.example.invalid"
CANARY = "tok-canary-" + "".join(["9f3a", "7c1e", "5b2d", "4a60"]) + "-invented"  # built at runtime
OTHER = "tok-other-" + "".join(["0a1b", "2c3d", "4e5f", "6a7b"]) + "-invented"  # built at runtime


def host_of(url: str) -> str:
    return url.removeprefix("https://")


def fake_paperless(
    router: respx.MockRouter,
    base: str,
    token: str,
    *,
    superuser: bool = True,
    listed: int = 3,
    total: int = 3,
) -> list[httpx.Request]:
    """A Paperless that knows ``token`` only; returns the requests it saw (tests read headers)."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("authorization") != f"Token {token}":
            return httpx.Response(401, json={"detail": "bad token"})
        path = request.url.path
        if path == "/api/ui_settings/":
            return httpx.Response(200, json={"user": {"is_superuser": superuser}})
        if path == "/api/statistics/":
            return httpx.Response(200, json={"documents_total": total})
        return httpx.Response(
            200,
            json={
                "count": listed,
                "next": None,
                "previous": None,
                "results": [{"id": 1}] if "id" in request.url.params.get("fields", "") else [],
            },
        )

    router.route(host=host_of(base)).mock(side_effect=handler)
    return seen


def body(
    slug: str = "archive", url: str = HOST_B, token: str = CANARY, **extra: Any
) -> dict[str, Any]:
    return {"slug": slug, "name": slug.title(), "url": url, "token": token, **extra}


async def make_connection(
    hub: Hub, admin: dict[str, str], slug: str = "archive", url: str = HOST_B, **extra: Any
) -> dict[str, Any]:
    response = await hub.client.post(CONNECTIONS, json=body(slug, url, **extra), headers=admin)
    assert response.status_code == 201, response.text
    return dict(response.json())


def series_body(**over: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "name": "Private",
        "marker": "GEM",
        "range_from": 20001,
        "range_to": 29999,
        "padding": 5,
    }
    fields.update(over)
    return fields


async def make_series(
    hub: Hub, admin: dict[str, str], connection: str = "default", **over: Any
) -> dict[str, Any]:
    response = await hub.client.post(
        f"{CONNECTIONS}/{connection}/series", json=series_body(**over), headers=admin
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def reserve(connection: str, series_id: str, number: int, state: str = "printed") -> None:
    """A reservation row as the ASN job (Task 26) writes it, through the write lock."""
    import app.db.engine as engine_module

    async with engine_module.async_session() as session, write_transaction(session):
        session.add(
            AsnReservation(
                connection_id=connection,
                number=number,
                series_id=UUID(series_id),
                state=state,
            )
        )
        await session.commit()


async def series_rows() -> list[AsnSeries]:
    import app.db.engine as engine_module
    from sqlalchemy import select

    async with engine_module.async_session() as session:
        return list((await session.execute(select(AsnSeries))).scalars())


def dumps(response: httpx.Response) -> str:
    """Everything of an answer a client could keep: status line, headers, body."""
    return json.dumps([response.status_code, dict(response.headers), response.text])
