# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The state and the protections of the Paperless connections holder (1.9.0 P4, #151, fix round 1).

One test per protection of ``app.asn.connections``: each is shown red with its line removed (see
the fix-round report). Every host, token and secret is invented.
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
from app.asn.connections import DEFAULT_ID, PROBE_DEADLINE_S, PaperlessConnections
from app.asn.errors import AsnApiError
from app.config import get_settings
from app.db.engine import _apply_pragmas
from app.integrations.paperless.client import PaperlessUnavailableError
from app.models.asn import AsnPrefixConfirmation, PaperlessConnection
from app.schemas.asn import ConnectionCreate, ConnectionPatch, ProbeIn
from app.security.secret_box import SecretBox
from app.settings_store import SettingsStore
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from tests.helpers.bounds import HANG_BOUND_S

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

    async def create(
        self, slug: str, url: str, token: str = "token-of-a-test-aaaa", **extra: Any
    ) -> None:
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

    async def confirmations(self) -> list[str]:
        async with self.factory() as session:
            rows = await session.execute(select(AsnPrefixConfirmation))
            return [r.connection_id for r in rows.scalars()]

    async def confirm(self, slug: str) -> None:
        async with self.factory() as session:
            session.add(AsnPrefixConfirmation(connection_id=slug, prefix="ASN", address_key="k"))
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


# ------------------------------------------------------------------------- the probes of the holder
TOKEN_B = "token-of-a-test-aaaa"  # the token Rig.create gives a connection


@dataclass
class FakeHost:
    """A Paperless that knows one token. ``mode`` selects the requests held until ``gate`` is set:
    ``probe`` (the reachability request), ``read`` (a read of assigned numbers), ``visibility``
    (the user settings of the visibility check) or nothing; ``holds_left`` limits the holding to
    the first n matching requests (-1: every one)."""

    token: str
    mode: str = ""
    holds_left: int = -1
    gate: asyncio.Event = field(default_factory=asyncio.Event)
    started: asyncio.Event = field(default_factory=asyncio.Event)
    requests: list[httpx.Request] = field(default_factory=list)

    def _held(self, request: httpx.Request) -> bool:
        is_probe = (
            request.url.path == "/api/documents/" and request.url.params.get("fields") == "id"
        )
        is_read = request.url.path == "/api/documents/" and not is_probe
        return (
            (self.mode == "probe" and is_probe)
            or (self.mode == "read" and is_read)
            or (self.mode == "visibility" and request.url.path == "/api/ui_settings/")
        )

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._held(request) and self.holds_left != 0:
            if self.holds_left > 0:
                self.holds_left -= 1
            self.started.set()
            await self.gate.wait()
        if request.headers.get("authorization") != f"Token {self.token}":
            return httpx.Response(401)
        if request.url.path == "/api/ui_settings/":
            return httpx.Response(200, json={"user": {"is_superuser": True}})
        rows = (
            [{"id": 1}]
            if request.url.params.get("fields") == "id"
            else [{"archive_serial_number": 5}]
        )
        return httpx.Response(
            200, json={"count": 1, "next": None, "previous": None, "results": rows}
        )

    def probes(self) -> list[httpx.Request]:
        return [
            r
            for r in self.requests
            if r.url.path == "/api/documents/" and r.url.params.get("fields") == "id"
        ]


def serve(router: respx.MockRouter, base: str, host: FakeHost) -> FakeHost:
    router.route(host=base.removeprefix("https://")).mock(side_effect=host)
    return host


async def _states(holder: PaperlessConnections, factory: async_sessionmaker[AsyncSession]) -> Any:
    async with factory() as session:
        return {v.id: v for v in await holder.list(session)}


async def test_a_rename_or_a_prefix_edit_keeps_the_client_and_the_read_in_flight(rig: Rig) -> None:
    """Only a changed address, token or timeout swaps the client; a rename must not end a read."""
    await rig.create("beta", HOST_B)
    old = rig.holder.client("beta")
    with respx.mock(assert_all_called=False) as router:
        host = serve(router, HOST_B, FakeHost(TOKEN_B, mode="read"))
        reader = asyncio.create_task(old.taken_among([5]))
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        await rig.patch("beta", name="Renamed", prefix="DOC", stale_days=90)
        assert rig.holder.client("beta") is old
        host.gate.set()
        assert await reader == {5}
    assert not old._slot.client.is_closed


async def test_a_rename_keeps_the_known_state_and_asks_paperless_nothing_again(rig: Rig) -> None:
    await rig.create("beta", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = serve(router, HOST_B, FakeHost(TOKEN_B))
        await _states(rig.holder, rig.factory)
        await rig.holder.idle()
        assert (await _states(rig.holder, rig.factory))["beta"].state == "connected"
        await rig.patch("beta", name="Renamed", prefix="DOC")
        assert (await _states(rig.holder, rig.factory))["beta"].state == "connected"
        await rig.holder.idle()
    assert len(host.probes()) == 1


@pytest.mark.parametrize("change", [{"timeout": 9.0}, {"token": "token-of-a-new-secret"}])
async def test_a_changed_token_or_timeout_still_swaps_the_client_and_drops_the_state(
    rig: Rig, change: dict[str, Any]
) -> None:
    await rig.create("beta", HOST_B)
    old = rig.holder.client("beta")
    await rig.patch("beta", **change)
    assert rig.holder.client("beta") is not old
    assert old._slot.client.is_closed


@pytest.mark.parametrize(
    "change", [{"timeout": 9.0}, {"url": f"{HOST_B}/"}], ids=["timeout", "respelled-address"]
)
async def test_an_edit_keeps_the_token_of_the_row_not_of_a_lagging_memory(
    rig: Rig, change: dict[str, Any]
) -> None:
    """The token that stays is read with the address it belongs to, from the same row."""
    await rig.create("beta", HOST_B)
    async with rig.factory() as session:
        row = (await session.execute(select(PaperlessConnection))).scalars().one()
        row.set_token(SecretBox(KEY), "token-written-past-the-memory")
        await session.commit()

    await rig.patch("beta", **change)

    assert rig.holder._configs["beta"].token == "token-written-past-the-memory"


async def test_the_visibility_of_a_probe_is_asked_with_the_values_the_probe_started_with(
    rig: Rig,
) -> None:
    """An edit between the outcome and the visibility request must not pair the outcome of the
    old address with the visibility of the new one (and never send the old token to the new one)."""
    await rig.create("beta", HOST_B)
    await rig.patch("beta", url=HOST_C, token="token-of-the-new-place")
    with respx.mock(assert_all_called=False) as router:
        old = serve(router, HOST_B, FakeHost(TOKEN_B))
        new = serve(router, HOST_C, FakeHost("token-of-the-new-place"))
        probed = await rig.holder._probe_values("beta", HOST_B, TOKEN_B, 5.0, saved=True)
    assert (probed.outcome, probed.visibility) == ("connected", "ok")
    assert new.requests == []
    assert {r.headers["authorization"] for r in old.requests} == {f"Token {TOKEN_B}"}


async def test_a_superseded_probe_is_cancelled_not_left_hanging(rig: Rig) -> None:
    await rig.create("beta", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = serve(router, HOST_B, FakeHost(TOKEN_B, mode="probe"))
        await _states(rig.holder, rig.factory)
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        (task,) = rig.holder._probe_tasks
        await rig.patch("beta", timeout=9.0)  # the values the probe asks with are gone
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), HANG_BOUND_S)
        assert task.cancelled()
        assert not rig.holder._probe_tasks


async def test_an_explicit_probe_waiting_on_a_superseded_probe_answers_for_the_new_values(
    rig: Rig,
) -> None:
    """The caller is not cancelled by an edit: it gets the answer of the probe that follows."""
    await rig.create("beta", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = serve(router, HOST_B, FakeHost(TOKEN_B, mode="probe", holds_left=1))
        caller = asyncio.create_task(rig.holder.probe("beta"))
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        await rig.patch("beta", timeout=9.0)
        answer = await asyncio.wait_for(caller, HANG_BOUND_S)
    assert answer.outcome == "connected"


async def test_a_cancelled_explicit_probe_caller_is_still_cancelled(rig: Rig) -> None:
    """Retrying after a superseded probe must not swallow the caller's own cancellation."""
    await rig.create("beta", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = serve(router, HOST_B, FakeHost(TOKEN_B, mode="probe"))
        caller = asyncio.create_task(rig.holder.probe("beta"))
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller


def test_the_probe_deadline_is_at_most_a_minute() -> None:
    assert 0 < PROBE_DEADLINE_S <= 60


async def test_a_probe_ends_at_its_deadline_whatever_the_connection_timeout(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """``timeout`` may be 300 s and the visibility check sends up to three more requests: the whole
    probe still ends at the deadline, and the state is "not reachable", not "checking" for ever."""
    store = SettingsStore(SecretBox(KEY))
    holder = PaperlessConnections(store, SecretBox(KEY), probe_deadline=0.3)
    rig = Rig(store, holder, factory)
    await rig.create("beta", HOST_B, timeout=300)
    with respx.mock(assert_all_called=False) as router:
        serve(router, HOST_B, FakeHost(TOKEN_B, mode="probe"))
        await _states(holder, factory)
        await asyncio.wait_for(holder.idle(), HANG_BOUND_S)
        assert (await _states(holder, factory))["beta"].state == "not_reachable"
    await holder.aclose()


async def test_a_hanging_visibility_check_ends_at_the_deadline_and_keeps_the_outcome(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    store = SettingsStore(SecretBox(KEY))
    holder = PaperlessConnections(store, SecretBox(KEY), probe_deadline=0.3)
    rig = Rig(store, holder, factory)
    await rig.create("beta", HOST_B, timeout=300)
    with respx.mock(assert_all_called=False) as router:
        serve(router, HOST_B, FakeHost(TOKEN_B, mode="visibility"))
        await _states(holder, factory)
        await asyncio.wait_for(holder.idle(), HANG_BOUND_S)
        beta = (await _states(holder, factory))["beta"]
    assert (beta.state, beta.visibility) == ("connected", "unverified")
    await holder.aclose()


async def test_nothing_starts_a_probe_after_shutdown(rig: Rig) -> None:
    await rig.create("beta", HOST_B)
    await rig.holder.aclose()
    with respx.mock(assert_all_called=False):
        with pytest.raises(PaperlessUnavailableError):
            await rig.holder.probe("beta")
        with pytest.raises(PaperlessUnavailableError):
            await rig.holder.probe("beta", ProbeIn(token="token-typed-after-the-end"))
    assert not rig.holder._probe_tasks


async def test_shutdown_cancels_a_probe_that_hangs(rig: Rig) -> None:
    await rig.create("beta", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = serve(router, HOST_B, FakeHost(TOKEN_B, mode="probe"))
        await _states(rig.holder, rig.factory)
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        (task,) = rig.holder._probe_tasks
        # waits for the probe, so it must cancel it (a probe left running would hang here)
        await asyncio.wait_for(rig.holder.aclose(), HANG_BOUND_S)
        assert task.cancelled()
