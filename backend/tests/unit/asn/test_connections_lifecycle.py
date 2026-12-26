# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The holder of the Paperless clients (1.9.0 P4, #151, spec 10.7): one client per connection,
its whole life: build, publish, retire. Every host, token and number is invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import app.models  # noqa: F401  (registers every table)
import httpx
import pytest
import pytest_asyncio
import respx
from app.asn.connections import DEFAULT_ID, PaperlessConnections
from app.asn.errors import AsnApiError
from app.config import get_settings
from app.db.engine import _apply_pragmas
from app.integrations.paperless.client import PaperlessClient, PaperlessUnavailableError
from app.schemas.asn import ConnectionCreate, ConnectionPatch
from app.security.secret_box import SecretBox
from app.services.errors import IntegrationNotConfiguredError
from app.settings_store import SecretRequiredForNewUrlError, SettingsStore
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from tests.helpers.bounds import HANG_BOUND_S

KEY = b"test-secret-key-0123456789abcdef"
URL = "integrations.paperless.url"
TOKEN = "integrations.paperless.token"
TIMEOUT = "integrations.paperless.timeout"
HOST_A = "https://paperless-a.example.invalid"
HOST_B = "https://paperless-b.example.invalid"
HOST_C = "https://paperless-c.example.invalid"


@pytest.fixture(autouse=True)
def _fresh_settings() -> Any:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def factory(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'lifecycle.db'}",
        connect_args={"check_same_thread": False},
    )
    event.listen(engine.sync_engine, "connect", _apply_pragmas)
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@dataclass
class Rig:
    store: SettingsStore
    holder: PaperlessConnections
    factory: async_sessionmaker[AsyncSession]
    built: list[PaperlessClient] = field(default_factory=list)

    async def save(self, values: dict[str, Any]) -> None:
        async with self.factory() as session:
            await self.store.set_many(session, values)

    async def create(self, slug: str, url: str, token: str, **extra: Any) -> None:
        async with self.factory() as session:
            await self.holder.create(
                session,
                ConnectionCreate(slug=slug, name=slug.title(), url=url, token=token, **extra),
                actor="test",
            )

    async def patch(self, slug: str, **fields: Any) -> None:
        async with self.factory() as session:
            await self.holder.update(session, slug, ConnectionPatch(**fields), actor="test")

    async def delete(self, slug: str) -> None:
        async with self.factory() as session:
            await self.holder.delete(session, slug, actor="test")


@pytest_asyncio.fixture
async def rig(factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[Rig]:
    store = SettingsStore(SecretBox(KEY))
    built: list[PaperlessClient] = []

    def make(url: str, token: str, timeout: float) -> PaperlessClient:
        client = PaperlessClient(url, token, timeout)
        built.append(client)
        return client

    holder = PaperlessConnections(store, SecretBox(KEY), client_factory=make)
    async with factory() as session:
        await holder.load(session)
    running = Rig(store, holder, factory, built)
    yield running
    await holder.aclose()


def fake_host(router: respx.MockRouter, host: str, token: str, asns: list[int]) -> list[str]:
    """A Paperless that answers the documents list for ``token`` only; returns the tokens seen."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization", ""))
        if request.headers.get("authorization") != f"Token {token}":
            return httpx.Response(401)
        rest = list(asns)
        return httpx.Response(
            200,
            json={
                "count": len(rest),
                "next": None,
                "previous": None,
                "results": [{"archive_serial_number": a} for a in rest],
            },
        )

    router.route(host=host.removeprefix("https://")).mock(side_effect=handler)
    return seen


def _reads(route: respx.Route) -> int:
    """The reads of the assigned numbers a route saw (a probe asks for ``fields=id`` only)."""
    return sum("ordering" in call.request.url.params for call in route.calls)


async def _drained(client: PaperlessClient) -> None:
    for _ in range(50):
        if client._slot.client.is_closed:
            return
        await asyncio.sleep(0.01)


# ------------------------------------------------------------------------------- one client each
async def test_each_connection_gets_its_own_client_with_its_own_token(rig: Rig) -> None:
    await rig.save({URL: HOST_A, TOKEN: "token-of-default-aaaa"})
    await rig.create("beta", HOST_B, "token-of-beta-bbbb")
    await rig.create("gamma", HOST_C, "token-of-gamma-cccc")
    with respx.mock() as router:
        seen_a = fake_host(router, HOST_A, "token-of-default-aaaa", [5])
        seen_b = fake_host(router, HOST_B, "token-of-beta-bbbb", [6])
        seen_c = fake_host(router, HOST_C, "token-of-gamma-cccc", [7])
        got = {
            slug: await rig.holder.client(slug).taken_among([5, 6, 7])
            for slug in (DEFAULT_ID, "beta", "gamma")
        }
    assert got == {DEFAULT_ID: {5}, "beta": {6}, "gamma": {7}}
    assert set(seen_a) == {"Token token-of-default-aaaa"}
    assert set(seen_b) == {"Token token-of-beta-bbbb"}
    assert set(seen_c) == {"Token token-of-gamma-cccc"}
    assert len({id(rig.holder.client(s)) for s in (DEFAULT_ID, "beta", "gamma")}) == 3


async def test_the_client_is_the_one_holder_returns_each_time(rig: Rig) -> None:
    await rig.create("beta", HOST_B, "token-of-beta-bbbb")
    assert rig.holder.client("beta") is rig.holder.client("beta")


async def test_an_unknown_connection_has_no_client(rig: Rig) -> None:
    with pytest.raises(AsnApiError) as caught:
        rig.holder.client("nothing")
    assert caught.value.code == "paperless_connection_not_found"


async def test_the_default_connection_without_settings_is_not_configured(rig: Rig) -> None:
    with pytest.raises(IntegrationNotConfiguredError):
        rig.holder.client(DEFAULT_ID)


# ------------------------------------------------------------------------- the settings follow
@pytest.mark.parametrize("changed", ["url", "token", "timeout"])
async def test_a_settings_change_invalidates_the_default_client(rig: Rig, changed: str) -> None:
    await rig.save({URL: HOST_A, TOKEN: "token-one-aaaaaaaa", TIMEOUT: 5.0})
    first = rig.holder.client(DEFAULT_ID)
    updates: dict[str, dict[str, Any]] = {
        # a token is bound to its address: a new address needs it typed again
        "url": {URL: HOST_B, TOKEN: "token-one-aaaaaaaa"},
        "token": {TOKEN: "token-two-bbbbbbbb"},
        "timeout": {TIMEOUT: 9.0},
    }
    update = updates[changed]
    await rig.save(update)
    second = rig.holder.client(DEFAULT_ID)
    assert second is not first
    await _drained(first)
    assert first._slot.client.is_closed
    assert not second._slot.client.is_closed
    expected_base = HOST_B if changed == "url" else HOST_A
    assert second._base == expected_base
    assert second._timeout == (9.0 if changed == "timeout" else 5.0)
    expected_token = "token-two-bbbbbbbb" if changed == "token" else "token-one-aaaaaaaa"
    assert second._token == expected_token


async def test_an_address_change_without_the_token_is_refused_and_keeps_the_client(
    rig: Rig,
) -> None:
    await rig.save({URL: HOST_A, TOKEN: "token-one-aaaaaaaa"})
    first = rig.holder.client(DEFAULT_ID)
    with pytest.raises(SecretRequiredForNewUrlError):  # the store binds the token to its address
        await rig.save({URL: HOST_B})
    await asyncio.sleep(0.05)
    assert rig.holder.client(DEFAULT_ID) is first
    assert not first._slot.client.is_closed


async def test_an_unrelated_setting_keeps_the_default_client(rig: Rig) -> None:
    await rig.save({URL: HOST_A, TOKEN: "token-one-aaaaaaaa"})
    first = rig.holder.client(DEFAULT_ID)
    await rig.save({"integrations.paperless.asn_prefix": "DOC", "general.time_zone": "UTC"})
    await asyncio.sleep(0.05)
    assert rig.holder.client(DEFAULT_ID) is first
    assert not first._slot.client.is_closed


async def test_the_default_prefix_and_stale_days_read_the_settings(rig: Rig) -> None:
    await rig.save(
        {"integrations.paperless.asn_prefix": "DOC", "integrations.paperless.asn_stale_days": 90}
    )
    assert rig.holder.prefix(DEFAULT_ID) == "DOC"
    assert rig.holder.stale_days(DEFAULT_ID) == 90


# ------------------------------------------------------------------- the life of a retired client
async def test_an_invalidated_client_finishes_its_request_in_flight_then_closes(
    rig: Rig,
) -> None:
    await rig.save({URL: HOST_A, TOKEN: "token-one-aaaaaaaa"})
    release = asyncio.Event()
    started = asyncio.Event()

    async def slow(request: httpx.Request) -> httpx.Response:
        started.set()
        await release.wait()
        return httpx.Response(
            200,
            json={
                "count": 1,
                "next": None,
                "previous": None,
                "results": [{"archive_serial_number": 5}],
            },
        )

    with respx.mock() as router:
        router.route(host="paperless-a.example.invalid").mock(side_effect=slow)
        old = rig.holder.client(DEFAULT_ID)
        request = asyncio.create_task(old.taken_among([5]))
        await asyncio.wait_for(started.wait(), HANG_BOUND_S)
        await rig.save({TOKEN: "token-two-bbbbbbbb"})  # swaps the client while the request runs
        await asyncio.sleep(0.05)
        assert rig.holder.client(DEFAULT_ID) is not old
        assert not old._slot.client.is_closed  # the request is still using it
        release.set()
        assert await request == {5}
        await _drained(old)
    assert old._slot.client.is_closed


async def test_deleting_a_connection_closes_its_client(rig: Rig) -> None:
    await rig.create("beta", HOST_B, "token-of-beta-bbbb")
    client = rig.holder.client("beta")
    await rig.delete("beta")
    assert client._slot.client.is_closed
    with pytest.raises(AsnApiError):
        rig.holder.client("beta")


async def test_editing_a_connection_closes_the_old_client_and_builds_a_new_one(rig: Rig) -> None:
    await rig.create("beta", HOST_B, "token-of-beta-bbbb")
    old = rig.holder.client("beta")
    await rig.patch("beta", timeout=9.0)  # a rename keeps the client (test_connections_state)
    new = rig.holder.client("beta")
    assert new is not old
    assert old._slot.client.is_closed
    assert not new._slot.client.is_closed


async def test_editing_a_connection_invalidates_its_client_cache(rig: Rig) -> None:
    await rig.create("beta", HOST_B, "token-of-beta-bbbb")
    with respx.mock() as router:
        fake_host(router, HOST_B, "token-of-beta-bbbb", [5, 6])
        route = router.routes[0]
        await rig.holder.client("beta").assigned_asns()
        await rig.holder.client("beta").assigned_asns()
        assert _reads(route) == 1  # the second read came from the 30 s cache
        await rig.patch("beta", timeout=9.0)
        await rig.holder.client("beta").assigned_asns()
        assert _reads(route) == 2  # the new client has no cache


async def test_the_assigned_set_cache_goes_with_the_invalidated_client(rig: Rig) -> None:
    await rig.save({URL: HOST_A, TOKEN: "token-one-aaaaaaaa"})
    with respx.mock() as router:
        fake_host(router, HOST_A, "token-one-aaaaaaaa", [5])
        route = router.routes[0]
        old = rig.holder.client(DEFAULT_ID)
        await old.assigned_asns()
        assert old._cached
        await rig.save({TIMEOUT: 8.0})
        new = rig.holder.client(DEFAULT_ID)
        assert not new._cached
        await new.assigned_asns()
        assert _reads(route) == 2


class _Recording(PaperlessClient):
    log: list[tuple[str, int, int]]
    holder: PaperlessConnections
    number: int

    async def aclose(self) -> None:
        # What a caller sees at the moment the old client is retired: the published one.
        published = self.holder.client("beta")
        self.log.append(("retire", self.number, getattr(published, "number", -1)))
        await super().aclose()


async def test_swapping_a_client_builds_publishes_then_retires_the_old_one(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    store = SettingsStore(SecretBox(KEY))
    log: list[tuple[str, int, int]] = []
    counter = {"n": 0}
    holder: PaperlessConnections

    def make(url: str, token: str, timeout: float) -> PaperlessClient:
        counter["n"] += 1
        client = _Recording(url, token, timeout)
        client.log, client.holder, client.number = log, holder, counter["n"]
        log.append(("build", counter["n"], 0))
        return client

    holder = PaperlessConnections(store, SecretBox(KEY), client_factory=make)
    rig = Rig(store, holder, factory)
    await rig.create("beta", HOST_B, "token-of-beta-bbbb")
    log.clear()
    old = holder.client("beta")
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow(request: httpx.Request) -> httpx.Response:
        if "ordering" in request.url.params:  # the read of the numbers is slow, a probe is not
            started.set()
            await release.wait()
        return httpx.Response(200, json={"count": 0, "next": None, "previous": None, "results": []})

    with respx.mock(assert_all_called=False) as router:
        router.route(host="paperless-b.example.invalid").mock(side_effect=slow)
        reader = asyncio.create_task(old.assigned_asns())  # a read of the numbers is running
        await asyncio.wait_for(started.wait(), HANG_BOUND_S)
        await rig.patch("beta", timeout=9.0)
        release.set()
        with pytest.raises(PaperlessUnavailableError):  # aclose ends the read of the old client
            await reader
    # build of the new client first, then the old one retires while the new one is published
    assert log[0] == ("build", 2, 0)
    assert log[1] == ("retire", 1, 2)
    await holder.aclose()


# --------------------------------------------------------------------------------- the shutdown
async def test_shutdown_closes_every_client(rig: Rig) -> None:
    await rig.save({URL: HOST_A, TOKEN: "token-one-aaaaaaaa"})
    await rig.create("beta", HOST_B, "token-of-beta-bbbb")
    clients = [rig.holder.client(DEFAULT_ID), rig.holder.client("beta")]
    await rig.holder.aclose()
    assert all(c._slot.client.is_closed for c in clients)
    await rig.holder.aclose()  # safe twice


async def test_a_call_after_shutdown_is_unavailable_not_a_runtime_error(rig: Rig) -> None:
    await rig.create("beta", HOST_B, "token-of-beta-bbbb")
    client = rig.holder.client("beta")
    await rig.holder.aclose()
    with pytest.raises(PaperlessUnavailableError):
        await client.taken_among([5])
    with pytest.raises(PaperlessUnavailableError):
        await client.assigned_asns()
    with pytest.raises(PaperlessUnavailableError):
        rig.holder.client("beta")


async def test_a_settings_change_after_shutdown_builds_no_client(rig: Rig) -> None:
    await rig.save({URL: HOST_A, TOKEN: "token-one-aaaaaaaa"})
    await rig.holder.aclose()
    before = len(rig.built)
    await rig.save({TIMEOUT: 8.0})
    assert len(rig.built) == before
