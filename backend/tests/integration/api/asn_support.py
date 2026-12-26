# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Helpers of the Paperless connection and ASN series API tests (1.9.0 P4, #151).

Every host and token is invented. ``CANARY`` is the token whose absence from any answer, log line
and error the tests assert.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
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


# -- a Paperless that holds numbers (Task 27) ---------------------------------------------------


@dataclass
class Archive:
    """A Paperless that holds ``numbers`` and answers the list calls of the read client.

    It understands what the client sends: ``__gte``, ``__lte`` and ``__gt`` on the number,
    ``ordering`` (ascending or ``-``) and ``page_size``; the answer is ``count`` of all matches
    and the first page of them. ``on_list`` is awaited before each list answer (a test holds a
    read there, or changes the hub's database in the middle of a request).
    """

    token: str = CANARY
    numbers: set[int] = field(default_factory=set)
    requests: list[httpx.Request] = field(default_factory=list)
    on_list: Callable[[httpx.Request], Awaitable[None]] | None = None
    status: int | None = None
    network_error: bool = False

    def lists(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == "/api/documents/"]

    def ranges(self) -> list[tuple[str | None, str | None]]:
        """``(gte, lte)`` of every list request: what range each one asked for."""
        return [
            (
                r.url.params.get("archive_serial_number__gte"),
                r.url.params.get("archive_serial_number__lte"),
            )
            for r in self.lists()
        ]

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.network_error:
            raise httpx.ConnectError("down")
        if request.url.path == "/api/documents/" and self.on_list is not None:
            await self.on_list(request)
        if request.headers.get("authorization") != f"Token {self.token}":
            return httpx.Response(401)
        if self.status is not None:
            return httpx.Response(self.status)
        if request.url.path == "/api/documents/next_asn/":
            return httpx.Response(200, json=max(self.numbers, default=0) + 1)
        if request.url.path != "/api/documents/":
            return httpx.Response(200, json={})
        params = request.url.params
        rows = sorted(
            n
            for n in self.numbers
            if n >= int(params.get("archive_serial_number__gte", "0"))
            and n <= int(params.get("archive_serial_number__lte", "4294967295"))
            and n > int(params.get("archive_serial_number__gt", "-1"))
        )
        if params.get("ordering", "").startswith("-"):
            rows.reverse()
        size = int(params.get("page_size", "25"))
        return httpx.Response(
            200,
            json={
                "count": len(rows),
                "next": None,
                "previous": None,
                "results": [{"archive_serial_number": n} for n in rows[:size]],
            },
        )


def serve(router: respx.MockRouter, base: str, archive: Archive) -> Archive:
    router.route(host=host_of(base)).mock(side_effect=archive.handler)
    return archive


async def configure_default(
    hub: Hub, admin: dict[str, str], base: str, token: str = CANARY
) -> None:
    """Point the connection ``default`` (the settings) at ``base``."""
    response = await hub.client.put(
        "/api/v1/settings",
        json={
            "values": {
                "integrations.paperless.url": base,
                "integrations.paperless.token": token,
            }
        },
        headers=admin,
    )
    assert response.status_code == 200, response.text


async def seed_reservation(
    connection: str,
    series_id: str | UUID,
    number: int,
    state: str = "printed",
    *,
    age: timedelta = timedelta(0),
    sheet_code: str | None = None,
    cell_no: int | None = None,
    sheet_id: UUID | None = None,
    job_id: UUID | None = None,
    released_confirmed: bool = False,
) -> None:
    """One reservation row as the ASN job and its settlement leave it, ``age`` old."""
    import app.db.engine as engine_module

    async with engine_module.async_session() as session, write_transaction(session):
        session.add(
            AsnReservation(
                connection_id=connection,
                number=number,
                series_id=UUID(str(series_id)),
                state=state,
                sheet_id=sheet_id,
                sheet_code=sheet_code,
                cell_no=cell_no,
                job_id=job_id,
                state_changed_at=datetime.now(UTC) - age,
                released_confirmed=released_confirmed,
            )
        )
        await session.commit()


async def reservation_of(connection: str, number: int) -> AsnReservation | None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as session:
        return await session.get(AsnReservation, (connection, number))


async def states_of(connection: str) -> dict[int, str]:
    """``{number: state}`` of every reservation of the connection."""
    import app.db.engine as engine_module
    from sqlalchemy import select

    async with engine_module.async_session() as session:
        rows = (
            (
                await session.execute(
                    select(AsnReservation).where(AsnReservation.connection_id == connection)  # type: ignore[arg-type]
                )
            )
            .scalars()
            .all()
        )
        return {r.number: r.state for r in rows}
