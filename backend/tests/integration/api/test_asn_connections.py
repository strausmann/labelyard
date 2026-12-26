# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Paperless connection API (1.9.0 P4, #151, spec 10.7, ADR 0083).

The tokens of these connections are in practice Paperless superuser tokens, so most of this file
is about what must never leave the hub. Hosts and tokens are invented.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
import respx
from app.asn.audit import AUDIT_LOGGER
from app.asn.connections import MAX_CONNECTIONS
from app.models.asn import PaperlessConnection
from app.security.secret_box import secret_box_from_settings
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.api.asn_support import (
    CANARY,
    CONNECTIONS,
    HOST_A,
    HOST_B,
    HOST_C,
    OTHER,
    body,
    dumps,
    fake_paperless,
    make_connection,
    make_series,
    reserve,
)
from tests.integration.api.inbox_support import Hub, running_hub

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as running:
        yield running


async def _admin(hub: Hub) -> dict[str, str]:
    return await hub.make_key("admin")


async def _rows() -> list[PaperlessConnection]:
    import app.db.engine as engine_module

    async with engine_module.async_session() as session:
        return list((await session.execute(select(PaperlessConnection))).scalars())


def _code(response: httpx.Response) -> str:
    return str(response.json()["detail"]["error_code"])


# ---------------------------------------------------------------------------------- the list
async def test_default_connection_listed_first_without_token(hub: Hub) -> None:
    admin = await _admin(hub)
    printer = await hub.make_key("print")
    await make_connection(hub, admin, "archive", HOST_B)
    await make_connection(hub, admin, "business", HOST_C)
    response = await hub.client.get(CONNECTIONS, headers=printer)
    assert response.status_code == 200, response.text
    rows = response.json()
    assert [r["id"] for r in rows] == ["default", "archive", "business"]
    for row in rows:
        assert set(row) == {
            "id", "name", "prefix", "state", "visibility", "series_count", "address_shared",
        }  # fmt: skip
    assert rows[0]["state"] == "not_configured"
    assert CANARY not in response.text
    assert "example.invalid" not in response.text  # no address in the list a print key reads


async def test_the_print_list_shows_nothing_of_a_failed_probe(hub: Hub) -> None:
    admin = await _admin(hub)
    printer = await hub.make_key("print")
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        router.route(host="paperless-b.example.invalid").mock(
            side_effect=httpx.ConnectError("no route to paperless-b.example.invalid")
        )
        first = await hub.client.get(CONNECTIONS, headers=printer)  # answers at once: checking
        assert next(r for r in first.json() if r["id"] == "archive")["state"] == "checking"
        await hub.app.state.paperless_connections.idle()
        response = await hub.client.get(CONNECTIONS, headers=printer)
    row = next(r for r in response.json() if r["id"] == "archive")
    assert row["state"] == "not_reachable"
    assert "paperless-b" not in response.text
    assert "detail" not in row


async def test_connection_without_series_lists_none_and_is_not_an_error(hub: Hub) -> None:
    admin = await _admin(hub)
    printer = await hub.make_key("print")
    await make_connection(hub, admin, "archive", HOST_B)
    for connection in ("default", "archive"):
        response = await hub.client.get(f"{CONNECTIONS}/{connection}/series", headers=printer)
        assert response.status_code == 200
        assert response.json() == []
    rows = (await hub.client.get(CONNECTIONS, headers=printer)).json()
    assert [r["series_count"] for r in rows] == [0, 0]


async def test_the_series_count_is_per_connection(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    await make_series(hub, admin, "archive")
    await make_series(hub, admin, "archive", marker="OTH", range_from=1, range_to=100)
    rows = {r["id"]: r for r in (await hub.client.get(CONNECTIONS, headers=admin)).json()}
    assert rows["archive"]["series_count"] == 2
    assert rows["default"]["series_count"] == 0


async def test_default_connection_prefix_comes_from_the_asn_prefix_setting(hub: Hub) -> None:
    admin = await _admin(hub)
    first = (await hub.client.get(f"{CONNECTIONS}/default", headers=admin)).json()
    assert first["prefix"] == "ASN"
    saved = await hub.client.put(
        "/api/v1/settings",
        json={"values": {"integrations.paperless.asn_prefix": "DOC"}},
        headers=admin,
    )
    assert saved.status_code == 200
    second = (await hub.client.get(f"{CONNECTIONS}/default", headers=admin)).json()
    assert second["prefix"] == "DOC"
    assert second["editable"] is False


async def test_stale_days_is_per_connection_and_the_default_reads_the_setting(hub: Hub) -> None:
    admin = await _admin(hub)
    created = await make_connection(hub, admin, "archive", HOST_B, stale_days=45)
    assert created["stale_days"] == 45
    default = (await hub.client.get(f"{CONNECTIONS}/default", headers=admin)).json()
    assert default["stale_days"] == 30
    await hub.client.put(
        "/api/v1/settings",
        json={"values": {"integrations.paperless.asn_stale_days": 90}},
        headers=admin,
    )
    holder = hub.app.state.paperless_connections
    assert holder.stale_days("default") == 90
    assert holder.stale_days("archive") == 45
    patched = await hub.client.patch(
        f"{CONNECTIONS}/archive", json={"stale_days": 10}, headers=admin
    )
    assert patched.json()["stale_days"] == 10
    assert holder.stale_days("archive") == 10


# ------------------------------------------------------------------------------ the secrets
async def test_create_connection_seals_token_and_never_returns_it(hub: Hub) -> None:
    admin = await _admin(hub)
    response = await hub.client.post(CONNECTIONS, json=body("archive", HOST_B), headers=admin)
    assert response.status_code == 201
    assert CANARY not in dumps(response)
    assert response.json()["token_state"] == "ok"
    (row,) = await _rows()
    assert row.token.startswith("v1.") and CANARY not in row.token
    from app.config import get_settings

    assert row.reveal_token(secret_box_from_settings(get_settings())) == CANARY
    assert CANARY not in repr(row)
    for path in (
        f"{CONNECTIONS}/archive",
        CONNECTIONS,
        "/api/v1/settings",
        "/api/v1/settings/export",
    ):
        got = await hub.client.get(path, headers=admin)
        assert CANARY not in dumps(got), path


async def test_token_never_in_response_logs_or_errors(
    hub: Hub, caplog: pytest.LogCaptureFixture
) -> None:
    """A canary token through every route, in success and in failure: it is not in any answer
    (headers and body), any log line, any audit entry, or the OpenAPI document."""
    caplog.set_level(logging.DEBUG)
    admin = await _admin(hub)
    printer = await hub.make_key("print")
    answers: list[httpx.Response] = []

    async def call(method: str, path: str, **kw: Any) -> httpx.Response:
        response = await hub.client.request(method, path, **kw)
        answers.append(response)
        return response

    with respx.mock(assert_all_called=False) as router:
        fake_paperless(router, HOST_B, CANARY)
        fake_paperless(router, HOST_C, OTHER)
        await call("POST", CONNECTIONS, json=body("archive", HOST_B), headers=admin)
        await call("GET", CONNECTIONS, headers=printer)
        await call("GET", f"{CONNECTIONS}/archive", headers=admin)
        await call("POST", f"{CONNECTIONS}/archive/probe", headers=admin)
        await call("POST", f"{CONNECTIONS}/archive/probe", json={"token": CANARY}, headers=admin)
        await call(
            "PATCH", f"{CONNECTIONS}/archive", json={"token": CANARY, "name": "N"}, headers=admin
        )
        # failures, with the canary in the request
        await call("POST", CONNECTIONS, json=body("archive", HOST_B), headers=admin)  # exists
        await call("POST", CONNECTIONS, json=body("default", HOST_B), headers=admin)  # reserved
        await call("POST", CONNECTIONS, json=body("bad", "ftp://x.example.invalid"), headers=admin)
        await call("POST", CONNECTIONS, json=body("bad", HOST_C, token=CANARY + "é"), headers=admin)
        await call("POST", CONNECTIONS, json=body("big", HOST_C, token=CANARY * 400), headers=admin)
        await call(
            "POST", CONNECTIONS, json={**body("w", HOST_C), "token": [CANARY]}, headers=admin
        )
        await call("POST", CONNECTIONS, json={**body("w", HOST_C), CANARY: CANARY}, headers=admin)
        await call(
            "POST", CONNECTIONS, content=b'{"token": "' + CANARY.encode() + b'"', headers=admin
        )
        await call("PATCH", f"{CONNECTIONS}/archive", json={"url": HOST_C}, headers=admin)
        await call("PATCH", f"{CONNECTIONS}/nothing", json={"token": CANARY}, headers=admin)
        await call("PATCH", f"{CONNECTIONS}/archive", json={"token": 5}, headers=admin)
        await call("POST", f"{CONNECTIONS}/archive/probe", json={"url": HOST_C}, headers=admin)
        await call("POST", f"{CONNECTIONS}/archive/probe", json={"token": [CANARY]}, headers=admin)
        await call("POST", CONNECTIONS, json=body("x", HOST_C), headers=printer)  # 403
        await call("POST", f"{CONNECTIONS}/archive/series", json={"name": CANARY}, headers=admin)
        # The paths of the fix round: the state answers at once and the probe runs behind it;
        # typed values; the default with a token of its own; the series errors with detail.
        holder = hub.app.state.paperless_connections
        await call("GET", CONNECTIONS, headers=printer)  # checking
        await holder.idle()
        await call("GET", CONNECTIONS, headers=printer)  # the result
        await call("GET", f"{CONNECTIONS}/archive", headers=admin)
        typed = {"token": CANARY, "timeout": 3}
        await call("POST", f"{CONNECTIONS}/archive/probe", json=typed, headers=admin)
        await call(
            "POST",
            f"{CONNECTIONS}/archive/probe",
            json={"url": HOST_C, "token": CANARY},
            headers=admin,
        )
        await call(
            "PUT",
            "/api/v1/settings",
            json={
                "values": {
                    "integrations.paperless.url": HOST_C,
                    "integrations.paperless.token": CANARY,
                    "integrations.paperless.name": "Mine",
                }
            },
            headers=admin,
        )
        await call("GET", f"{CONNECTIONS}/default", headers=admin)  # checking
        await holder.idle()
        await call("GET", f"{CONNECTIONS}/default", headers=admin)
        await call("GET", CONNECTIONS, headers=printer)
        await call("POST", f"{CONNECTIONS}/default/probe", headers=admin)
        first = await call(
            "POST",
            f"{CONNECTIONS}/archive/series",
            json={"name": "One", "marker": "ONE", "range_from": 1, "range_to": 100, "padding": 5},
            headers=admin,
        )
        assert first.status_code == 201
        await call(  # an overlap names the other series
            "POST",
            f"{CONNECTIONS}/archive/series",
            json={"name": "Two", "marker": "TWO", "range_from": 50, "range_to": 150, "padding": 5},
            headers=admin,
        )
        await call(
            "PATCH",
            f"{CONNECTIONS}/archive/series/{first.json()['id']}",
            json={"range_to": 0},
            headers=admin,
        )
        await call("DELETE", f"{CONNECTIONS}/archive/series/{first.json()['id']}", headers=admin)
        await call("DELETE", f"{CONNECTIONS}/archive", headers=admin)
        await call("GET", "/openapi.json")
    assert any(a.status_code == 422 for a in answers)
    assert any(a.status_code == 403 for a in answers)
    for answer in answers:
        assert CANARY not in dumps(answer), (answer.request.method, answer.request.url.path)
    assert CANARY not in caplog.text
    assert OTHER not in caplog.text


async def test_a_validation_error_names_field_paths_and_repeats_no_input(hub: Hub) -> None:
    admin = await _admin(hub)
    long_url = "https://example.invalid/" + "p" * 3000
    response = await hub.client.post(
        CONNECTIONS, json=body("archive", long_url, token=CANARY), headers=admin
    )
    assert response.status_code == 422
    assert response.json()["detail"]["error_code"] == "invalid_request"
    assert "ppp" not in response.text and CANARY not in response.text
    wrong = await hub.client.post(
        CONNECTIONS, json={**body("archive", HOST_B), "token": 12345}, headers=admin
    )
    assert wrong.status_code == 422 and "12345" not in wrong.text


async def test_the_openapi_document_marks_the_token_write_only_and_has_no_example(hub: Hub) -> None:
    schema = (await hub.client.get("/openapi.json")).json()
    for name in ("ConnectionCreate", "ConnectionPatch", "ProbeIn"):
        props = schema["components"]["schemas"][name]["properties"]
        assert props["token"]["writeOnly"] is True
        assert "example" not in props["token"] and "examples" not in props["token"]
    for name in ("ConnectionView", "ConnectionDetail", "ProbeAnswer"):
        assert "token" not in schema["components"]["schemas"][name]["properties"]


# ------------------------------------------------------------------------- the address binding
@pytest.mark.parametrize(
    "new_url",
    [
        HOST_C,  # another host
        "http://paperless-b.example.invalid",  # another scheme
        "https://paperless-b.example.invalid:8443",  # another port
        "https://paperless-b.example.invalid/paperless",  # another path
    ],
)
async def test_changing_url_requires_token_again(hub: Hub, new_url: str) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    refused = await hub.client.patch(f"{CONNECTIONS}/archive", json={"url": new_url}, headers=admin)
    assert refused.status_code == 422
    assert _code(refused) == "paperless_token_required"
    (row,) = await _rows()
    assert row.url == HOST_B  # nothing changed
    accepted = await hub.client.patch(
        f"{CONNECTIONS}/archive", json={"url": new_url, "token": OTHER}, headers=admin
    )
    assert accepted.status_code == 200, accepted.text
    (row,) = await _rows()
    assert row.url == new_url.rstrip("/")


@pytest.mark.parametrize(
    "same",
    [
        "https://paperless-b.example.invalid/",
        "HTTPS://Paperless-B.example.invalid:443",
        "https://paperless-b.example.invalid/api",
    ],
)
async def test_the_same_place_written_another_way_needs_no_token(hub: Hub, same: str) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    response = await hub.client.patch(f"{CONNECTIONS}/archive", json={"url": same}, headers=admin)
    assert response.status_code == 200, response.text


async def test_each_connection_probe_sends_only_its_own_token(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "alpha", HOST_A, token=CANARY)
    await make_connection(hub, admin, "beta", HOST_B, token=OTHER)
    with respx.mock(assert_all_called=False) as router:
        seen_a = fake_paperless(router, HOST_A, CANARY)
        seen_b = fake_paperless(router, HOST_B, OTHER)
        one = await hub.client.post(f"{CONNECTIONS}/alpha/probe", headers=admin)
        two = await hub.client.post(f"{CONNECTIONS}/beta/probe", headers=admin)
    assert one.json()["outcome"] == two.json()["outcome"] == "connected"
    assert {r.headers["authorization"] for r in seen_a} == {f"Token {CANARY}"}
    assert {r.headers["authorization"] for r in seen_b} == {f"Token {OTHER}"}


async def test_a_probe_with_unsaved_values_never_sends_the_saved_token_to_a_new_address(
    hub: Hub,
) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B, token=CANARY)
    with respx.mock(assert_all_called=False) as router:
        saved = fake_paperless(router, HOST_B, CANARY)
        elsewhere = fake_paperless(router, HOST_C, OTHER)
        refused = await hub.client.post(
            f"{CONNECTIONS}/archive/probe", json={"url": HOST_C}, headers=admin
        )
        assert refused.status_code == 422
        assert _code(refused) == "paperless_token_required"
        assert elsewhere == [] and saved == []  # nothing was sent anywhere
        typed = await hub.client.post(
            f"{CONNECTIONS}/archive/probe", json={"url": HOST_C, "token": OTHER}, headers=admin
        )
    assert typed.json()["outcome"] == "connected"
    assert {r.headers["authorization"] for r in elsewhere} == {f"Token {OTHER}"}
    assert saved == []  # the saved address never heard of the typed token either
    assert all(CANARY not in r.headers["authorization"] for r in elsewhere)


async def test_a_probe_with_an_unsaved_token_for_the_saved_address_works(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B, token=CANARY)
    with respx.mock(assert_all_called=False) as router:
        fake_paperless(router, HOST_B, OTHER)
        wrong = await hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin)
        right = await hub.client.post(
            f"{CONNECTIONS}/archive/probe", json={"token": OTHER}, headers=admin
        )
    assert wrong.json()["outcome"] == "access_denied"
    assert right.json()["outcome"] == "connected"
    (row,) = await _rows()
    assert (
        row.reveal_token(secret_box_from_settings(__import__("app.config").config.get_settings()))
        == CANARY
    )


async def test_the_default_connection_probes_its_settings_not_a_body(hub: Hub) -> None:
    admin = await _admin(hub)
    none = await hub.client.post(f"{CONNECTIONS}/default/probe", headers=admin)
    assert none.json()["outcome"] == "not_configured"
    refused = await hub.client.post(
        f"{CONNECTIONS}/default/probe", json={"url": HOST_A, "token": CANARY}, headers=admin
    )
    assert refused.status_code == 422
    assert _code(refused) == "paperless_connection_default_in_settings"


# ---------------------------------------------------------------------------------- the probe
@pytest.mark.parametrize(
    ("answer", "outcome"),
    [
        (httpx.Response(200, json={"count": 0, "results": []}), "connected"),
        (httpx.Response(401), "access_denied"),
        (httpx.Response(403), "access_denied"),
        (httpx.ConnectError("no route"), "not_reachable"),
        (httpx.Response(500), "error"),
        (httpx.Response(404), "error"),
    ],
)
async def test_probe_outcomes_connected_access_denied_not_reachable_error(
    hub: Hub, answer: Any, outcome: str
) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        route = router.route(host="paperless-b.example.invalid")
        if isinstance(answer, Exception):
            route.mock(side_effect=answer)
        else:
            route.mock(return_value=answer)
        response = await hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin)
    assert response.status_code == 200
    assert response.json()["outcome"] == outcome
    assert "paperless-b" not in response.text


@pytest.mark.parametrize(
    "error", [httpx.ConnectTimeout("t"), httpx.ReadTimeout("t"), httpx.ConnectError("c")]
)
async def test_probe_timeout_and_connect_error_map_to_not_reachable(
    hub: Hub, error: Exception
) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        router.route(host="paperless-b.example.invalid").mock(side_effect=error)
        response = await hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin)
    assert response.json()["outcome"] == "not_reachable"
    assert response.json()["status"] is None


async def test_probe_reports_the_visibility_warning_without_changing_the_outcome(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        fake_paperless(router, HOST_B, CANARY, superuser=True)
        ok = await hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin)
    with respx.mock(assert_all_called=False) as router:
        fake_paperless(router, HOST_B, CANARY, superuser=False, listed=3, total=5)
        hidden = await hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin)
    with respx.mock(assert_all_called=False) as router:
        fake_paperless(router, HOST_B, CANARY, superuser=False, listed=3, total=3)
        unverified = await hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin)
    assert (ok.json()["outcome"], ok.json()["visibility"]) == ("connected", "ok")
    assert (hidden.json()["outcome"], hidden.json()["visibility"]) == (
        "connected",
        "hidden_documents",
    )
    assert (unverified.json()["outcome"], unverified.json()["visibility"]) == (
        "connected",
        "unverified",
    )
    listed = (await hub.client.get(CONNECTIONS, headers=admin)).json()
    assert next(r for r in listed if r["id"] == "archive")["visibility"] == "unverified"


async def test_a_failed_probe_has_no_visibility(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    with respx.mock(assert_all_called=False) as router:
        router.route(host="paperless-b.example.invalid").mock(return_value=httpx.Response(401))
        response = await hub.client.post(f"{CONNECTIONS}/archive/probe", headers=admin)
    assert response.json()["visibility"] is None


# -------------------------------------------------------------------------- removing, slugs
async def test_connection_with_series_or_reservations_cannot_be_removed(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    series = await make_series(hub, admin, "archive")
    refused = await hub.client.delete(f"{CONNECTIONS}/archive", headers=admin)
    assert (refused.status_code, _code(refused)) == (422, "paperless_connection_in_use")
    await reserve("archive", series["id"], 20105)
    refused = await hub.client.delete(f"{CONNECTIONS}/archive", headers=admin)
    assert _code(refused) == "paperless_connection_in_use"
    assert len(await _rows()) == 1


async def test_a_connection_without_series_or_reservations_is_removed(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    series = await make_series(hub, admin, "archive")
    deleted = await hub.client.delete(f"{CONNECTIONS}/archive/series/{series['id']}", headers=admin)
    assert deleted.status_code == 204
    assert (await hub.client.delete(f"{CONNECTIONS}/archive", headers=admin)).status_code == 204
    assert await _rows() == []
    assert (await hub.client.get(f"{CONNECTIONS}/archive", headers=admin)).status_code == 404


async def test_default_connection_cannot_be_removed(hub: Hub) -> None:
    admin = await _admin(hub)
    refused = await hub.client.delete(f"{CONNECTIONS}/default", headers=admin)
    assert (refused.status_code, _code(refused)) == (422, "paperless_connection_in_use")
    patched = await hub.client.patch(f"{CONNECTIONS}/default", json={"name": "X"}, headers=admin)
    assert _code(patched) == "paperless_connection_default_in_settings"


@pytest.mark.parametrize("slug", ["default", "Default", "DEFAULT"])
async def test_slug_default_is_reserved_and_slugs_are_immutable(hub: Hub, slug: str) -> None:
    admin = await _admin(hub)
    refused = await hub.client.post(CONNECTIONS, json=body(slug, HOST_B), headers=admin)
    assert (refused.status_code, _code(refused)) == (422, "paperless_connection_slug_reserved")
    assert await _rows() == []


async def test_slugs_are_immutable(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    moved = await hub.client.patch(f"{CONNECTIONS}/archive", json={"slug": "other"}, headers=admin)
    assert (moved.status_code, _code(moved)) == (422, "paperless_connection_slug_immutable")
    assert [r.slug for r in await _rows()] == ["archive"]
    same = await hub.client.patch(
        f"{CONNECTIONS}/archive", json={"slug": "archive", "name": "Renamed"}, headers=admin
    )
    assert same.status_code == 200 and same.json()["name"] == "Renamed"


@pytest.mark.parametrize("slug", ["", "1abc", "has space", "UPPER", "a" * 33, "under_score", "ä"])
async def test_a_slug_is_lower_case_letters_digits_and_hyphens(hub: Hub, slug: str) -> None:
    admin = await _admin(hub)
    response = await hub.client.post(CONNECTIONS, json=body(slug, HOST_B), headers=admin)
    assert response.status_code == 422
    assert await _rows() == []


async def test_a_duplicate_slug_is_409_not_500(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    again = await hub.client.post(CONNECTIONS, json=body("archive", HOST_C), headers=admin)
    assert (again.status_code, _code(again)) == (409, "paperless_connection_exists")


async def test_the_number_of_connections_is_limited(hub: Hub) -> None:
    admin = await _admin(hub)
    for n in range(MAX_CONNECTIONS):
        await make_connection(hub, admin, f"c{n}", f"https://p{n}.example.invalid")
    over = await hub.client.post(
        CONNECTIONS, json=body("one-more", "https://over.example.invalid"), headers=admin
    )
    assert (over.status_code, _code(over)) == (422, "paperless_connection_limit")
    assert len(await _rows()) == MAX_CONNECTIONS


@pytest.mark.parametrize(
    "bad",
    [
        {"name": ""},
        {"name": "x" * 65},
        {"url": "ftp://x.example.invalid"},
        {"url": "https://user:pass@x.example.invalid"},
        {"url": ""},
        {"url": "not a url"},
        {"token": ""},
        {"token": "has\nnewline"},
        {"timeout": 0},
        {"timeout": 301},
        {"timeout": True},
        {"prefix": ""},
        {"prefix": "A B"},
        {"prefix": "x" * 33},
        {"stale_days": 0},
        {"stale_days": 4000},
        {"stale_days": True},
    ],
)
async def test_a_field_that_breaks_a_rule_is_refused_without_echo(
    hub: Hub, bad: dict[str, Any]
) -> None:
    admin = await _admin(hub)
    response = await hub.client.post(
        CONNECTIONS, json={**body("archive", HOST_B), **bad}, headers=admin
    )
    assert response.status_code == 422, response.text
    assert await _rows() == []
    assert "pass" not in response.text and "newline" not in response.text


async def test_an_unknown_connection_is_404_everywhere(hub: Hub) -> None:
    admin = await _admin(hub)
    printer = await hub.make_key("print")
    calls: list[tuple[str, str, dict[str, Any]]] = [
        ("GET", f"{CONNECTIONS}/nothing", {"headers": admin}),
        ("PATCH", f"{CONNECTIONS}/nothing", {"headers": admin, "json": {"name": "x"}}),
        ("DELETE", f"{CONNECTIONS}/nothing", {"headers": admin}),
        ("POST", f"{CONNECTIONS}/nothing/probe", {"headers": admin}),
        ("GET", f"{CONNECTIONS}/nothing/series", {"headers": printer}),
    ]
    for method, path, kw in calls:
        response = await hub.client.request(method, path, **kw)
        assert (response.status_code, _code(response)) == (404, "paperless_connection_not_found")


# ---------------------------------------------------------------- one address, one connection
async def test_two_connections_cannot_point_to_the_same_address(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    for same in (
        HOST_B,
        HOST_B + "/",
        "HTTPS://Paperless-B.example.invalid",
        "https://paperless-b.example.invalid:443",
        "http://paperless-b.example.invalid",  # the scheme does not tell two Paperless apart
        "http://paperless-b.example.invalid:80",  # nor the default port of that scheme
        HOST_B + "/api",
    ):
        refused = await hub.client.post(CONNECTIONS, json=body("twin", same), headers=admin)
        assert (refused.status_code, _code(refused)) == (
            422,
            "paperless_connection_address_in_use",
        ), same
    assert [r.slug for r in await _rows()] == ["archive"]


async def test_another_path_or_port_is_another_paperless(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    await make_connection(hub, admin, "second", HOST_B + "/second")
    await make_connection(hub, admin, "third", HOST_B + ":8443")
    assert len(await _rows()) == 3


async def test_a_connection_cannot_point_to_the_address_of_the_default(hub: Hub) -> None:
    admin = await _admin(hub)
    saved = await hub.client.put(
        "/api/v1/settings",
        json={
            "values": {"integrations.paperless.url": HOST_A, "integrations.paperless.token": CANARY}
        },
        headers=admin,
    )
    assert saved.status_code == 200, saved.text
    refused = await hub.client.post(CONNECTIONS, json=body("twin", HOST_A + "/"), headers=admin)
    assert (refused.status_code, _code(refused)) == (422, "paperless_connection_address_in_use")


async def test_an_address_edit_cannot_land_on_another_connection(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    await make_connection(hub, admin, "business", HOST_C)
    refused = await hub.client.patch(
        f"{CONNECTIONS}/business", json={"url": HOST_B, "token": OTHER}, headers=admin
    )
    assert (refused.status_code, _code(refused)) == (422, "paperless_connection_address_in_use")
    assert {r.slug: r.url for r in await _rows()}["business"] == HOST_C
    same = await hub.client.patch(
        f"{CONNECTIONS}/business", json={"url": HOST_C + "/", "name": "B"}, headers=admin
    )
    assert same.status_code == 200  # its own address again is no conflict


async def test_two_creates_of_one_address_at_once_make_one_connection(hub: Hub) -> None:
    admin = await _admin(hub)
    results = await asyncio.gather(
        *(
            hub.client.post(CONNECTIONS, json=body(f"twin{n}", HOST_B), headers=admin)
            for n in range(4)
        )
    )
    codes = sorted(r.status_code for r in results)
    assert codes == [201, 422, 422, 422], [r.text for r in results]
    assert all(
        _code(r) == "paperless_connection_address_in_use" for r in results if r.status_code == 422
    )
    assert len(await _rows()) == 1


async def test_a_settings_change_to_the_address_of_a_connection_is_a_warning_on_both(
    hub: Hub,
) -> None:
    """The settings store has no validation hook for another module's rule, so nothing is
    refused: both connections carry ``address_shared`` until one address changes."""
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    before = (await hub.client.get(CONNECTIONS, headers=admin)).json()
    assert [r["address_shared"] for r in before] == [False, False]
    saved = await hub.client.put(
        "/api/v1/settings",
        json={
            "values": {"integrations.paperless.url": HOST_B, "integrations.paperless.token": OTHER}
        },
        headers=admin,
    )
    assert saved.status_code == 200
    after = (await hub.client.get(CONNECTIONS, headers=admin)).json()
    assert {r["id"]: r["address_shared"] for r in after} == {"default": True, "archive": True}


# -------------------------------------------------------------------- scope, audit, db errors
_WRITES = [
    ("POST", CONNECTIONS, body("x", HOST_C)),
    ("PATCH", f"{CONNECTIONS}/archive", {"name": "N"}),
    ("DELETE", f"{CONNECTIONS}/archive", None),
    ("POST", f"{CONNECTIONS}/archive/probe", None),
    ("GET", f"{CONNECTIONS}/archive", None),
    (
        "POST",
        f"{CONNECTIONS}/archive/series",
        {"name": "n", "range_from": 1, "range_to": 9, "padding": 5},
    ),
    ("PATCH", f"{CONNECTIONS}/archive/series/{'0' * 8}-0000-0000-0000-{'0' * 12}", {"name": "n"}),
    ("DELETE", f"{CONNECTIONS}/archive/series/{'0' * 8}-0000-0000-0000-{'0' * 12}", None),
]


async def test_series_and_connection_writes_are_admin_only_and_audited(
    hub: Hub, caplog: pytest.LogCaptureFixture
) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    for scope in ("read", "print", "inbox"):
        key = await hub.make_key(scope)
        for method, path, payload in _WRITES:
            response = await hub.client.request(method, path, json=payload, headers=key)
            assert response.status_code == 403, (scope, method, path)
    assert [r.slug for r in await _rows()] == ["archive"]  # nothing changed
    list_for_read = await hub.client.get(CONNECTIONS, headers=await hub.make_key("read"))
    assert list_for_read.status_code == 403  # the list is for a key that can print
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    caplog.clear()
    await hub.client.patch(
        f"{CONNECTIONS}/archive", json={"token": CANARY, "name": "N"}, headers=admin
    )
    series = await make_series(hub, admin, "archive")
    await hub.client.patch(
        f"{CONNECTIONS}/archive/series/{series['id']}", json={"marker": "ab"}, headers=admin
    )
    await hub.client.delete(f"{CONNECTIONS}/archive/series/{series['id']}", headers=admin)
    await hub.client.delete(f"{CONNECTIONS}/archive", headers=admin)
    lines = [r.getMessage() for r in caplog.records if r.name == AUDIT_LOGGER]
    assert [line.split(" connection=")[0] for line in lines] == [
        "ASN admin: connection changed",
        "ASN admin: series created",
        "ASN admin: series changed",
        "ASN admin: series deleted",
        "ASN admin: connection deleted",
    ]
    assert all("by=" in line and "connection=archive" in line for line in lines)
    assert "fields=name,token" in lines[0]
    assert "fields=marker" in lines[2]
    assert CANARY not in caplog.text and HOST_B not in caplog.text


async def test_write_db_error_leaves_state_unchanged(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    holder = hub.app.state.paperless_connections
    before_client = holder.client("archive")

    real_commit = AsyncSession.commit
    fail = {"on": True}

    async def broken(self: AsyncSession) -> None:
        if fail["on"] and self.in_transaction():
            raise IntegrityError("statement", {}, Exception("constraint"))
        await real_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", broken)
    created = await hub.client.post(CONNECTIONS, json=body("second", HOST_C), headers=admin)
    patched = await hub.client.patch(
        f"{CONNECTIONS}/archive", json={"name": "Changed"}, headers=admin
    )
    deleted = await hub.client.delete(f"{CONNECTIONS}/archive", headers=admin)
    series = await hub.client.post(
        f"{CONNECTIONS}/archive/series",
        json={"name": "n", "range_from": 1, "range_to": 9, "padding": 5},
        headers=admin,
    )
    fail["on"] = False
    assert created.status_code == 409 and patched.status_code == 409
    assert deleted.status_code == 422 and series.status_code == 409  # never a 500
    assert [r.slug for r in await _rows()] == ["archive"]
    assert [r.name for r in await _rows()] == ["Archive"]
    assert holder.client("archive") is before_client  # no swap happened
    listed = (await hub.client.get(CONNECTIONS, headers=admin)).json()
    assert [r["id"] for r in listed] == ["default", "archive"]
    assert listed[1]["name"] == "Archive" and listed[1]["series_count"] == 0


async def test_a_database_error_that_is_not_an_integrity_error_changes_nothing() -> None:
    async with running_hub(raise_app_exceptions=False) as hub:
        admin = await _admin(hub)
        import app.asn.connections as module

        original = module.PaperlessConnections._address_taken_locked

        async def boom(self: Any, *a: Any, **k: Any) -> bool:
            raise OperationalError("statement", {}, Exception("disk"))

        module.PaperlessConnections._address_taken_locked = boom  # type: ignore[method-assign]
        try:
            response = await hub.client.post(CONNECTIONS, json=body("a", HOST_B), headers=admin)
        finally:
            module.PaperlessConnections._address_taken_locked = original  # type: ignore[method-assign]
        assert response.status_code == 500
        assert await _rows() == []
        assert [r["id"] for r in (await hub.client.get(CONNECTIONS, headers=admin)).json()] == [
            "default"
        ]


async def test_the_lifespan_closes_every_client(hub: Hub) -> None:
    from app.main import create_app, lifespan

    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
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
    inner = create_app()._app
    async with lifespan(inner):  # the same database: the row and the settings are loaded
        holder = inner.state.paperless_connections
        clients = [holder.client("default"), holder.client("archive")]
        assert not any(c._slot.client.is_closed for c in clients)
    assert all(c._slot.client.is_closed for c in clients)
    from app.integrations.paperless.client import PaperlessUnavailableError

    with pytest.raises(PaperlessUnavailableError):
        holder.client("default")


# ------------------------------------------------------------------- the name of the default
NAME_KEY = "integrations.paperless.name"


async def test_the_default_connection_has_the_name_of_its_setting(hub: Hub) -> None:
    """The approved mockup shows a name the person chose ("Family Paperless"), not a fixed word."""
    admin = await _admin(hub)
    printer = await hub.make_key("print")
    first = (await hub.client.get(f"{CONNECTIONS}/default", headers=admin)).json()
    assert (first["id"], first["name"]) == ("default", "Paperless")  # the default of the setting
    saved = await hub.client.put(
        "/api/v1/settings", json={"values": {NAME_KEY: "Family Paperless"}}, headers=admin
    )
    assert saved.status_code == 200, saved.text
    detail = (await hub.client.get(f"{CONNECTIONS}/default", headers=admin)).json()
    assert (detail["id"], detail["name"]) == ("default", "Family Paperless")  # the slug stays
    listed = (await hub.client.get(CONNECTIONS, headers=printer)).json()
    assert [(r["id"], r["name"]) for r in listed] == [("default", "Family Paperless")]


@pytest.mark.parametrize("value", ["", "   ", "x" * 65, 5, "line\nbreak" * 20])
async def test_the_name_of_the_default_is_a_short_text(hub: Hub, value: Any) -> None:
    admin = await _admin(hub)
    refused = await hub.client.put(
        "/api/v1/settings", json={"values": {NAME_KEY: value}}, headers=admin
    )
    assert refused.status_code == 422, refused.text
    detail = (await hub.client.get(f"{CONNECTIONS}/default", headers=admin)).json()
    assert detail["name"] == "Paperless"


async def test_the_name_of_the_default_has_the_limit_of_the_name_of_a_table_connection(
    hub: Hub,
) -> None:
    """One limit for both: what a table connection may be called, the default may be called."""
    admin = await _admin(hub)
    for limit_ok in ("n" * 64,):
        saved = await hub.client.put(
            "/api/v1/settings", json={"values": {NAME_KEY: limit_ok}}, headers=admin
        )
        assert saved.status_code == 200
        created = await hub.client.post(
            CONNECTIONS, json={**body("archive", HOST_B), "name": limit_ok}, headers=admin
        )
        assert created.status_code == 201
    too_long = "n" * 65
    assert (
        await hub.client.put(
            "/api/v1/settings", json={"values": {NAME_KEY: too_long}}, headers=admin
        )
    ).status_code == 422
    assert (
        await hub.client.post(
            CONNECTIONS, json={**body("other", HOST_C), "name": too_long}, headers=admin
        )
    ).status_code == 422
