# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The state and the protections of the Paperless connections holder (1.9.0 P4, #151, fix round 1).

One test per protection of ``app.asn.connections``: each is shown red with its line removed (see
the fix-round report). Every host, token and secret is invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import app.models  # noqa: F401  (registers every table)
import pytest
import pytest_asyncio
from app.asn.connections import DEFAULT_ID, PaperlessConnections
from app.asn.errors import AsnApiError
from app.config import get_settings
from app.db.engine import _apply_pragmas
from app.models.asn import AsnPrefixConfirmation
from app.schemas.asn import ConnectionCreate, ConnectionPatch
from app.security.secret_box import SecretBox
from app.settings_store import SettingsStore
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

KEY = b"test-secret-key-0123456789abcdef"
KEY_B = b"other-secret-key-0123456789abcde"
URL = "integrations.paperless.url"
TOKEN = "integrations.paperless.token"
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
        f"sqlite+aiosqlite:///{tmp_path / 'state.db'}",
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

    async def create(self, slug: str, url: str, token: str = "token-of-a-test-aaaa") -> None:
        async with self.factory() as session:
            await self.holder.create(
                session,
                ConnectionCreate(slug=slug, name=slug.title(), url=url, token=token),
                actor="test",
            )

    async def patch(self, slug: str, **fields: Any) -> None:
        async with self.factory() as session:
            await self.holder.update(session, slug, ConnectionPatch(**fields), actor="test")

    async def delete(self, slug: str) -> None:
        async with self.factory() as session:
            await self.holder.delete(session, slug, actor="test")

    async def confirmations(self) -> list[str]:
        async with self.factory() as session:
            rows = await session.execute(select(AsnPrefixConfirmation))
            return [r.connection_id for r in rows.scalars()]

    async def confirm(self, slug: str) -> None:
        async with self.factory() as session:
            session.add(AsnPrefixConfirmation(connection_id=slug, prefix="ASN"))
            await session.commit()


@pytest_asyncio.fixture
async def rig(factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[Rig]:
    store = SettingsStore(SecretBox(KEY))
    holder = PaperlessConnections(store, SecretBox(KEY))
    async with factory() as session:
        await holder.load(session)
    yield Rig(store, holder, factory)
    await holder.aclose()


def test_the_connection_state_is_the_probe_outcomes_and_checking() -> None:
    """One flat enumeration for the generated client; it must not drift from the probe's."""
    from typing import get_args

    from app.schemas.asn import ConnectionState
    from app.settings_store.probes import ProbeOutcome

    assert set(get_args(ConnectionState)) == {*get_args(ProbeOutcome), "checking"}


# ------------------------------------------------------------------------------ the default
async def test_a_default_token_from_the_environment_never_reads_undecryptable(
    factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored secret that cannot be opened is shadowed by the environment token: the person must
    not be told to re-enter a token that the environment locks (review finding 6)."""
    first = SettingsStore(SecretBox(KEY))
    async with factory() as session:
        await first.set_many(session, {URL: HOST_A, TOKEN: "token-stored-aaaaaaaa"})
    # An environment token is only used with an environment address.
    monkeypatch.setenv("LABELYARD_PAPERLESS_URL", HOST_A)
    monkeypatch.setenv("LABELYARD_PAPERLESS_TOKEN", "token-from-the-environment")
    get_settings.cache_clear()
    store = SettingsStore(SecretBox(KEY_B))  # another key: the stored token cannot be opened
    async with factory() as session:
        await store.load(session)
    assert store.is_locked(TOKEN)
    assert store.secret_state(TOKEN) == "undecryptable"  # what the store says about its row
    holder = PaperlessConnections(store, SecretBox(KEY_B))
    async with factory() as session:
        assert (await holder.detail(session, DEFAULT_ID)).token_state == "ok"
    await holder.aclose()


async def test_a_default_token_the_store_cannot_open_reads_undecryptable(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """The other side of finding 6: with no environment token the warning stays."""
    first = SettingsStore(SecretBox(KEY))
    async with factory() as session:
        await first.set_many(session, {URL: HOST_A, TOKEN: "token-stored-aaaaaaaa"})
    store = SettingsStore(SecretBox(KEY_B))
    async with factory() as session:
        await store.load(session)
    holder = PaperlessConnections(store, SecretBox(KEY_B))
    async with factory() as session:
        assert (await holder.detail(session, DEFAULT_ID)).token_state == "undecryptable"
    await holder.aclose()


async def test_the_credentials_of_an_environment_address_are_not_in_the_detail(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Protection 4a: an address from the environment may carry ``user:pass@``; no answer does."""
    monkeypatch.setenv(
        "LABELYARD_PAPERLESS_URL", "https://user:hunter2-secret@paperless-a.example.invalid"
    )
    get_settings.cache_clear()
    async with rig.factory() as session:
        await rig.store.load(session)
    async with rig.factory() as session:
        detail = await rig.holder.detail(session, DEFAULT_ID)
    assert detail.url == "https://paperless-a.example.invalid"
    assert "hunter2" not in detail.model_dump_json()


# ------------------------------------------------------------------------------ table tokens
async def test_a_table_token_that_cannot_be_opened_reads_undecryptable(
    rig: Rig, factory: async_sessionmaker[AsyncSession]
) -> None:
    """Protection 4b: a lost ``LABELYARD_SECRET_KEY`` must not read as "ok"."""
    await rig.create("beta", HOST_B)
    lost = PaperlessConnections(rig.store, SecretBox(KEY_B))  # the same rows under another key
    async with factory() as session:
        await lost.load(session)
    async with factory() as session:
        detail = await lost.detail(session, "beta")
    assert detail.token_state == "undecryptable"
    await lost.idle()
    async with factory() as session:
        assert (await lost.detail(session, "beta")).state == "not_configured"
    await lost.aclose()


# ------------------------------------------------------------------------ prefix confirmations
async def test_a_new_connection_does_not_inherit_the_confirmation_of_a_deleted_one(
    rig: Rig,
) -> None:
    """Protection 4c: the confirmation says "this prefix matches this Paperless" (spec 10.1)."""
    await rig.create("beta", HOST_B)
    await rig.confirm("beta")
    assert await rig.confirmations() == ["beta"]
    await rig.delete("beta")
    assert await rig.confirmations() == []
    await rig.create("beta", HOST_C)
    assert await rig.confirmations() == []


async def test_moving_a_connection_to_another_address_deletes_its_confirmation(rig: Rig) -> None:
    """Review finding 7: the confirmation belongs to the Paperless it was given for."""
    await rig.create("beta", HOST_B)
    await rig.confirm("beta")
    await rig.patch("beta", url=HOST_C, token="token-of-the-new-place")
    assert await rig.confirmations() == []


@pytest.mark.parametrize(
    "change",
    [
        {"name": "Renamed"},
        {"prefix": "DOC"},
        {"token": "token-of-a-new-secret"},
        {
            "url": "HTTPS://Paperless-B.example.invalid:443/"
        },  # the same address, written another way
        {"url": "http://paperless-b.example.invalid", "token": "token-for-another-scheme"},
    ],
)
async def test_a_change_that_keeps_the_address_keeps_the_confirmation(
    rig: Rig, change: dict[str, Any]
) -> None:
    await rig.create("beta", HOST_B)
    await rig.confirm("beta")
    await rig.patch("beta", **change)
    assert await rig.confirmations() == ["beta"]


# ------------------------------------------------------------------- a malformed address
@pytest.mark.parametrize("broken", ["http://paperless:port", "http://[paperless"])
async def test_a_malformed_environment_address_gives_a_state_never_a_500(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    """Review finding 1: one bad variable for ``default`` must not take the connection API down."""
    monkeypatch.setenv("LABELYARD_PAPERLESS_URL", broken)
    monkeypatch.setenv("LABELYARD_PAPERLESS_TOKEN", "token-of-a-test-aaaa")
    get_settings.cache_clear()
    async with rig.factory() as session:
        await rig.store.load(session)
    await rig.create("beta", HOST_B)  # a create reads the address of default: still works
    async with rig.factory() as session:
        views = await rig.holder.list(session)
    await rig.holder.idle()
    async with rig.factory() as session:
        views = await rig.holder.list(session)
    by_id = {v.id: v for v in views}
    assert by_id[DEFAULT_ID].state == "error"  # a visible state, no exception
    assert by_id[DEFAULT_ID].address_shared is False
    assert by_id["beta"].address_shared is False
    async with rig.factory() as session:
        assert (await rig.holder.detail(session, DEFAULT_ID)).state == "error"
    await rig.patch("beta", name="Still editable")  # the address rule reads default again
    await rig.create("gamma", HOST_C)


# --------------------------------------------------------------------- released numbers
@pytest_asyncio.fixture
async def loose(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """A database that does not enforce the foreign keys (the SQLite default): the one place where
    a connection can hold a reservation without a series, which the app's own engine refuses."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'loose.db'}", connect_args={"check_same_thread": False}
    )
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def test_released_numbers_leave_with_their_connection_and_a_held_one_blocks_it(
    loose: async_sessionmaker[AsyncSession],
) -> None:
    """The rule of the series delete holds for the connection too: a released number is free."""
    from uuid import uuid4

    from app.models.asn import AsnReservation

    store = SettingsStore(SecretBox(KEY))
    holder = PaperlessConnections(store, SecretBox(KEY))
    rig = Rig(store, holder, loose)

    async def reservations() -> list[tuple[str, int, str]]:
        async with loose() as session:
            rows = await session.execute(select(AsnReservation))
            return sorted((r.connection_id, r.number, r.state) for r in rows.scalars())

    async def reserve(connection: str, number: int, state: str) -> None:
        async with loose() as session:
            session.add(
                AsnReservation(
                    connection_id=connection, number=number, series_id=uuid4(), state=state
                )
            )
            await session.commit()

    await rig.create("beta", HOST_B)
    await rig.create("gamma", HOST_C)
    await reserve("beta", 5, "released")
    await reserve("beta", 6, "released")
    await reserve("gamma", 7, "released")  # another connection: untouched
    await rig.delete("beta")
    assert await reservations() == [("gamma", 7, "released")]
    await rig.create("beta", HOST_B)
    await reserve("beta", 8, "released")
    await reserve("beta", 9, "printed")
    with pytest.raises(AsnApiError) as caught:
        await rig.delete("beta")
    assert caught.value.code == "paperless_connection_in_use"
    assert await reservations() == [
        ("beta", 8, "released"),
        ("beta", 9, "printed"),
        ("gamma", 7, "released"),
    ]  # a refusal removes nothing, the released row of the same connection included
    await holder.aclose()


# ------------------------------------------------------------------------------ a removal race
async def test_a_connection_removed_while_its_detail_waits_is_not_found_never_a_500(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review finding 5: the detail awaits the database; a delete may run in that time."""
    await rig.create("beta", HOST_B)
    real = rig.holder._series_counts

    async def counts_then_delete(session: AsyncSession) -> dict[str, int]:
        result = await real(session)
        await rig.delete("beta")
        return result

    monkeypatch.setattr(rig.holder, "_series_counts", counts_then_delete)
    async with rig.factory() as session:
        with pytest.raises(AsnApiError) as caught:
            await rig.holder.detail(session, "beta")
    assert caught.value.code == "paperless_connection_not_found"


async def test_a_connection_removed_while_the_list_waits_is_left_out(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    await rig.create("beta", HOST_B)
    real = rig.holder._series_counts

    async def counts_then_delete(session: AsyncSession) -> dict[str, int]:
        result = await real(session)
        await rig.delete("beta")
        return result

    monkeypatch.setattr(rig.holder, "_series_counts", counts_then_delete)
    async with rig.factory() as session:
        views = await rig.holder.list(session)
    assert [v.id for v in views] == [DEFAULT_ID]
    await asyncio.sleep(0)
