# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The probes of the Paperless connections (1.9.0 P4, #151, fix round 1, review finding 2 and 4).

A probe asks Paperless, which can hang for the whole timeout (5 s by default, up to 300 s). No
database connection or transaction may wait for it, one running probe per connection is shared by
every caller and a caller that goes away does not stop it. The list and the detail answer at once
with the last known state, ``checking`` while there is none. A save answers without asking
Paperless at all, as the settings save does for the other integrations (it invalidates the cached
tile and the tile asks again on its next read). Every host and token is invented.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
import pytest_asyncio
import respx
from app.asn.connections import PaperlessConnections
from app.config import get_settings
from app.integrations.paperless.client import PaperlessClient

from tests.helpers.bounds import HANG_BOUND_S
from tests.integration.api.asn_support import (
    CANARY,
    CONNECTIONS,
    HOST_A,
    HOST_B,
    HOST_C,
    OTHER,
    body,
    dumps,
    make_connection,
)
from tests.integration.api.inbox_support import Hub, running_hub

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as running:
        yield running


async def _admin(hub: Hub) -> dict[str, str]:
    return await hub.make_key("admin")


def _holder(hub: Hub) -> PaperlessConnections:
    holder: PaperlessConnections = hub.app.state.paperless_connections
    return holder


def _checked_out() -> int:
    import app.db.engine as engine_module

    pool: Any = engine_module.engine.sync_engine.pool  # a queue pool, which counts its checkouts
    return int(pool.checkedout())


@dataclass
class Host:
    """A Paperless that knows some tokens and holds the first probe request until released."""

    hold: bool = True
    started: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)
    requests: list[httpx.Request] = field(default_factory=list)

    def probes(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == "/api/documents/"]


def paperless(router: respx.MockRouter, base: str, *tokens: str, hold: bool = True) -> Host:
    host = Host(hold=hold)
    accepted = {f"Token {t}" for t in tokens}

    async def handler(request: httpx.Request) -> httpx.Response:
        host.requests.append(request)
        if request.url.path == "/api/documents/" and host.hold:
            host.started.set()
            await host.release.wait()
        if request.headers.get("authorization") not in accepted:
            return httpx.Response(401)
        if request.url.path == "/api/ui_settings/":
            return httpx.Response(200, json={"user": {"is_superuser": True}})
        return httpx.Response(
            200, json={"count": 1, "next": None, "previous": None, "results": [{"id": 1}]}
        )

    router.route(host=base.removeprefix("https://")).mock(side_effect=handler)
    return host


def _state(listing: httpx.Response, connection: str = "archive") -> str:
    return str(next(r for r in listing.json() if r["id"] == connection)["state"])


# ---------------------------------------------------------------------------- answers at once
async def test_a_list_answers_at_once_with_checking_while_paperless_hangs(hub: Hub) -> None:
    admin = await _admin(hub)
    printer = await hub.make_key("print")
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, CANARY)
        # The answer comes while Paperless is still held shut (``host.release`` is not set yet):
        # that order is the proof, the bound only turns a hang into a failure.
        answer = await asyncio.wait_for(hub.client.get(CONNECTIONS, headers=printer), HANG_BOUND_S)
        assert not host.release.is_set()
        assert answer.status_code == 200
        assert _state(answer) == "checking"
        assert "checking" in str(answer.json())
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        host.release.set()
        await _holder(hub).idle()
        assert _state(await hub.client.get(CONNECTIONS, headers=printer)) == "connected"


async def test_a_detail_answers_at_once_too(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, CANARY)
        answer = await asyncio.wait_for(
            hub.client.get(f"{CONNECTIONS}/archive", headers=admin), HANG_BOUND_S
        )
        assert not host.release.is_set()  # answered while Paperless was held shut
        assert answer.json()["state"] == "checking"
        host.release.set()
        await _holder(hub).idle()
        assert (await hub.client.get(f"{CONNECTIONS}/archive", headers=admin)).json()[
            "state"
        ] == "connected"


async def test_parallel_requests_make_one_probe_and_hold_no_database_connection(hub: Hub) -> None:
    admin = await _admin(hub)
    printer = await hub.make_key("print")
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, CANARY)
        # Three explicit probes wait for the hanging Paperless: these requests are in flight
        # while the numbers are taken, so the check below can fail (a list never waits).
        waiting = [
            asyncio.create_task(hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin))
            for _ in range(3)
        ]
        answers = await asyncio.gather(
            *(hub.client.get(CONNECTIONS, headers=printer) for _ in range(6)),
            hub.client.get(f"{CONNECTIONS}/archive", headers=admin),
        )
        assert [a.status_code for a in answers] == [200] * 7
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        await asyncio.sleep(0.1)  # the three have reached the probe and wait for it
        assert not any(task.done() for task in waiting)
        assert _checked_out() == 0  # three requests wait, and none holds a pooled connection
        host.release.set()
        results = await asyncio.gather(*waiting)
        assert [r.json()["outcome"] for r in results] == ["connected"] * 3
        await _holder(hub).idle()
    assert len(host.probes()) == 1  # three probes, six lists and a detail: one request


async def test_a_probe_is_not_repeated_while_its_result_is_fresh(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, CANARY, hold=False)
        await hub.client.get(CONNECTIONS, headers=admin)
        await _holder(hub).idle()
        for _ in range(3):
            assert _state(await hub.client.get(CONNECTIONS, headers=admin)) == "connected"
    assert len(host.probes()) == 1


async def test_the_last_known_state_is_served_while_a_new_probe_runs(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    holder = _holder(hub)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, CANARY, hold=False)
        await hub.client.get(CONNECTIONS, headers=admin)
        await holder.idle()
        holder._status.ttl = 0.0  # every cached state is out of date from now on
        host.hold = True
        stale = await asyncio.wait_for(hub.client.get(CONNECTIONS, headers=admin), HANG_BOUND_S)
        assert not host.release.is_set()  # answered while Paperless was held shut
        assert _state(stale) == "connected"  # the last known state, not "checking"
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        host.release.set()
        await holder.idle()
    assert len(host.probes()) == 2


# ------------------------------------------------------------------------- sharing and cancel
async def test_an_explicit_probe_joins_the_running_one_and_a_cancelled_caller_stops_nothing(
    hub: Hub,
) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    holder = _holder(hub)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, CANARY)
        await hub.client.get(CONNECTIONS, headers=admin)  # starts the probe
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        caller = asyncio.create_task(hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin))
        await asyncio.sleep(0.1)  # it has joined
        caller.cancel()  # the person closed the tab
        with contextlib.suppress(asyncio.CancelledError):
            await caller
        host.release.set()
        await holder.idle()
        assert _state(await hub.client.get(CONNECTIONS, headers=admin)) == "connected"
    assert len(host.probes()) == 1  # joined, not started again, and not stopped by the cancel


async def test_an_explicit_probe_answers_with_the_shared_result(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, CANARY)
        first = asyncio.create_task(hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin))
        second = asyncio.create_task(hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin))
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        await asyncio.sleep(0.1)
        host.release.set()
        answers = await asyncio.gather(first, second)
    assert [a.json()["outcome"] for a in answers] == ["connected", "connected"]
    assert len(host.probes()) == 1


async def test_the_probe_route_holds_no_database_connection(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, CANARY)
        caller = asyncio.create_task(hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin))
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        assert _checked_out() == 0  # the key check of the request ended its transaction
        host.release.set()
        assert (await caller).json()["outcome"] == "connected"


async def test_a_probe_with_typed_values_holds_no_database_connection(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, OTHER)
        caller = asyncio.create_task(
            hub.client.post(f"{CONNECTIONS}/archive/probe", json={"token": OTHER}, headers=admin)
        )
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        assert _checked_out() == 0
        host.release.set()
        assert (await caller).json()["outcome"] == "connected"


# ------------------------------------------------------------------------------------ a save
async def test_a_save_answers_at_once_and_asks_paperless_nothing(hub: Hub) -> None:
    """The P2 pattern (``PUT /settings``): write, invalidate the cached state, answer; the next
    read of the list asks Paperless. A hanging Paperless cannot delay or time out a save."""
    admin = await _admin(hub)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, CANARY)
        created = await asyncio.wait_for(
            hub.client.post(CONNECTIONS, json=body("archive", HOST_B), headers=admin),
            HANG_BOUND_S,
        )
        assert created.status_code == 201
        assert created.json()["state"] == "checking"
        patched = await asyncio.wait_for(
            hub.client.patch(f"{CONNECTIONS}/archive", json={"name": "Renamed"}, headers=admin),
            HANG_BOUND_S,
        )
        assert patched.status_code == 200
        assert patched.json()["state"] == "checking"
        assert host.requests == []  # a save sends nothing to Paperless
        host.release.set()


async def test_the_old_client_is_closed_with_no_database_connection_held(hub: Hub) -> None:
    admin = await _admin(hub)
    holder = _holder(hub)
    seen: list[int] = []

    class Closing(PaperlessClient):
        async def aclose(self) -> None:
            seen.append(_checked_out())
            await super().aclose()

    holder._factory = lambda url, token, timeout: Closing(url, token, timeout)
    await make_connection(hub, admin, "archive", HOST_B)
    patched = await hub.client.patch(f"{CONNECTIONS}/archive", json={"timeout": 9}, headers=admin)
    assert patched.status_code == 200
    deleted = await hub.client.delete(f"{CONNECTIONS}/archive", headers=admin)
    assert deleted.status_code == 204
    assert seen == [0, 0]


# ------------------------------------------------------------------- the protections of the state
async def test_the_result_of_an_unsaved_probe_is_not_cached_as_the_saved_state(hub: Hub) -> None:
    """Protection 4d: a test click with typed values must not make the list say "connected"."""
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B, token=CANARY)
    holder = _holder(hub)
    with respx.mock(assert_all_called=False) as router:
        paperless(router, HOST_B, OTHER, hold=False)  # the saved token is not the accepted one
        await hub.client.get(CONNECTIONS, headers=admin)
        await holder.idle()
        assert _state(await hub.client.get(CONNECTIONS, headers=admin)) == "access_denied"
        typed = await hub.client.post(
            f"{CONNECTIONS}/archive/probe", json={"token": OTHER}, headers=admin
        )
        assert typed.json()["outcome"] == "connected"
        assert _state(await hub.client.get(CONNECTIONS, headers=admin)) == "access_denied"


async def test_the_temporary_client_of_an_unsaved_probe_is_closed(hub: Hub) -> None:
    """Protection 4e: a client per test click would leak an HTTP client each time."""
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    holder = _holder(hub)
    built: list[PaperlessClient] = []

    def factory(url: str, token: str, timeout: float) -> PaperlessClient:
        client = PaperlessClient(url, token, timeout)
        built.append(client)
        return client

    holder._factory = factory
    with respx.mock(assert_all_called=False) as router:
        paperless(router, HOST_B, OTHER, hold=False)
        typed = await hub.client.post(
            f"{CONNECTIONS}/archive/probe", json={"token": OTHER}, headers=admin
        )
    assert typed.json()["outcome"] == "connected"
    assert len(built) == 1  # the temporary client of this probe
    assert built[0]._slot.client.is_closed


async def test_a_late_result_of_the_old_values_does_not_overwrite_the_state_after_an_edit(
    hub: Hub,
) -> None:
    """Protection 4f: the probe of the old token was still running when the token was fixed."""
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B, token=CANARY)
    holder = _holder(hub)
    with respx.mock(assert_all_called=False) as router:
        host = paperless(router, HOST_B, CANARY)  # accepts the OLD token only, and holds
        await hub.client.get(CONNECTIONS, headers=admin)  # the probe of the old values starts
        await asyncio.wait_for(host.started.wait(), HANG_BOUND_S)
        edited = await hub.client.patch(
            f"{CONNECTIONS}/archive", json={"token": OTHER}, headers=admin
        )
        assert edited.status_code == 200
        host.hold = False
        host.release.set()  # the old probe ends now: "connected", for a token that is gone
        await holder.idle()
        # The state of the new values is not known yet: the late "connected" must not stand in.
        assert _state(await hub.client.get(CONNECTIONS, headers=admin)) != "connected"
        await holder.idle()
        assert _state(await hub.client.get(CONNECTIONS, headers=admin)) == "access_denied"


async def test_a_token_fix_is_not_hidden_behind_the_old_state_for_a_minute(hub: Hub) -> None:
    """Protection 4g: after the fix the list must not keep saying "access denied" for 60 s."""
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B, token=CANARY)
    holder = _holder(hub)
    with respx.mock(assert_all_called=False) as router:
        paperless(router, HOST_B, OTHER, hold=False)
        await hub.client.get(CONNECTIONS, headers=admin)
        await holder.idle()
        assert _state(await hub.client.get(CONNECTIONS, headers=admin)) == "access_denied"
        await hub.client.patch(f"{CONNECTIONS}/archive", json={"token": OTHER}, headers=admin)
        assert _state(await hub.client.get(CONNECTIONS, headers=admin)) != "access_denied"
        await holder.idle()
        assert _state(await hub.client.get(CONNECTIONS, headers=admin)) == "connected"


async def test_a_settings_change_of_the_default_drops_its_state(hub: Hub) -> None:
    admin = await _admin(hub)
    holder = _holder(hub)
    with respx.mock(assert_all_called=False) as router:
        paperless(router, HOST_A, CANARY, hold=False)
        paperless(router, HOST_C, OTHER, hold=False)
        await hub.client.put(
            "/api/v1/settings",
            json={
                "values": {
                    "integrations.paperless.url": HOST_A,
                    "integrations.paperless.token": CANARY,
                }
            },
            headers=admin,
        )
        await hub.client.get(CONNECTIONS, headers=admin)
        await holder.idle()
        assert _state(await hub.client.get(CONNECTIONS, headers=admin), "default") == "connected"
        await hub.client.put(
            "/api/v1/settings",
            json={
                "values": {
                    "integrations.paperless.url": HOST_C,
                    "integrations.paperless.token": "tok-wrong-0000",
                }
            },
            headers=admin,
        )
        assert _state(await hub.client.get(CONNECTIONS, headers=admin), "default") != "connected"
        await holder.idle()
        assert _state(await hub.client.get(CONNECTIONS, headers=admin), "default") == (
            "access_denied"
        )


async def test_two_address_edits_at_once_onto_one_address_make_one(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both edits reach the address check together, as they would on a busy hub. Under the write
    lock the second cannot enter before the first has written, so it sees the first one's address;
    without the lock both read the old state and both pass (the meeting makes that race certain
    instead of a matter of timing)."""
    import app.asn.connections as module

    real = module.PaperlessConnections._address_taken_locked
    arrived = 0
    together = asyncio.Event()

    async def meet(self: Any, *args: Any, **kwargs: Any) -> bool:
        nonlocal arrived
        arrived += 1
        if arrived == 2:
            together.set()
        with contextlib.suppress(TimeoutError):  # under the lock the other one is still waiting
            await asyncio.wait_for(together.wait(), 1.0)
        return bool(await real(self, *args, **kwargs))

    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_A)
    await make_connection(hub, admin, "business", HOST_B)
    monkeypatch.setattr(module.PaperlessConnections, "_address_taken_locked", meet)
    results = await asyncio.gather(
        hub.client.patch(
            f"{CONNECTIONS}/archive", json={"url": HOST_C, "token": OTHER}, headers=admin
        ),
        hub.client.patch(
            f"{CONNECTIONS}/business", json={"url": HOST_C + "/", "token": OTHER}, headers=admin
        ),
    )
    assert sorted(r.status_code for r in results) == [200, 422], [r.text for r in results]
    refused = next(r for r in results if r.status_code == 422)
    assert refused.json()["detail"]["error_code"] == "paperless_connection_address_in_use"


# ---------------------------------------------------------------- the address, as the code reads it
@pytest.mark.parametrize(
    "alias",
    [
        "http://paperless-b.example.invalid",  # another scheme
        "https://paperless-b.example.invalid.",  # a trailing dot
        "HTTPS://PAPERLESS-B.example.invalid:443/api",
        "http://paperless-b.example.invalid:80",  # the default port of its own scheme
        "https://paperless-b.example.invalid/x/..",  # a dot segment
    ],
)
async def test_an_alias_of_an_address_is_refused_on_create_and_on_edit(
    hub: Hub, alias: str
) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    await make_connection(hub, admin, "business", HOST_C)
    created = await hub.client.post(CONNECTIONS, json=body("twin", alias), headers=admin)
    assert created.status_code == 422, created.text
    assert created.json()["detail"]["error_code"] == "paperless_connection_address_in_use"
    edited = await hub.client.patch(
        f"{CONNECTIONS}/business", json={"url": alias, "token": OTHER}, headers=admin
    )
    assert edited.status_code == 422, edited.text
    assert edited.json()["detail"]["error_code"] == "paperless_connection_address_in_use"


async def test_an_alias_of_the_default_address_is_refused_and_a_settings_alias_is_a_warning(
    hub: Hub,
) -> None:
    admin = await _admin(hub)
    await hub.client.put(
        "/api/v1/settings",
        json={
            "values": {"integrations.paperless.url": HOST_A, "integrations.paperless.token": CANARY}
        },
        headers=admin,
    )
    refused = await hub.client.post(
        CONNECTIONS, json=body("twin", "http://paperless-a.example.invalid."), headers=admin
    )
    assert refused.json()["detail"]["error_code"] == "paperless_connection_address_in_use"
    await make_connection(hub, admin, "archive", HOST_B)
    saved = await hub.client.put(
        "/api/v1/settings",
        json={
            "values": {
                "integrations.paperless.url": "http://PAPERLESS-B.example.invalid",
                "integrations.paperless.token": OTHER,
            }
        },
        headers=admin,
    )
    assert saved.status_code == 200
    rows = (await hub.client.get(CONNECTIONS, headers=admin)).json()
    assert {r["id"]: r["address_shared"] for r in rows} == {"default": True, "archive": True}


async def test_a_probe_that_raises_leaks_neither_token_nor_address(
    hub: Hub, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The exception of a probe may carry anything; the state is ``error`` and nothing else."""
    import app.asn.connections as module

    async def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(f"boom {CANARY} {HOST_B}")

    monkeypatch.setattr(module, "probe_integration", boom)
    caplog.set_level(logging.DEBUG)
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    answers = [await hub.client.get(CONNECTIONS, headers=admin)]
    await _holder(hub).idle()
    answers += [await hub.client.get(CONNECTIONS, headers=admin)]
    answers += [await hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin)]
    answers += [
        await hub.client.post(f"{CONNECTIONS}/archive/probe", json={"token": CANARY}, headers=admin)
    ]
    assert _state(answers[1]) == "error"
    assert [a.json()["outcome"] for a in answers[2:]] == ["error", "error"]
    for answer in answers:
        assert CANARY not in dumps(answer) and "paperless-b" not in dumps(answer)
    assert CANARY not in caplog.text and "paperless-b" not in caplog.text


# ---------------------------------------------------------------------- a malformed environment
@pytest.mark.parametrize(
    "broken",
    ["http://paperless:port", "http://[paperless", f"http://user:{CANARY}@paperless:port"],
)
async def test_a_malformed_environment_address_is_no_500_on_any_route(
    monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    monkeypatch.setenv("LABELYARD_PAPERLESS_URL", broken)
    monkeypatch.setenv("LABELYARD_PAPERLESS_TOKEN", "tok-env-0123456789")
    get_settings.cache_clear()
    try:
        async with running_hub(raise_app_exceptions=False) as hub:
            admin = await _admin(hub)
            printer = await hub.make_key("print")
            created: Any = await hub.client.post(
                CONNECTIONS, json=body("archive", HOST_B), headers=admin
            )
            assert created.status_code == 201, created.text
            await _holder(hub).idle()
            listing = await hub.client.get(CONNECTIONS, headers=printer)
            assert listing.status_code == 200
            assert _state(listing, "default") == "error"  # a visible state
            detail = await hub.client.get(f"{CONNECTIONS}/default", headers=admin)
            assert detail.status_code == 200 and detail.json()["state"] == "error"
            assert CANARY not in listing.text + detail.text  # the credentials of the address
            patched = await hub.client.patch(
                f"{CONNECTIONS}/archive", json={"name": "Renamed"}, headers=admin
            )
            assert patched.status_code == 200
            assert (
                await hub.client.get(f"{CONNECTIONS}/archive", headers=admin)
            ).status_code == 200
            assert (
                await hub.client.post(f"{CONNECTIONS}/default/probe", headers=admin)
            ).status_code == 200
    finally:
        get_settings.cache_clear()
