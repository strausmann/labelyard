# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Paperless read client (1.9.0 P4, #151, spec 10.1, 10.5 and 10.8).

Every host, token and number is invented. The answers are shaped like the ones the spike
(Task 21) saw on paperless-ngx 3.6.3 (``tests/fixtures/integrations/paperless/``); the fixture
pages hold 100 and 148 rows, so a test re-cuts the numbers into the 1000-row pages the client
asks for.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import time
import traceback
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from app.integrations.paperless import client as client_module
from app.integrations.paperless.client import (
    PaperlessClient,
    PaperlessDocumentsChangedError,
    PaperlessUnavailableError,
    TooManyDocumentsError,
)
from app.services import lookup_gate
from app.services.errors import LookupFailedError

BASE = "https://paperless.example.invalid"
EVIL = "https://evil.example.invalid"
TOKEN = "tok-canary-0123456789abcdef-invented"
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "integrations" / "paperless"
PAGE = 1000
ASN_MAX = 4_294_967_295


def fx(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


FIXTURE_ASNS = [
    row["archive_serial_number"]
    for name in ("documents_page_1.json", "documents_last_page.json")
    for row in fx(name)["results"]
]
BIG = FIXTURE_ASNS + list(range(1001, 2001))
"""1148 numbers: two pages of 1000 and 148 rows."""


def cut(asns: list[int], page: int, **over: Any) -> dict[str, Any]:
    """The answer Paperless gives for ``page`` of ``asns`` at 1000 rows a page."""
    chunk = asns[(page - 1) * PAGE : page * PAGE]
    body: dict[str, Any] = {
        "count": len(asns),
        "next": None,
        "previous": None,
        "results": [{"archive_serial_number": a} for a in chunk],
    }
    body.update(over)
    return body


def page_of(request: httpx.Request) -> int:
    return int(request.url.params.get("page", "1"))


def serve(router: respx.MockRouter, asns: list[int], **over: Any) -> respx.Route:
    """The documents list over ``asns`` (only the filtered, ordered list)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=cut(asns, page_of(request), **over))

    return router.get(BASE + "/api/documents/").mock(side_effect=handler)


def full_fake(router: respx.MockRouter, asns: list[int] = BIG) -> respx.Route:
    """Every route the client reads, as a Paperless that answers all of them."""

    def handler(request: httpx.Request) -> httpx.Response:
        path, q = request.url.path, request.url.params
        if path == "/api/documents/next_asn/":
            return httpx.Response(200, json=max(asns) + 1)
        if path == "/api/documents/":
            if "archive_serial_number__isnull" not in q:
                return httpx.Response(200, json=cut([1] * len(asns), 1, results=[{"id": 1}]))
            if q.get("ordering", "").startswith("-"):
                return httpx.Response(200, json=cut(sorted(asns)[::-1][:1], 1, count=len(asns)))
            return httpx.Response(200, json=cut(asns, page_of(request)))
        if path == "/api/config/":
            return httpx.Response(200, json=fx("config_prefix_default.json"))
        if path == "/api/ui_settings/":
            return httpx.Response(200, json={"user": {"is_superuser": True}})
        if path == "/api/statistics/":
            return httpx.Response(200, json={"documents_total": len(asns)})
        return httpx.Response(404)

    return router.route(host="paperless.example.invalid").mock(side_effect=handler)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as r:
        yield r


@pytest.fixture
async def make() -> AsyncIterator[Callable[..., PaperlessClient]]:
    made: list[PaperlessClient] = []

    def factory(timeout: float = 5.0, **kw: Any) -> PaperlessClient:
        c = PaperlessClient(BASE, TOKEN, timeout, **kw)
        made.append(c)
        return c

    yield factory
    for c in made:
        await c.aclose()


def queries(route: respx.Route) -> list[dict[str, str]]:
    return [dict(call.request.url.params) for call in route.calls]


# -- the assigned numbers ----------------------------------------------------------------


async def test_assigned_asns_pages_until_exhausted(router, make) -> None:
    route = serve(router, BIG)
    assert await make().assigned_asns() == frozenset(BIG)
    assert [q["page"] for q in queries(route)] == ["1", "2"]


async def test_the_fixture_numbers_are_read_whole(router, make) -> None:
    serve(router, FIXTURE_ASNS)
    found = await make().assigned_asns()
    assert found == frozenset(FIXTURE_ASNS)
    assert len(found) == 148


async def test_an_empty_archive_is_an_empty_set(router, make) -> None:
    router.get(BASE + "/api/documents/").respond(200, json=fx("documents_empty.json"))
    assert await make().assigned_asns() == frozenset()


async def test_request_has_fields_filter_ordering_and_no_content(router, make) -> None:
    route = serve(router, BIG)
    await make().assigned_asns()
    for call, page in zip(route.calls, ("1", "2"), strict=True):
        request = call.request
        assert request.method == "GET"
        assert request.url.path == "/api/documents/"
        assert dict(request.url.params) == {
            "archive_serial_number__isnull": "false",
            "fields": "archive_serial_number",
            "ordering": "archive_serial_number",
            "page_size": "1000",
            "page": page,
        }
        assert b"content" not in request.url.query
        assert request.headers["authorization"] == f"Token {TOKEN}"
        assert request.headers["accept-encoding"] == "identity"


async def test_cap_exceeded_raises_too_many_documents_not_partial_set(router, make) -> None:
    route = serve(router, BIG, count=100_001)
    with pytest.raises(TooManyDocumentsError):
        await make().assigned_asns()
    assert route.call_count == 1  # decided from the first answer


async def test_a_smaller_cap_is_honoured(router, make) -> None:
    serve(router, BIG)
    with pytest.raises(TooManyDocumentsError):
        await make().assigned_asns(cap=1147)
    assert len(await make().assigned_asns(cap=1148)) == 1148


async def test_cap_is_decided_from_the_first_count_before_more_pages(router, make) -> None:
    route = serve(router, BIG, count=250_000)
    with pytest.raises(TooManyDocumentsError):
        await make().assigned_asns()
    assert [q["page"] for q in queries(route)] == ["1"]


def test_the_two_errors_are_distinct_and_unavailable_maps_to_a_failed_lookup() -> None:
    assert not issubclass(TooManyDocumentsError, PaperlessUnavailableError)
    assert issubclass(PaperlessUnavailableError, LookupFailedError)
    assert issubclass(PaperlessDocumentsChangedError, PaperlessUnavailableError)


async def test_page_size_is_1000_and_a_clamped_or_short_answer_is_an_error(router, make) -> None:
    # Paperless falls back to 25 rows on a bad page_size and says nothing.
    serve(router, BIG, results=[{"archive_serial_number": a} for a in BIG[:25]])
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_a_short_last_page_is_an_error(router, make) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = cut(BIG, page_of(request))
        if page_of(request) == 2:
            body["results"] = body["results"][:-1]
        return httpx.Response(200, json=body)

    router.get(BASE + "/api/documents/").mock(side_effect=handler)
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_a_page_with_more_rows_than_the_count_leaves_is_an_error(router, make) -> None:
    serve(router, FIXTURE_ASNS, count=100)  # says 100, brings 148
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_a_count_that_is_too_high_is_an_error_not_a_partial_set(router, make) -> None:
    serve(router, FIXTURE_ASNS, count=1500)  # says 1500, page 1 brings 148
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


@pytest.mark.parametrize("count", ["148", 148.0, True, None, -1, [], {}])
async def test_a_count_of_the_wrong_type_or_sign_is_an_error(router, make, count) -> None:
    serve(router, FIXTURE_ASNS, count=count)
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


@pytest.mark.parametrize(
    "row",
    [
        {"archive_serial_number": "5"},
        {"archive_serial_number": None},
        {"archive_serial_number": True},
        {"archive_serial_number": -1},
        {"archive_serial_number": ASN_MAX + 1},
        {"archive_serial_number": 10**30},
        {"archive_serial_number": 1.5},
        {"id": 3},
        "5",
        5,
        None,
    ],
)
async def test_a_row_that_is_not_a_valid_asn_is_an_error(router, make, row) -> None:
    serve(
        router, [1, 2, 3], results=[{"archive_serial_number": 1}, row, {"archive_serial_number": 9}]
    )
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


@pytest.mark.parametrize("body", [[], "text", None, 7, {"count": 0}, {"count": 0, "results": "x"}])
async def test_an_answer_of_the_wrong_shape_is_an_error(router, make, body) -> None:
    router.get(BASE + "/api/documents/").respond(200, content=json.dumps(body).encode())
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_the_smallest_and_largest_asn_are_valid(router, make) -> None:
    serve(router, [0, 7, ASN_MAX])
    assert await make().assigned_asns() == frozenset({0, 7, ASN_MAX})


async def test_an_all_key_in_the_answer_is_ignored(router, make) -> None:
    router.get(BASE + "/api/documents/").respond(
        200, json=fx("documents_page_api_v9_with_all.json")
    )
    assert await make().assigned_asns() == frozenset({3, 5, 8})  # not the ids 11, 12, 13


async def test_next_link_is_never_followed(router, make) -> None:
    evil = router.get(url__startswith=EVIL).respond(200, json=cut(BIG, 2))
    route = serve(router, BIG, next=f"{EVIL}/api/documents/?page=2")
    assert await make().assigned_asns() == frozenset(BIG)
    assert not evil.called
    assert all(call.request.url.host == "paperless.example.invalid" for call in route.calls)


async def test_unsorted_answer_is_refused(router, make) -> None:
    # An unknown ordering is silently ignored by Paperless: the rows come in another order.
    serve(router, [1, 2, 3], results=[{"archive_serial_number": a} for a in (3, 1, 2)])
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_a_duplicate_number_is_refused(router, make) -> None:
    serve(router, [1, 2, 3], results=[{"archive_serial_number": a} for a in (1, 2, 2)])
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_a_second_page_that_does_not_continue_the_first_is_refused(router, make) -> None:
    # An endless, repeating upstream: every page is the same 1000 rows.
    route = serve(router, list(range(1, 1001)) * 3)
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()
    assert route.call_count == 2  # stops at the first page that does not continue


async def test_the_number_of_pages_has_a_fixed_upper_bound(router, make) -> None:
    route = serve(router, list(range(100_000)))
    assert len(await make().assigned_asns()) == 100_000
    assert route.call_count == 100  # ceil(count / 1000) and never one more


async def test_a_count_that_changes_while_paging_gets_one_full_re_read(router, make) -> None:
    reads = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if page_of(request) == 1:
            reads["n"] += 1
        body = cut(BIG, page_of(request))
        if reads["n"] == 1 and page_of(request) == 2:
            body["count"] += 1  # a document arrived between page 1 and 2
        return httpx.Response(200, json=body)

    route = router.get(BASE + "/api/documents/").mock(side_effect=handler)
    assert await make().assigned_asns() == frozenset(BIG)
    assert [q["page"] for q in queries(route)] == ["1", "2", "1", "2"]


async def test_a_count_that_keeps_changing_is_an_explicit_error(router, make) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = cut(BIG, page_of(request))
        if page_of(request) == 2:
            body["count"] += 1
        return httpx.Response(200, json=body)

    route = router.get(BASE + "/api/documents/").mock(side_effect=handler)
    with pytest.raises(PaperlessDocumentsChangedError):
        await make().assigned_asns()
    assert route.call_count == 4  # one read and one re-read, never a third


async def test_a_page_that_vanished_while_paging_is_the_same_change(router, make) -> None:
    reads = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if page_of(request) == 1:
            reads["n"] += 1
        if reads["n"] == 1 and page_of(request) == 2:
            return httpx.Response(404, json={"detail": "Invalid page."})
        return httpx.Response(200, json=cut(BIG, page_of(request)))

    router.get(BASE + "/api/documents/").mock(side_effect=handler)
    assert await make().assigned_asns() == frozenset(BIG)


async def test_a_404_on_the_first_page_is_unavailable_not_a_change(router, make) -> None:
    route = router.get(BASE + "/api/documents/").respond(404, json={"detail": "Not found."})
    with pytest.raises(PaperlessUnavailableError) as caught:
        await make().assigned_asns()
    assert not isinstance(caught.value, PaperlessDocumentsChangedError)
    assert route.call_count == 1


async def test_a_cap_below_zero_is_a_programming_error(make) -> None:
    with pytest.raises(ValueError):
        await make().assigned_asns(cap=-1)


# -- the highest and the next number -----------------------------------------------------


async def test_highest_reads_one_row_descending(router, make) -> None:
    route = router.get(BASE + "/api/documents/").respond(200, json=fx("documents_highest.json"))
    assert await make().highest_asn() == 150
    assert route.call_count == 1
    assert queries(route) == [
        {
            "archive_serial_number__isnull": "false",
            "fields": "archive_serial_number",
            "ordering": "-archive_serial_number",
            "page_size": "1",
        }
    ]


async def test_highest_of_an_empty_archive_is_none(router, make) -> None:
    router.get(BASE + "/api/documents/").respond(200, json=fx("documents_empty.json"))
    assert await make().highest_asn() is None


async def test_highest_within_range_adds_range_filters(router, make) -> None:
    route = router.get(BASE + "/api/documents/").respond(
        200,
        json={
            "count": 1,
            "next": None,
            "previous": None,
            "results": [{"archive_serial_number": 107}],
        },
    )
    assert await make().highest_asn(within=(100, 20000)) == 107
    q = queries(route)[0]
    assert q["archive_serial_number__gte"] == "100"
    assert q["archive_serial_number__lte"] == "20000"
    assert q["ordering"] == "-archive_serial_number"
    assert q["page_size"] == "1"


async def test_highest_without_a_range_sends_no_range_filter(router, make) -> None:
    route = router.get(BASE + "/api/documents/").respond(200, json=fx("documents_highest.json"))
    await make().highest_asn()
    assert not [k for k in queries(route)[0] if k.endswith(("__gte", "__lte"))]


async def test_a_highest_outside_the_asked_range_is_an_error(router, make) -> None:
    # An older Paperless that ignores the range filter would answer 150 here.
    router.get(BASE + "/api/documents/").respond(200, json=fx("documents_highest.json"))
    with pytest.raises(PaperlessUnavailableError):
        await make().highest_asn(within=(100, 120))


async def test_a_highest_with_more_than_one_row_is_an_error(router, make) -> None:
    router.get(BASE + "/api/documents/").respond(200, json=cut([5, 6, 7], 1))
    with pytest.raises(PaperlessUnavailableError):
        await make().highest_asn()


@pytest.mark.parametrize("within", [(5, 3), (-1, 5), (1, ASN_MAX + 1)])
async def test_a_range_that_is_not_a_range_is_a_programming_error(make, within) -> None:
    with pytest.raises(ValueError):
        await make().highest_asn(within=within)


async def test_next_asn_returns_the_instance_next_number(router, make) -> None:
    route = router.get(BASE + "/api/documents/next_asn/").respond(200, json=fx("next_asn.json"))
    assert await make().next_asn() == 151
    assert route.calls.last.request.method == "GET"


@pytest.mark.parametrize("body", ["151", -3, 0, True, 1.5, None, [151], {"next": 151}, 2**33])
async def test_a_next_asn_that_is_not_a_number_is_an_error(router, make, body) -> None:
    router.get(BASE + "/api/documents/next_asn/").respond(200, content=json.dumps(body).encode())
    with pytest.raises(PaperlessUnavailableError):
        await make().next_asn()


# -- API version -------------------------------------------------------------------------


async def test_every_request_sends_accept_version_10(router, make) -> None:
    route = full_fake(router)
    client = make()
    await client.assigned_asns()
    await client.highest_asn()
    await client.next_asn()
    await client.barcode_prefix()
    await client.visibility()
    assert route.call_count == 6  # two pages, highest, next, config, ui_settings
    for call in route.calls:
        assert call.request.headers["accept"] == "application/json; version=10"


async def test_406_retries_once_without_a_version_and_a_second_406_is_unavailable(
    router, make
) -> None:
    seen: list[str] = []

    def old_paperless(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["accept"])
        if "version" in request.headers["accept"]:
            return httpx.Response(406, json=fx("error_406.json"))
        return httpx.Response(200, json=fx("next_asn.json"))

    router.get(BASE + "/api/documents/next_asn/").mock(side_effect=old_paperless)
    assert await make().next_asn() == 151
    assert seen == ["application/json; version=10", "application/json"]

    router.get(BASE + "/api/documents/next_asn/").respond(406, json=fx("error_406.json"))
    with pytest.raises(PaperlessUnavailableError):
        await make().next_asn()


async def test_a_406_is_retried_once_only(router, make) -> None:
    route = router.get(BASE + "/api/documents/next_asn/").respond(406, json=fx("error_406.json"))
    with pytest.raises(PaperlessUnavailableError):
        await make().next_asn()
    assert route.call_count == 2


# -- errors ------------------------------------------------------------------------------


@pytest.mark.parametrize("status", [401, 403, 404, 406, 429, 500, 502, 503, 302, 204])
@pytest.mark.parametrize("what", ["assigned", "highest", "next"])
async def test_unauthorised_forbidden_406_and_5xx_map_to_unavailable(
    router, make, status, what
) -> None:
    bodies = {401: "error_401.json", 403: "error_403.json", 406: "error_406.json"}
    body = fx(bodies[status]) if status in bodies else None
    router.route(host="paperless.example.invalid").respond(
        status, json=body, headers={"location": f"{EVIL}/x"} if status == 302 else {}
    )
    client = make()
    call = {
        "assigned": client.assigned_asns,
        "highest": client.highest_asn,
        "next": client.next_asn,
    }[what]
    with pytest.raises(PaperlessUnavailableError):
        await call()


async def test_a_500_html_body_is_never_echoed(router, make) -> None:
    html = fx("error_500_body.json")  # a JSON string: the page Django sends
    router.route(host="paperless.example.invalid").respond(500, content=html.encode())
    with pytest.raises(PaperlessUnavailableError) as caught:
        await make().assigned_asns()
    text = f"{caught.value!s} {caught.value!r} {caught.value.args}"
    assert "Server Error" not in text and "doctype" not in text


async def test_an_answer_that_is_not_json_is_unavailable(router, make) -> None:
    router.route(host="paperless.example.invalid").respond(200, content=b"<html>login</html>")
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_an_answer_above_the_size_limit_is_unavailable(router, make) -> None:
    big = json.dumps({"count": 0, "results": [], "pad": "x" * 2_000_000}).encode()
    router.route(host="paperless.example.invalid").respond(200, content=big)
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_a_compressed_answer_is_unavailable(router, make) -> None:
    router.route(host="paperless.example.invalid").respond(
        200, content=gzip.compress(b"{}"), headers={"content-encoding": "gzip"}
    )
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("boom"),
        httpx.ConnectTimeout("slow"),
        httpx.ReadTimeout("slow"),
        httpx.ReadError("cut"),
        httpx.RemoteProtocolError("garbled"),
        httpx.UnsupportedProtocol("ftp"),
    ],
)
async def test_timeout_and_connect_error_map_to_unavailable(router, make, error) -> None:
    router.route(host="paperless.example.invalid").mock(side_effect=error)
    client = make()
    for call in (client.assigned_asns, client.highest_asn, client.next_asn):
        with pytest.raises(PaperlessUnavailableError):
            await call()
    with pytest.raises(PaperlessUnavailableError):
        await client.barcode_prefix()
    with pytest.raises(PaperlessUnavailableError):
        await client.visibility()


async def test_a_redirect_is_not_followed_and_carries_no_token_elsewhere(router, make) -> None:
    evil = router.get(url__startswith=EVIL).respond(200, json=cut(BIG, 1))
    router.get(BASE + "/api/documents/").respond(
        302, headers={"location": f"{EVIL}/api/documents/"}
    )
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()
    assert not evil.called


async def test_a_failed_read_is_not_cached(router, make) -> None:
    route = router.get(BASE + "/api/documents/").respond(500)
    client = make()
    with pytest.raises(PaperlessUnavailableError):
        await client.assigned_asns()
    route.respond(200, json=cut(FIXTURE_ASNS, 1))
    assert await client.assigned_asns() == frozenset(FIXTURE_ASNS)


# -- gate and deadline -------------------------------------------------------------------


class RecordingGate:
    def __init__(self) -> None:
        self.entered = 0
        self.open = 0
        self.most = 0

    async def __aenter__(self) -> None:
        self.entered += 1
        self.open += 1
        self.most = max(self.most, self.open)

    async def __aexit__(self, *exc: object) -> None:
        self.open -= 1


async def test_every_request_takes_a_gate_slot_and_one_deadline(router, make, monkeypatch) -> None:
    gate = RecordingGate()
    monkeypatch.setattr(client_module, "lookup_gate", lambda: gate)
    route = serve(router, BIG)
    await make().assigned_asns()
    assert gate.entered == route.call_count == 2  # one slot per request
    assert gate.most == 1  # never two at once from one read

    # A 406 and its retry are one request: one slot.
    gate.entered = 0
    router.get(BASE + "/api/documents/next_asn/").mock(
        side_effect=[httpx.Response(406), httpx.Response(200, json=151)]
    )
    assert await make().next_asn() == 151
    assert gate.entered == 1


async def test_a_full_gate_runs_into_the_deadline(router, make) -> None:
    full_fake(router)
    gate = lookup_gate.lookup_gate()
    for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
        await gate.acquire()
    try:
        started = time.monotonic()
        with pytest.raises(PaperlessUnavailableError):
            await make(timeout=0.05).next_asn()
        assert time.monotonic() - started < 2
    finally:
        for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
            gate.release()


async def test_a_slow_upstream_and_its_406_retry_share_one_deadline(router, make) -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        if "version" in request.headers["accept"]:
            await asyncio.sleep(0.04)
            return httpx.Response(406)
        await asyncio.sleep(10)
        return httpx.Response(200, json=151)

    router.get(BASE + "/api/documents/next_asn/").mock(side_effect=slow)
    started = time.monotonic()
    with pytest.raises(PaperlessUnavailableError):
        await make(timeout=0.1).next_asn()
    assert time.monotonic() - started < 2


async def test_a_whole_read_has_its_own_overall_deadline(router, make) -> None:
    async def slowish(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.05)
        return httpx.Response(200, json=cut(list(range(5000)), page_of(request)))

    router.get(BASE + "/api/documents/").mock(side_effect=slowish)
    started = time.monotonic()
    with pytest.raises(PaperlessUnavailableError):
        await make(timeout=5.0, read_deadline=0.12).assigned_asns()
    assert time.monotonic() - started < 2


# -- the prefix --------------------------------------------------------------------------


async def test_barcode_prefix_three_cases_and_403(router, make) -> None:
    route = router.get(BASE + "/api/config/")
    client = make()

    route.respond(200, json=fx("config_prefix_in_database.json"))
    assert await client.barcode_prefix() == "SPK"  # set in the Paperless admin

    route.respond(200, json=fx("config_prefix_default.json"))
    assert await client.barcode_prefix() == "ASN"  # null, variable not named: the built-in default

    route.respond(200, json=fx("config_prefix_from_environment.json"))
    assert await client.barcode_prefix() is None  # null, variable named: not readable

    route.respond(403, json=fx("error_403.json"))
    assert await client.barcode_prefix() is None  # the token may not view the configuration


@pytest.mark.parametrize(
    "item",
    [
        {"id": 1},  # the key is missing
        {"id": 1, "barcode_asn_prefix": None},  # null and no list of variables at all
        {"id": 1, "barcode_asn_prefix": None, "externally_configured_variables": "x"},
        {"id": 1, "barcode_asn_prefix": 7},
        {"id": 1, "barcode_asn_prefix": ["ASN"]},
        {"id": 1, "barcode_asn_prefix": "A SN"},
        "item",
        None,
    ],
)
async def test_barcode_prefix_cannot_be_read_from_an_odd_answer(router, make, item) -> None:
    router.get(BASE + "/api/config/").respond(200, json=[item])
    assert await make().barcode_prefix() is None


@pytest.mark.parametrize("body", [[], {}, "x", None, 3])
async def test_barcode_prefix_from_an_answer_of_the_wrong_shape(router, make, body) -> None:
    router.get(BASE + "/api/config/").respond(200, content=json.dumps(body).encode())
    assert await make().barcode_prefix() is None


async def test_an_empty_prefix_in_the_database_falls_back_like_paperless(router, make) -> None:
    # Paperless reads ``barcode_asn_prefix or settings.CONSUMER_ASN_BARCODE_PREFIX``.
    item = dict(fx("config_prefix_default.json")[0], barcode_asn_prefix="")
    router.get(BASE + "/api/config/").respond(200, json=[item])
    assert await make().barcode_prefix() == "ASN"


@pytest.mark.parametrize("status", [401, 406, 500, 503])
async def test_barcode_prefix_other_failures_are_unavailable(router, make, status) -> None:
    router.get(BASE + "/api/config/").respond(status)
    with pytest.raises(PaperlessUnavailableError):
        await make().barcode_prefix()


# -- visibility --------------------------------------------------------------------------


def visibility_fake(
    router: respx.MockRouter,
    *,
    ui: tuple[int, Any] = (200, {"user": {"is_superuser": False}}),
    stats: tuple[int, Any] = (200, {"documents_total": 10}),
    count: int = 9,
) -> dict[str, respx.Route]:
    return {
        "ui": router.get(BASE + "/api/ui_settings/").respond(
            ui[0], content=json.dumps(ui[1]).encode()
        ),
        "stats": router.get(BASE + "/api/statistics/").respond(
            stats[0], content=json.dumps(stats[1]).encode()
        ),
        "list": router.get(BASE + "/api/documents/").respond(
            200, json={"count": count, "next": None, "previous": None, "results": [{"id": 4}]}
        ),
    }


async def test_visibility_ok_hidden_and_unverified(router, make) -> None:
    # A superuser sees everything; nothing else is asked.
    routes = visibility_fake(router, ui=(200, {"user": {"is_superuser": True}}))
    assert await make().visibility() == "ok"
    assert not routes["stats"].called and not routes["list"].called

    # Global statistics count more documents than the list shows: proven to hide documents.
    visibility_fake(router)
    assert await make().visibility() == "hidden_documents"

    # Equal counts prove nothing (without a global right both numbers are filtered alike).
    visibility_fake(router, count=10)
    assert await make().visibility() == "unverified"


async def test_visibility_without_the_settings_right_asks_the_statistics(router, make) -> None:
    visibility_fake(router, ui=(403, fx("error_403.json")))
    assert await make().visibility() == "hidden_documents"
    visibility_fake(router, ui=(403, fx("error_403.json")), count=10)
    assert await make().visibility() == "unverified"


async def test_the_unfiltered_visibility_calls_ask_for_one_id_only(router, make) -> None:
    routes = visibility_fake(router)
    await make().visibility()
    assert queries(routes["list"]) == [{"page_size": "1", "fields": "id"}]


@pytest.mark.parametrize(
    "stats",
    [
        (403, {}),
        (404, {}),
        (200, {}),
        (200, {"documents_total": "10"}),
        (200, {"documents_total": True}),
        (200, {"documents_total": -1}),
        (200, []),
        (200, None),
    ],
)
async def test_visibility_that_cannot_be_decided_is_unverified(router, make, stats) -> None:
    visibility_fake(router, ui=(403, fx("error_403.json")), stats=stats)
    assert await make().visibility() == "unverified"


@pytest.mark.parametrize(
    "ui", [(200, {"user": {"is_superuser": "yes"}}), (200, []), (200, {}), (404, {})]
)
async def test_a_superuser_flag_that_is_not_true_asks_the_statistics(router, make, ui) -> None:
    visibility_fake(router, ui=ui)
    assert await make().visibility() == "hidden_documents"


async def test_a_list_count_above_the_statistics_proves_nothing(router, make) -> None:
    visibility_fake(router, count=12)
    assert await make().visibility() == "unverified"


@pytest.mark.parametrize("status", [401, 500])
async def test_visibility_with_a_broken_connection_is_unavailable(router, make, status) -> None:
    router.get(BASE + "/api/ui_settings/").respond(status)
    with pytest.raises(PaperlessUnavailableError):
        await make().visibility()


# -- the token, and only GET --------------------------------------------------------------


async def test_token_never_in_errors_or_logs(router, make, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    failures: list[BaseException] = []

    async def collect(call: Callable[[], Any]) -> None:
        try:
            await call()
        except BaseException as exc:  # the canary looks at every kind of failure
            failures.append(exc)

    client = make()
    for status in (401, 403, 406, 500):
        router.route(host="paperless.example.invalid").respond(status)
        await collect(client.assigned_asns)
        await collect(client.next_asn)
    router.route(host="paperless.example.invalid").mock(side_effect=httpx.ConnectError("boom"))
    await collect(client.assigned_asns)
    router.route(host="paperless.example.invalid").mock(side_effect=httpx.ReadTimeout("slow"))
    await collect(client.highest_asn)
    full_fake(router)
    await client.assigned_asns()

    assert failures
    for exc in failures:
        assert isinstance(exc, PaperlessUnavailableError)
        rendered = "".join(traceback.format_exception(exc))
        for text in (str(exc), repr(exc), repr(exc.args), rendered):
            assert TOKEN not in text
        assert exc.__cause__ is None and exc.__context__ is None
    assert TOKEN not in caplog.text
    assert TOKEN not in repr(client) and TOKEN not in str(client)
    assert BASE in repr(client)


async def test_client_issues_only_get_requests(router, make) -> None:
    full_fake(router)
    client = make()
    await client.assigned_asns()
    await client.highest_asn()
    await client.highest_asn(within=(1, 5000))
    await client.next_asn()
    await client.barcode_prefix()
    await client.visibility()
    assert router.calls.call_count > 6
    assert {call.request.method for call in router.calls} == {"GET"}


async def test_the_token_is_sent_to_the_connection_host_only(router, make) -> None:
    full_fake(router)
    await make().assigned_asns()
    assert {call.request.url.host for call in router.calls} == {"paperless.example.invalid"}


@pytest.mark.parametrize(
    "typed",
    [BASE, BASE + "/", BASE + "/api", BASE + "/api/"],
)
async def test_a_typed_api_root_is_dropped_like_the_probe_does(router, typed) -> None:
    route = serve(router, FIXTURE_ASNS)
    client = PaperlessClient(typed, TOKEN, 5.0)
    try:
        await client.assigned_asns()
    finally:
        await client.aclose()
    assert route.calls.last.request.url.path == "/api/documents/"


# -- the cache ---------------------------------------------------------------------------


async def test_cache_expires_after_thirty_seconds(router, make) -> None:
    clock = Clock()
    route = serve(router, BIG)
    client = make(clock=clock)
    await client.assigned_asns()
    assert route.call_count == 2

    clock.now += 29.9
    await client.assigned_asns()
    assert route.call_count == 2  # still the same burst

    clock.now += 0.1  # 30.0 s after the read
    await client.assigned_asns()
    assert route.call_count == 4  # read again


async def test_cache_is_not_shared_between_clients(router, make) -> None:
    route = serve(router, BIG)
    await make().assigned_asns()
    await make().assigned_asns()
    assert route.call_count == 4


async def test_a_cached_set_still_obeys_a_smaller_cap(router, make) -> None:
    serve(router, BIG)
    client = make()
    await client.assigned_asns()
    with pytest.raises(TooManyDocumentsError):
        await client.assigned_asns(cap=10)


async def test_concurrent_reads_in_one_burst_share_one_read(router, make) -> None:
    route = serve(router, BIG)
    client = make()
    first, second, third = await asyncio.gather(
        client.assigned_asns(), client.assigned_asns(), client.assigned_asns()
    )
    assert first == second == third == frozenset(BIG)
    assert route.call_count == 2


# -- the open decision on the trash ------------------------------------------------------


def test_the_client_has_no_trash_method_and_names_the_open_decision() -> None:
    """Spec 10.8 is an open operator decision: nothing reads ``/api/trash/``, a comment says why."""
    source = Path(client_module.__file__).read_text()
    assert "10.8" in source
    assert not [name for name in dir(PaperlessClient) if "trash" in name.lower()]
    # The only paths the client ever builds:
    paths = {
        "/api/documents/",
        "/api/documents/next_asn/",
        "/api/config/",
        "/api/ui_settings/",
        "/api/statistics/",
    }
    quoted = {part for part in source.split('"') if part.startswith("/api/")}
    assert quoted == paths
