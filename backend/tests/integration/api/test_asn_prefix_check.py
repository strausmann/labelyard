# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN prefix check and its confirmation (1.9.0 P4, #151, Task 29, spec 10.1 and 10.5).

``GET /connections/{c}/prefix-check`` compares the prefix of the connection with what Paperless
expects (``GET /api/config/``); ``POST /connections/{c}/prefix-confirmation`` records that a person
confirmed a prefix that cannot be read. Paperless is a fake that serves the configuration; every
host, token and prefix is invented. ``expected`` is foreign text: the tests feed it values that are
too long or not printable and look for them in every log line.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import app.asn.service as service
import app.integrations.paperless.client as client_module
import httpx
import pytest
import pytest_asyncio
import respx
from app.asn.errors import ERRORS, AsnApiError
from app.integrations.paperless.client import PaperlessClient
from app.models.asn import AsnPrefixConfirmation
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.helpers.bounds import HANG_BOUND_S
from tests.integration.api.asn_support import (
    CANARY,
    CONNECTIONS,
    HOST_A,
    HOST_B,
    HOST_C,
    configure_default,
    make_connection,
)
from tests.integration.api.inbox_support import Hub, running_hub

pytestmark = pytest.mark.asyncio

NAMED = "PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX"
#: The foreign text of the tests, built at runtime: no log line may carry it.
FOREIGN = "Zq" + "".join(["7x", "4k", "9w"]) + "-foreign"
FIXED_502 = ERRORS["integration_lookup_failed"][1]


@pytest_asyncio.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as running:
        yield running


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


def _code(response: httpx.Response) -> str:
    return str(response.json()["detail"]["error_code"])


def item(prefix: Any, *, named: bool = False) -> dict[str, Any]:
    """One entry of ``GET /api/config/`` as Paperless answers it."""
    return {
        "id": 1,
        "barcode_asn_prefix": prefix,
        "externally_configured_variables": [NAMED] if named else [],
    }


@dataclass
class Config:
    """A Paperless that serves ``/api/config/``; ``on_request`` is awaited before each answer."""

    body: Any = field(default_factory=lambda: [item("ASN")])
    status: int = 200
    network_error: bool = False
    on_request: Callable[[httpx.Request], Awaitable[None]] | None = None
    requests: list[httpx.Request] = field(default_factory=list)

    def serve_item(self, value: Any) -> None:
        self.body = [value]

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.network_error:
            raise httpx.ConnectError("down")
        if self.on_request is not None:
            await self.on_request(request)
        if request.headers.get("authorization") != f"Token {CANARY}":
            return httpx.Response(401)
        if self.status != 200:
            return httpx.Response(self.status)
        return httpx.Response(200, json=self.body)


class Setup:
    """A hub whose connections ``default`` (HOST_A) and ``archive`` (HOST_B) have a Paperless."""

    def __init__(self, hub: Hub, admin: dict[str, str], printer: dict[str, str]) -> None:
        self.hub, self.admin, self.printer = hub, admin, printer
        self.default = Config()
        self.archive = Config()

    def url(self, action: str, connection: str = "default") -> str:
        return f"{CONNECTIONS}/{connection}/{action}"

    async def check(
        self, connection: str = "default", key: dict[str, str] | None = None
    ) -> httpx.Response:
        return await self.hub.client.get(
            self.url("prefix-check", connection), headers=key or self.printer
        )

    async def confirm(
        self,
        connection: str = "default",
        prefix: str | None = "ASN",
        key: dict[str, str] | None = None,
    ) -> httpx.Response:
        sent = {} if prefix is None else {"prefix": prefix}
        return await self.hub.client.post(
            self.url("prefix-confirmation", connection), json=sent, headers=key or self.printer
        )

    async def set_default_prefix(self, prefix: str) -> None:
        response = await self.hub.client.put(
            "/api/v1/settings",
            json={"values": {"integrations.paperless.asn_prefix": prefix}},
            headers=self.admin,
        )
        assert response.status_code == 200, response.text

    async def patch_archive(self, **fields: Any) -> None:
        response = await self.hub.client.patch(
            f"{CONNECTIONS}/archive", json=fields, headers=self.admin
        )
        assert response.status_code == 200, response.text


async def _setup(hub: Hub, router: respx.MockRouter, *, prefix: str = "ASN") -> Setup:
    admin = await hub.make_key("admin")
    printer = await hub.make_key("print")
    await configure_default(hub, admin, HOST_A)
    await make_connection(hub, admin, "archive", HOST_B, prefix=prefix)
    s = Setup(hub, admin, printer)
    router.route(host=HOST_A.removeprefix("https://")).mock(side_effect=s.default.handler)
    router.route(host=HOST_B.removeprefix("https://")).mock(side_effect=s.archive.handler)
    router.route(host=HOST_C.removeprefix("https://")).mock(side_effect=s.default.handler)
    return s


async def confirmation_row(connection: str) -> AsnPrefixConfirmation | None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as session:
        return await session.get(AsnPrefixConfirmation, connection)


# ------------------------------------------------------------------------- the check itself
async def test_match(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item("ASN"))
    response = await s.check()
    assert response.status_code == 200
    body = response.json()
    assert (body["configured"], body["expected"], body["state"]) == ("ASN", "ASN", "match")
    assert body["confirmed"] is False  # nothing was confirmed; a match needs none
    checked = datetime.fromisoformat(body["checked_at"])  # the badge says "checked 2 min ago"
    assert checked.tzinfo is not None and abs(datetime.now(UTC) - checked) < timedelta(seconds=30)


async def test_mismatch_names_both_values(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item("SPK"))
    body = (await s.check()).json()
    assert (body["configured"], body["expected"], body["state"]) == ("ASN", "SPK", "mismatch")
    assert body["confirmed"] is False


async def test_prefix_set_in_the_database_is_expected(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router, prefix="SPK")
    s.archive.serve_item(item("SPK"))
    body = (await s.check("archive")).json()
    assert (body["configured"], body["expected"], body["state"]) == ("SPK", "SPK", "match")
    s.archive.serve_item(item("DOC"))
    assert (await s.check("archive")).json()["state"] == "mismatch"


async def test_null_without_named_variable_means_default_asn(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(None))  # not set in the admin, the variable is not named
    body = (await s.check()).json()
    assert (body["expected"], body["state"]) == ("ASN", "match")
    await s.set_default_prefix("DOC")
    body = (await s.check()).json()
    assert (body["configured"], body["expected"], body["state"]) == ("DOC", "ASN", "mismatch")


async def test_cannot_be_checked_when_the_variable_is_named(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))  # the value lives in the environment
    body = (await s.check()).json()
    assert (body["configured"], body["expected"], body["state"]) == (
        "ASN",
        None,
        "cannot_be_checked",
    )


@pytest.mark.parametrize("status", [403, 404])
async def test_cannot_be_checked_on_403_or_missing_key(
    hub: Hub, router: respx.MockRouter, status: int
) -> None:
    s = await _setup(hub, router)
    s.default.status = status  # the token may not view the configuration / an older Paperless
    assert (await s.check()).json()["state"] == "cannot_be_checked"
    s.default.status = 200
    s.default.serve_item({"id": 1})  # the key is missing
    body = (await s.check()).json()
    assert (body["expected"], body["state"]) == (None, "cannot_be_checked")


async def test_cannot_be_checked_when_the_answer_is_no_text(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(7))  # not a string: nothing is known about what Paperless reads
    body = (await s.check()).json()
    assert (body["expected"], body["state"], body["mismatch_kind"]) == (
        None,
        "cannot_be_checked",
        None,
    )  # never "match"


@pytest.mark.parametrize(
    "unwritable",
    [
        "A SN",  # a space: the hub never writes one
        "ÄSN",  # not ASCII
        "Q" * 40,  # longer than the longest prefix of a connection (32)
        "Q" * 5000,
        "‮ASN",  # a control character of the writing direction
        "  ",  # only blanks, but a text: not the built-in default
    ],
)
async def test_a_prefix_paperless_reports_that_the_hub_cannot_write_is_a_mismatch(
    hub: Hub, router: respx.MockRouter, unwritable: str
) -> None:
    """The configured prefix is 1 to 32 visible ASCII characters, so it can never equal such a
    text: it is a definite mismatch, not "cannot be checked". ``expected`` stays ``null`` (the
    foreign text is not echoed) and the UI tells the case by ``mismatch_kind``, a typed field."""
    s = await _setup(hub, router)
    s.default.serve_item(item(unwritable))
    response = await s.check()
    assert response.status_code == 200 and len(response.text) < 500
    body = response.json()
    assert (body["state"], body["expected"], body["mismatch_kind"]) == (
        "mismatch",
        None,
        "not_writable",
    )
    assert body["confirmed"] is False
    refused = await s.confirm()  # never confirmable
    assert (refused.status_code, _code(refused)) == (422, "asn_prefix_mismatch")
    assert await confirmation_row("default") is None


async def test_the_kind_of_a_mismatch_is_only_given_for_a_mismatch(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item("SPK"))
    assert (await s.check()).json()["mismatch_kind"] == "different"
    s.default.serve_item(item("ASN"))
    assert (await s.check()).json()["mismatch_kind"] is None
    s.default.serve_item(item(None, named=True))
    assert (await s.check()).json()["mismatch_kind"] is None


async def test_expected_is_bounded_at_the_service_whatever_the_client_returns(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)

    async def huge(_self: PaperlessClient, **_kw: Any) -> str:
        return "Q" * 10_000

    monkeypatch.setattr(PaperlessClient, "barcode_prefix", huge)
    response = await s.check()
    assert response.status_code == 200 and len(response.text) < 500
    body = response.json()
    assert (body["expected"], body["state"], body["mismatch_kind"]) == (
        None,
        "mismatch",
        "not_writable",
    )


async def test_foreign_text_is_data_and_never_logged(
    hub: Hub, router: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    s = await _setup(hub, router)
    caplog.set_level(logging.DEBUG)
    s.default.serve_item(item(FOREIGN))
    mismatch = await s.check()
    assert mismatch.json()["expected"] == FOREIGN  # shown to the person, as data
    assert (await s.confirm()).status_code == 422  # refused: a mismatch
    s.default.serve_item(item(FOREIGN + "x" * 100))  # too long for a prefix: dropped
    assert (await s.check()).json()["expected"] is None
    assert FOREIGN not in caplog.text


@pytest.mark.parametrize("failure", ["status", "network", "token"])
async def test_paperless_down_is_502_fixed_text(
    hub: Hub, router: respx.MockRouter, failure: str, caplog: pytest.LogCaptureFixture
) -> None:
    s = await _setup(hub, router)
    caplog.set_level(logging.DEBUG)
    if failure == "status":
        s.default.status = 503
    elif failure == "network":
        s.default.network_error = True
    else:
        s.default.status = 401
    response = await s.check()
    assert response.status_code == 502
    assert response.json()["detail"] == {
        "error_code": "integration_lookup_failed",
        "error_message": FIXED_502,
        "error_detail": None,
    }
    assert CANARY not in response.text and "example.invalid" not in response.text
    assert CANARY not in caplog.text


async def test_a_paperless_that_hangs_is_bounded_and_answers_the_fixed_text(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)
    monkeypatch.setattr(service, "PREFIX_READ_DEADLINE_S", 0.2)
    release = asyncio.Event()

    async def hold(_request: httpx.Request) -> None:
        await release.wait()

    s.default.on_request = hold
    try:
        # Bounded by the deadline of the read, not by the release: both answers come while
        # Paperless is still held shut. That order is the proof; the hang bound is no duration.
        async with asyncio.timeout(HANG_BOUND_S):
            checked = await s.check()
            confirmed = await s.confirm()
        assert not release.is_set()
    finally:
        release.set()
    for response in (checked, confirmed):
        assert response.status_code == 502 and _code(response) == "integration_lookup_failed"
    assert await confirmation_row("default") is None


async def test_unknown_connection_is_404(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    for response in (await s.check("nope"), await s.confirm("nope")):
        assert (response.status_code, _code(response)) == (404, "paperless_connection_not_found")


async def test_a_connection_without_address_is_503_and_stores_nothing(hub: Hub) -> None:
    printer = await hub.make_key("print")  # ``default`` of a fresh hub has no address
    check = await hub.client.get(f"{CONNECTIONS}/default/prefix-check", headers=printer)
    confirm = await hub.client.post(
        f"{CONNECTIONS}/default/prefix-confirmation", json={"prefix": "ASN"}, headers=printer
    )
    assert (check.status_code, confirm.status_code) == (503, 503)
    assert await confirmation_row("default") is None


# ------------------------------------------------------------------ scopes, audit, one function
async def test_requires_print_scope(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    for scope in ("read", "inbox"):
        key = await hub.make_key(scope)
        assert (await s.check(key=key)).status_code == 403, scope
        assert (await s.confirm(key=key)).status_code == 403, scope
    anonymous = await hub.client.get(s.url("prefix-check"))
    assert anonymous.status_code == 401
    unsigned = await hub.client.post(s.url("prefix-confirmation"), json={"prefix": "ASN"})
    assert unsigned.status_code == 401
    assert not s.default.requests and await confirmation_row("default") is None
    admin_ok = await s.check(key=s.admin)  # a higher scope passes as for the other print routes
    assert admin_ok.status_code == 200


async def test_confirmation_is_audited_and_needs_print_scope(
    hub: Hub, router: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    caplog.set_level(logging.INFO)
    read_key = await hub.make_key("read")
    assert (await s.confirm(key=read_key)).status_code == 403
    assert (await s.confirm()).status_code == 200
    lines = [r.getMessage() for r in caplog.records if r.name == "app.asn.audit"]
    assert len(lines) == 1
    assert lines[0].startswith("ASN admin: prefix confirmed connection=default")
    assert lines[0].split(" by=")[0] == "ASN admin: prefix confirmed connection=default"
    assert CANARY not in caplog.text and "example.invalid" not in caplog.text


async def test_the_route_and_the_job_use_one_function(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    assert (await s.confirm()).status_code == 200
    import app.db.engine as engine_module

    holder = hub.app.state.paperless_connections
    async with engine_module.async_session() as session:
        direct = await service.prefix_check(session, holder, "default")
    routed = (await s.check()).json()
    answered = direct.model_dump(mode="json")
    assert {k: v for k, v in answered.items() if k != "checked_at"} == {
        k: v for k, v in routed.items() if k != "checked_at"
    }
    assert answered["confirmed"] is True


async def test_the_job_gate_refuses_a_mismatch_and_an_unconfirmed_unknown_prefix(
    hub: Hub, router: respx.MockRouter
) -> None:
    import app.db.engine as engine_module

    s = await _setup(hub, router)
    holder = hub.app.state.paperless_connections

    async def gate() -> str:
        async with engine_module.async_session() as session:
            try:
                return (await service.require_prefix_confirmed(session, holder, "default")).state
            except AsnApiError as error:
                return error.code

    s.default.serve_item(item("ASN"))
    assert await gate() == "match"
    s.default.serve_item(item("SPK"))
    assert await gate() == "asn_prefix_mismatch"
    s.default.serve_item(item(None, named=True))
    assert await gate() == "asn_prefix_unconfirmed"
    assert (await s.confirm()).status_code == 200
    assert await gate() == "cannot_be_checked"  # confirmed: the job may go on
    assert ERRORS["asn_prefix_mismatch"][0] == 422 and ERRORS["asn_prefix_unconfirmed"][0] == 409
    s.default.serve_item(item("A SN"))  # a prefix the hub cannot write is no unknown: a mismatch
    assert await gate() == "asn_prefix_mismatch"


async def test_the_result_for_the_job_carries_the_address_key(
    hub: Hub, router: respx.MockRouter
) -> None:
    """Task 28 builds the label text from ``configured`` of this result and compares the pair
    (prefix, address key) once more where it reserves (review I3)."""
    import app.db.engine as engine_module
    from app.asn.connections import address_key_text

    s = await _setup(hub, router)
    holder = hub.app.state.paperless_connections
    async with engine_module.async_session() as session:
        got = await service.require_prefix_confirmed(session, holder, "default")
    assert (got.configured, got.state) == ("ASN", "match")
    assert got.address_key == address_key_text(HOST_A) != ""
    assert got.check.configured == got.configured and got.check.state == got.state
    assert holder.prefix_snapshot("default") == (got.configured, got.address_key)
    with pytest.raises(AttributeError):  # frozen: the job cannot rewrite what it was told
        got.configured = "OTHER"  # type: ignore[misc]
    assert s.default.requests  # one Paperless read made it


async def test_a_prefix_edit_or_an_address_change_after_the_check_is_asn_prefix_changed(
    hub: Hub, router: respx.MockRouter
) -> None:
    """The window between the check and the reservation is the whole job (taken_among, the wait
    for the write lock): the job asserts the pair again, synchronously, where it reserves."""
    import app.db.engine as engine_module

    s = await _setup(hub, router)
    holder = hub.app.state.paperless_connections
    async with engine_module.async_session() as session:
        got = await service.require_prefix_confirmed(session, holder, "default")
    service.ensure_prefix_unchanged(holder, "default", got)  # nothing changed: passes
    await s.set_default_prefix("DOC")  # the person edits the prefix
    with pytest.raises(AsnApiError) as edited:
        service.ensure_prefix_unchanged(holder, "default", got)
    assert edited.value.code == "asn_prefix_changed"
    await s.set_default_prefix("ASN")  # back to the same pair: it is the checked one again
    service.ensure_prefix_unchanged(holder, "default", got)
    await configure_default(hub, s.admin, HOST_C)  # another address
    with pytest.raises(AsnApiError) as moved:
        service.ensure_prefix_unchanged(holder, "default", got)
    assert moved.value.code == "asn_prefix_changed"
    assert ERRORS["asn_prefix_changed"][0] == 409


# ------------------------------------------------------------------------- the confirmation
async def test_confirmation_is_stored_per_connection_and_prefix(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router, prefix="SPK")
    s.default.serve_item(item(None, named=True))
    s.archive.serve_item(item(None, named=True))
    response = await s.confirm("default", "ASN")
    assert response.status_code == 200
    body = response.json()
    assert (body["configured"], body["expected"], body["state"], body["confirmed"]) == (
        "ASN",
        None,
        "cannot_be_checked",
        True,
    )
    assert (await s.check("default")).json()["confirmed"] is True
    assert (await s.check("archive")).json()["confirmed"] is False  # another connection
    row = await confirmation_row("default")
    assert row is not None and row.prefix == "ASN" and row.address_key
    from app.asn.connections import address_key_text

    assert row.address_key == address_key_text(HOST_A)  # exactly the key of the address
    assert await confirmation_row("archive") is None
    assert (await s.confirm("archive", "SPK")).json()["confirmed"] is True
    assert (await s.check("default")).json()["confirmed"] is True  # each its own


async def test_prefix_change_invalidates_the_confirmation(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    s.archive.serve_item(item(None, named=True))
    assert (await s.confirm("default", "ASN")).json()["confirmed"] is True
    assert (await s.confirm("archive", "ASN")).json()["confirmed"] is True
    await s.set_default_prefix("DOC")
    await s.patch_archive(prefix="DOC")
    assert (await s.check("default")).json()["confirmed"] is False
    assert (await s.check("archive")).json()["confirmed"] is False
    assert (await s.confirm("default", "DOC")).json()["confirmed"] is True  # a new one counts
    await s.set_default_prefix("ASN")  # and back: the row says DOC, the prefix says ASN
    assert (await s.check("default")).json()["confirmed"] is False


async def test_a_changed_default_address_invalidates_the_confirmation(
    hub: Hub, router: respx.MockRouter
) -> None:
    """The address of ``default`` changes through the settings store, where no hook can delete a
    row: the confirmation records the address key it was given for and counts only while that is
    the current one (an environment change reaches the same comparison)."""
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    assert (await s.confirm()).json()["confirmed"] is True
    typed = HOST_A.replace("paperless-a.example.invalid", "PAPERLESS-A.Example.Invalid") + "/"
    await configure_default(hub, s.admin, typed)  # the same place, typed differently
    assert (await s.check()).json()["confirmed"] is True  # the key is what counts, not the text
    await configure_default(hub, s.admin, HOST_C)  # another Paperless
    assert (await s.check()).json()["confirmed"] is False
    await configure_default(hub, s.admin, HOST_A + "/sub")  # a sub-path is another place
    assert (await s.check()).json()["confirmed"] is False


async def test_default_address_away_and_back_needs_a_new_confirmation(
    hub: Hub, router: respx.MockRouter
) -> None:
    """A check that sees another address deletes the row, as the edit of a table connection does
    (spec 10.7): the Paperless at the first address may have changed its variable meanwhile."""
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    assert (await s.confirm()).json()["confirmed"] is True
    await configure_default(hub, s.admin, HOST_C)
    assert (await s.check()).json()["confirmed"] is False
    assert await confirmation_row("default") is None  # gone, not only not counted
    await configure_default(hub, s.admin, HOST_A)  # and back
    assert (await s.check()).json()["confirmed"] is False
    assert (await s.confirm()).json()["confirmed"] is True  # a new one counts again


async def test_a_round_trip_of_default_that_no_check_saw_keeps_the_row_the_documented_gap(
    hub: Hub, router: respx.MockRouter
) -> None:
    """The one case left open, documented on the route and on the user page: the address of
    ``default`` is edited in the settings store, where nothing deletes a row. When nobody asks the
    check between the move and the move back, the row is still there and it is again exactly the
    prefix at exactly the address the person confirmed."""
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    assert (await s.confirm()).json()["confirmed"] is True
    await configure_default(hub, s.admin, HOST_C)
    await configure_default(hub, s.admin, HOST_A)  # no check in between
    assert (await s.check()).json()["confirmed"] is True


async def test_the_post_carries_the_prefix_the_person_saw(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    stale = await s.confirm("default", "OLD")  # the person looked at another prefix
    assert stale.status_code == 409, stale.text
    assert _code(stale) == "asn_prefix_changed"
    assert stale.json()["detail"]["error_message"] == ERRORS["asn_prefix_changed"][1]
    assert "OLD" not in stale.text and "ASN" not in stale.text  # fixed text, no value
    assert await confirmation_row("default") is None
    missing = await s.confirm("default", None)
    assert missing.status_code == 422
    assert await confirmation_row("default") is None


async def test_a_prefix_that_changes_while_paperless_is_read_is_refused(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))

    async def change(_request: httpx.Request) -> None:
        s.default.on_request = None
        await s.set_default_prefix("DOC")  # the person's prefix moves under the read

    s.default.on_request = change
    response = await s.confirm("default", "ASN")
    assert response.status_code == 409, response.text
    assert _code(response) == "asn_prefix_changed"
    assert await confirmation_row("default") is None  # never a confirmation of another value
    await s.set_default_prefix("ASN")
    s.default.on_request = change
    checked = await s.check()
    assert checked.status_code == 409, checked.text
    assert _code(checked) == "asn_prefix_changed"


@pytest.mark.parametrize("call", ["check", "confirm"])
async def test_a_swap_of_the_client_while_paperless_is_read_is_refused(
    hub: Hub, router: respx.MockRouter, call: str
) -> None:
    """A timeout (or token, or address) edit retires the client that is being asked: the answer
    would come from a client that no longer is the connection's (review M5)."""
    s = await _setup(hub, router)
    s.archive.serve_item(item(None, named=True))

    async def swap(_request: httpx.Request) -> None:
        s.archive.on_request = None
        await s.patch_archive(timeout=45)

    s.archive.on_request = swap
    response = await (s.check("archive") if call == "check" else s.confirm("archive", "ASN"))
    assert response.status_code == 409, response.text
    assert _code(response) == "asn_prefix_changed"
    assert await confirmation_row("archive") is None


def _edit_while_waiting_for_the_lock(
    monkeypatch: pytest.MonkeyPatch, before: Callable[[], Awaitable[None]]
) -> None:
    """Run ``before`` in the wait for the write lock of the confirmation (once), the way another
    request that lands there would."""
    from app.repositories.write_lock import write_transaction as real

    done = {"yes": False}

    @asynccontextmanager
    async def waiting(session: AsyncSession) -> AsyncIterator[None]:
        if not done["yes"]:
            done["yes"] = True
            await before()
        async with real(session):
            yield

    monkeypatch.setattr(service, "write_transaction", waiting)


async def test_the_confirmation_asserts_the_pair_again_under_the_write_lock(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wait for the write lock is an ``await``: an edit of the prefix that lands in it must
    not leave a row and the answer ``confirmed: true`` for a configuration that is gone (M1)."""
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    _edit_while_waiting_for_the_lock(monkeypatch, lambda: s.set_default_prefix("DOC"))
    response = await s.confirm("default", "ASN")
    assert response.status_code == 409, response.text
    assert _code(response) == "asn_prefix_changed"
    assert await confirmation_row("default") is None
    await s.set_default_prefix("ASN")
    assert (await s.confirm("default", "ASN")).json()["confirmed"] is True


async def test_a_connection_deleted_between_the_read_and_the_write_is_404(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)
    s.archive.serve_item(item(None, named=True))

    async def delete_it() -> None:
        gone = await hub.client.delete(f"{CONNECTIONS}/archive", headers=s.admin)
        assert gone.status_code in (200, 204), gone.text

    _edit_while_waiting_for_the_lock(monkeypatch, delete_it)
    response = await s.confirm("archive", "ASN")
    assert (response.status_code, _code(response)) == (404, "paperless_connection_not_found")
    assert await confirmation_row("archive") is None


async def test_a_prefix_over_32_characters_in_the_body_is_422_and_paperless_is_not_asked(
    hub: Hub, router: respx.MockRouter
) -> None:
    """The longest prefix of a connection is 32 characters, so a longer text is no prefix: a
    validation error, not "changed meanwhile" (review N3)."""
    from app.schemas.asn import PREFIX_INPUT_MAX

    assert PREFIX_INPUT_MAX == client_module.PREFIX_MAX == 32
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    for prefix in ("Q" * 33, "Q" * 64):
        response = await s.confirm("default", prefix)
        assert response.status_code == 422, response.text
    assert not s.default.requests
    assert (await s.confirm("default", "ASN")).status_code == 200


async def test_a_mismatch_can_never_be_confirmed_away(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    assert (await s.confirm()).json()["confirmed"] is True  # confirmed while unreadable
    s.default.serve_item(item("SPK"))  # then Paperless can be read, and it says another prefix
    body = (await s.check()).json()
    assert (body["state"], body["confirmed"]) == ("mismatch", False)  # the row does not count
    refused = await s.confirm()
    assert refused.status_code == 422, refused.text
    assert _code(refused) == "asn_prefix_mismatch"
    assert refused.json()["detail"]["error_message"] == ERRORS["asn_prefix_mismatch"][1]
    assert "SPK" not in refused.text  # fixed text; the values are in the check, not the refusal
    assert (await s.check()).json()["confirmed"] is False


async def test_confirming_a_match_stores_nothing_and_says_so(
    hub: Hub, router: respx.MockRouter
) -> None:
    """A ``match`` needs no confirmation and the person was never asked the question: the POST
    stores nothing and the answer says ``confirmed: false``. A row of that moment would count
    again the day the variable is named and Paperless cannot be read (review I2 a)."""
    s = await _setup(hub, router)
    s.default.serve_item(item("ASN"))
    response = await s.confirm()
    body = response.json()
    assert response.status_code == 200
    assert (body["state"], body["confirmed"]) == ("match", False)
    assert await confirmation_row("default") is None
    s.default.serve_item(item(None, named=True))  # later the variable is named
    later = (await s.check()).json()
    assert (later["state"], later["confirmed"]) == ("cannot_be_checked", False)
    import app.db.engine as engine_module

    holder = hub.app.state.paperless_connections
    async with engine_module.async_session() as session:
        with pytest.raises(AsnApiError) as refused:
            await service.require_prefix_confirmed(session, holder, "default")
    assert refused.value.code == "asn_prefix_unconfirmed"


@pytest.mark.parametrize("seen", ["match", "mismatch", "not_writable"])
async def test_a_check_that_sees_a_readable_answer_deletes_the_confirmation(
    hub: Hub, router: respx.MockRouter, seen: str
) -> None:
    """A confirmation was given for an unreadable prefix. When a later check reads the prefix
    (match or mismatch), the row is deleted: the token that later loses the right to read the
    configuration does not bring back a confirmation the hub saw to be wrong (review I2 b)."""
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    assert (await s.confirm()).json()["confirmed"] is True
    s.default.serve_item(item({"match": "ASN", "mismatch": "SPK", "not_writable": "A SN"}[seen]))
    assert (await s.check()).json()["confirmed"] is False
    assert await confirmation_row("default") is None  # deleted, not only not counted
    s.default.status = 403  # the token loses the right to read the configuration
    back = (await s.check()).json()
    assert (back["state"], back["confirmed"]) == ("cannot_be_checked", False)
    s.default.status = 200
    s.default.serve_item(item(None, named=True))
    assert (await s.check()).json()["confirmed"] is False  # it has to be asked again


async def test_the_same_confirmation_twice_changes_nothing_but_the_time(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.default.serve_item(item(None, named=True))
    assert (await s.confirm()).status_code == 200
    first = await confirmation_row("default")
    assert (await s.confirm()).status_code == 200
    second = await confirmation_row("default")
    assert first is not None and second is not None
    assert (second.prefix, second.address_key) == (first.prefix, first.address_key)


@pytest.mark.parametrize("failure", ["status", "network"])
async def test_confirmation_paperless_error_stores_nothing(
    hub: Hub, router: respx.MockRouter, failure: str
) -> None:
    s = await _setup(hub, router)
    if failure == "status":
        s.default.status = 500
    else:
        s.default.network_error = True
    response = await s.confirm()
    assert response.status_code == 502 and _code(response) == "integration_lookup_failed"
    assert await confirmation_row("default") is None
    s.default.status, s.default.network_error = 200, False
    s.default.serve_item(item(None, named=True))
    assert (await s.confirm()).status_code == 200  # and the next try goes through


async def test_confirmation_write_db_error_leaves_state_unchanged(
    router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running_hub(raise_app_exceptions=False) as hub:
        s = await _setup(hub, router)
        s.default.serve_item(item(None, named=True))
        assert (await s.confirm("default", "ASN")).status_code == 200
        before = await confirmation_row("default")
        assert before is not None
        real_commit = AsyncSession.commit
        fail = {"on": False}

        async def after_the_read(_request: httpx.Request) -> None:
            fail["on"] = True  # from here on the commit of a write fails

        async def broken(self: AsyncSession) -> None:
            # Only the commit that carries the confirmation fails (a row to insert or to change):
            # the commits that merely end a read transaction go through.
            if fail["on"] and (self.new or self.dirty):
                raise OperationalError("statement", {}, Exception("disk full"))
            await real_commit(self)

        s.default.on_request = after_the_read
        monkeypatch.setattr(AsyncSession, "commit", broken)
        response = await s.confirm("default", "ASN")  # the same confirmation again fails to write
        fail["on"] = False
        s.default.on_request = None
        assert response.status_code == 500 and "disk full" not in response.text
        after = await confirmation_row("default")
        assert after is not None
        assert (after.prefix, after.address_key, after.confirmed_at) == (
            before.prefix,
            before.address_key,
            before.confirmed_at,
        )
        assert (await s.check()).json()["confirmed"] is True  # the earlier row still counts
        assert (await s.confirm("default", "ASN")).json()["confirmed"] is True


# ------------------------------------------------------------- Paperless is read outside locks
class _Gate:
    """A stand-in for the lookup gate that counts entries and the most that were inside."""

    def __init__(self) -> None:
        self.entered = 0
        self.now = 0
        self.most = 0

    async def __aenter__(self) -> None:
        self.entered += 1
        self.now += 1
        self.most = max(self.most, self.now)

    async def __aexit__(self, *_exc: object) -> None:
        self.now -= 1


async def test_the_read_takes_a_gate_slot(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)
    gate = _Gate()
    monkeypatch.setattr(client_module, "lookup_gate", lambda: gate)
    assert (await s.check()).status_code == 200
    assert (await s.confirm()).status_code == 200
    assert gate.entered == len(s.default.requests) == 2 and gate.most == 1


async def test_a_saturated_gate_is_asn_busy_after_a_bounded_wait_and_paperless_is_not_asked(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Paperless was never asked, so the answer must not say "Paperless did not answer" (M3)."""
    s = await _setup(hub, router)
    monkeypatch.setattr(service, "PREFIX_GATE_WAIT_S", 0.2)
    monkeypatch.setattr(client_module, "lookup_gate", lambda: asyncio.Semaphore(0))  # all taken
    async with asyncio.timeout(
        HANG_BOUND_S
    ):  # every slot is taken for ever: only the bound ends it
        checked = await s.check()
        confirmed = await s.confirm()
    for response in (checked, confirmed):
        assert (response.status_code, _code(response)) == (409, "asn_busy"), response.text
    assert not s.default.requests
    assert await confirmation_row("default") is None


async def test_the_wait_for_the_gate_does_not_count_into_the_read_deadline(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)
    monkeypatch.setattr(service, "PREFIX_READ_DEADLINE_S", 0.5)
    monkeypatch.setattr(service, "PREFIX_GATE_WAIT_S", 5.0, raising=False)
    gate = asyncio.Semaphore(0)
    monkeypatch.setattr(client_module, "lookup_gate", lambda: gate)
    asyncio.get_running_loop().call_later(
        1.0, gate.release
    )  # a slot frees after twice the deadline
    response = await s.check()
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "match" and len(s.default.requests) == 1


@pytest.mark.parametrize("call", ["check", "confirm"])
async def test_no_transaction_is_open_while_paperless_is_read(
    hub: Hub, router: respx.MockRouter, call: str
) -> None:
    """A route's authentication leaves a read transaction on its session; the service ends it
    before the request (ADR 0069, rule 3: nothing waits for Paperless while it holds a pooled
    connection)."""
    import app.db.engine as engine_module

    s = await _setup(hub, router)
    holder = hub.app.state.paperless_connections
    seen: list[bool] = []
    async with engine_module.async_session() as session:

        async def peek(_request: httpx.Request) -> None:
            seen.append(session.in_transaction())

        s.default.on_request = peek
        await session.execute(select(AsnPrefixConfirmation))  # as the authentication did
        assert session.in_transaction()
        if call == "check":
            await service.prefix_check(session, holder, "default")
        else:
            await service.confirm_prefix(session, holder, "default", "ASN", actor="tester")
    assert seen == [False]
