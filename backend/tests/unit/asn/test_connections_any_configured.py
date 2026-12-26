# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``PaperlessConnections.any_configured`` (1.9.0 P4, #151, Task 28b2, plan P7).

The one question behind ``FEATURES["asn"]``: is there a connection with an address and a token?
Synchronous, never a probe and never a client: the shell asks it on every ``/info``, so it must not
reach Paperless and must not depend on whether Paperless answers. Every host and token is invented.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import app.models  # noqa: F401  (registers every table)
import pytest
import pytest_asyncio
from app.asn.connections import PaperlessConnections
from app.config import get_settings
from app.db.engine import _apply_pragmas
from app.schemas.asn import ConnectionCreate
from app.security.secret_box import SecretBox
from app.settings_store import SettingsStore
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

pytestmark = pytest.mark.asyncio

KEY = b"test-secret-key-0123456789abcdef"
URL = "integrations.paperless.url"
TOKEN = "integrations.paperless.token"
HOST_A = "https://paperless-a.example.invalid"
HOST_B = "https://paperless-b.example.invalid"
A_TOKEN = "token-of-a-test-aaaa"


@pytest.fixture(autouse=True)
def _fresh_settings() -> Any:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@dataclass
class Hub:
    store: SettingsStore
    holder: PaperlessConnections
    factory: async_sessionmaker[AsyncSession]

    async def default(self, **values: str) -> None:
        async with self.factory() as session:
            await self.store.set_many(session, values)

    async def create(self, slug: str, url: str) -> None:
        async with self.factory() as session:
            await self.holder.create(
                session,
                ConnectionCreate(slug=slug, name=slug.title(), url=url, token=A_TOKEN),
                actor="test",
            )

    async def delete(self, slug: str) -> None:
        async with self.factory() as session:
            await self.holder.delete(session, slug, actor="test")


@pytest_asyncio.fixture
async def hub(tmp_path: Path) -> AsyncIterator[Hub]:
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'any.db'}", connect_args={"check_same_thread": False}
    )
    event.listen(engine.sync_engine, "connect", _apply_pragmas)
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    store = SettingsStore(SecretBox(KEY))
    holder = PaperlessConnections(store, SecretBox(KEY))
    async with factory() as session:
        await holder.load(session)
    yield Hub(store, holder, factory)
    await holder.aclose()
    await engine.dispose()


async def test_a_hub_without_any_connection_is_not_configured(hub: Hub) -> None:
    assert hub.holder.any_configured() is False


async def test_the_default_connection_with_an_address_and_a_token_counts(hub: Hub) -> None:
    await hub.default(**{URL: HOST_A, TOKEN: A_TOKEN})

    assert hub.holder.any_configured() is True


async def test_the_default_connection_needs_a_token_as_well_as_an_address(hub: Hub) -> None:
    await hub.default(**{URL: HOST_A})

    assert hub.holder.any_configured() is False


async def test_the_default_connection_without_an_address_again_is_not_configured(
    hub: Hub,
) -> None:
    await hub.default(**{URL: HOST_A, TOKEN: A_TOKEN})
    await hub.default(**{URL: ""})

    assert hub.holder.any_configured() is False


async def test_a_table_connection_with_an_address_and_a_token_counts_on_its_own(hub: Hub) -> None:
    await hub.create("archive", HOST_B)

    assert hub.holder.any_configured() is True

    await hub.delete("archive")

    assert hub.holder.any_configured() is False


async def test_it_answers_from_what_is_saved_and_asks_neither_a_probe_nor_a_client(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    await hub.create("archive", HOST_B)

    def forbidden(*_a: object, **_k: object) -> None:
        raise AssertionError("any_configured must not probe or build a client")

    monkeypatch.setattr(PaperlessConnections, "_ensure_probe", forbidden)
    monkeypatch.setattr(PaperlessConnections, "_build", forbidden)
    monkeypatch.setattr(PaperlessConnections, "client", forbidden)

    assert hub.holder.any_configured() is True


async def test_a_token_that_cannot_be_opened_does_not_count(hub: Hub) -> None:
    """A table connection whose token cannot be decrypted has none to send: not configured."""
    await hub.create("archive", HOST_B)
    configs = hub.holder._configs
    configs["archive"] = replace(configs["archive"], token="", token_state="undecryptable")

    assert hub.holder.any_configured() is False


async def test_a_timeout_that_is_no_number_never_turns_the_question_into_an_error(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The question reads the address and the token and nothing else: ``/info`` asks it on every
    page load, and a bad value of the timeout (which only a connection uses) must not make it a
    500 (review of Task 28b2, N2)."""
    await hub.default(**{URL: HOST_A, TOKEN: A_TOKEN})
    real = hub.store.get

    def get(key: str) -> Any:
        return "not a number" if key == "integrations.paperless.timeout" else real(key)

    monkeypatch.setattr(hub.store, "get", get)

    assert hub.holder.any_configured() is True
