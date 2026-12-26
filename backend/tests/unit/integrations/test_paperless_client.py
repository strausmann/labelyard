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
import gc
import gzip
import json
import logging
import traceback
from collections.abc import AsyncIterator, Callable, Collection, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from app.integrations.paperless import client as client_module
from app.integrations.paperless.client import (
    PaperlessClient,
    PaperlessUnavailableError,
    TooManyDocumentsError,
)
from app.services import lookup_gate
from app.services.errors import LookupFailedError

from tests.helpers.bounds import ends_near

BASE = "https://paperless.example.invalid"
EVIL = "https://evil.example.invalid"
# Invented; built at runtime from a fake pattern, so no secret-shaped literal sits in the file.
TOKEN = "tok-canary-" + "".join(["0123", "4567", "89ab", "cdef"]) + "-invented"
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


GT = "archive_serial_number__gt"
GTE = "archive_serial_number__gte"
LTE = "archive_serial_number__lte"


def keyset(asns: list[int], request: httpx.Request, **over: Any) -> dict[str, Any]:
    """The answer of a Paperless that honours ``archive_serial_number__gt`` (spike, 3.6.3).

    ``count`` is the number of rows above the cursor (and inside ``__gte``/``__lte`` when they
    are sent), as the spike saw it; the rows are the first 1000 of them in ascending order.
    """
    gt = request.url.params.get(GT)
    gte = request.url.params.get(GTE)
    lte = request.url.params.get(LTE)
    rest = [
        a
        for a in sorted(asns)
        if (gt is None or a > int(gt))
        and (gte is None or a >= int(gte))
        and (lte is None or a <= int(lte))
    ]
    body: dict[str, Any] = {
        "count": len(rest),
        "next": None,
        "previous": None,
        "results": [{"archive_serial_number": a} for a in rest[:PAGE]],
    }
    body.update(over)
    return body


def serve(router: respx.MockRouter, asns: list[int], **over: Any) -> respx.Route:
    """The documents list over ``asns`` (only the filtered, ordered list)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=keyset(asns, request, **over))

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
                return httpx.Response(200, json=cut(sorted(asns)[::-1][:2], 1, count=len(asns)))
            return httpx.Response(200, json=keyset(asns, request))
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
    first, second = queries(route)
    assert GT not in first
    assert second[GT] == str(sorted(BIG)[PAGE - 1])  # the cursor is the last number read
    assert not [q for q in (first, second) if "page" in q]  # never page=N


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
    base = {
        "archive_serial_number__isnull": "false",
        "fields": "archive_serial_number",
        "ordering": "archive_serial_number",
        "page_size": "1000",
    }
    cursors = [None, str(sorted(BIG)[PAGE - 1])]
    for call, cursor in zip(route.calls, cursors, strict=True):
        request = call.request
        assert request.method == "GET"
        assert request.url.path == "/api/documents/"
        assert dict(request.url.params) == base | ({GT: cursor} if cursor else {})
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
    assert route.call_count == 1


def test_the_two_errors_are_distinct_and_unavailable_maps_to_a_failed_lookup() -> None:
    assert not issubclass(TooManyDocumentsError, PaperlessUnavailableError)
    assert issubclass(PaperlessUnavailableError, LookupFailedError)
    assert not hasattr(client_module, "PaperlessDocumentsChangedError")  # no re-read any more


async def test_page_size_is_1000_and_a_clamped_or_short_answer_is_an_error(router, make) -> None:
    # Paperless falls back to 25 rows on a bad page_size and says nothing.
    route = serve(router, BIG, results=[{"archive_serial_number": a} for a in BIG[:25]])
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()
    assert route.call_count == 2  # asked once more, then refused


async def test_a_short_last_page_is_an_error(router, make) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = keyset(BIG, request)
        if GT in request.url.params:
            body["results"] = body["results"][:-1]
        return httpx.Response(200, json=body)

    router.get(BASE + "/api/documents/").mock(side_effect=handler)
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_a_page_whose_count_and_rows_disagree_is_asked_once_more(router, make) -> None:
    # Count and rows of one answer are two queries: they can differ for a moment.
    seen = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["n"] += 1
        body = keyset(BIG, request)
        if seen["n"] == 2:  # the second answer, first try
            body["count"] += 7
        return httpx.Response(200, json=body)

    route = router.get(BASE + "/api/documents/").mock(side_effect=handler)
    assert await make().assigned_asns() == frozenset(BIG)
    assert route.call_count == 3  # first page, second page, the second page again
    assert queries(route)[1] == queries(route)[2]  # the same cursor, never a restart


async def test_a_page_with_more_rows_than_the_count_leaves_is_an_error(router, make) -> None:
    serve(router, FIXTURE_ASNS, count=100)  # says 100, brings 148
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_a_count_that_is_too_high_is_an_error_not_a_partial_set(router, make) -> None:
    serve(router, FIXTURE_ASNS, count=1500)  # says 1500, brings 148
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()


async def test_a_count_that_is_too_low_mid_read_is_an_error(router, make) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = keyset(BIG, request)
        if GT in request.url.params:
            body["count"] = 10  # says 10 are left, brings 148
        return httpx.Response(200, json=body)

    router.get(BASE + "/api/documents/").mock(side_effect=handler)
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


async def test_an_upstream_that_ignores_gt_is_refused_at_once(router, make) -> None:
    # django-filter drops an unknown lookup silently: the same first rows come back again.
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=cut(BIG, 1))

    route = router.get(BASE + "/api/documents/").mock(side_effect=handler)
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()
    assert route.call_count == 2  # no endless loop: the second answer does not move on


async def test_the_number_of_requests_has_a_fixed_upper_bound(router, make) -> None:
    route = serve(router, list(range(100_000)))
    assert len(await make().assigned_asns()) == 100_000
    # 100 full pages and one more that is empty (a full page is never taken for the last);
    # the bound is 102.
    assert route.call_count == 101


async def test_a_multiple_of_1000_costs_one_extra_empty_request(router, make) -> None:
    # count and rows are two queries: with 1000 rows a document may have arrived in between, and
    # the thousandth row of the page is then not the last. Only a short page ends the read.
    route = serve(router, list(range(2000)))
    assert await make().assigned_asns() == frozenset(range(2000))
    assert route.call_count == 3


async def test_a_page_with_fewer_rows_than_the_page_size_ends_the_read(router, make) -> None:
    route = serve(router, list(range(1999)))
    assert len(await make().assigned_asns()) == 1999
    assert route.call_count == 2


async def test_a_never_ending_ascending_upstream_is_stopped(router, make) -> None:
    # Every answer is consistent (1000 rows of 2000 left) and ascends, and it never ends.
    def handler(request: httpx.Request) -> httpx.Response:
        gt = int(request.url.params.get(GT, "-1"))
        rows = [{"archive_serial_number": gt + 1 + i} for i in range(PAGE)]
        return httpx.Response(200, json={"count": 2 * PAGE, "results": rows})

    route = router.get(BASE + "/api/documents/").mock(side_effect=handler)
    with pytest.raises(TooManyDocumentsError):
        await make().assigned_asns()
    assert route.call_count <= 102  # ceil(cap / 1000) + 2

    route.reset()
    with pytest.raises(TooManyDocumentsError):
        await make().assigned_asns(cap=5000)
    assert route.call_count <= 7


async def test_a_read_that_grows_past_the_cap_mid_read_is_refused(router, make) -> None:
    asns = list(range(1500))
    seen = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["n"] += 1
        if seen["n"] == 2:
            asns.extend(range(10_000, 13_000))  # a bulk import during the read
        return httpx.Response(200, json=keyset(asns, request))

    router.get(BASE + "/api/documents/").mock(side_effect=handler)
    with pytest.raises(TooManyDocumentsError):
        await make().assigned_asns(cap=2000)


async def test_a_delete_before_and_an_add_after_the_cursor_loses_no_number(router, make) -> None:
    """The case page=N got wrong: the count stays equal, the rows shift by one."""
    asns = list(BIG)
    seen = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["n"] += 1
        if seen["n"] == 2:  # between the first and the second request
            asns.remove(5)  # before the cursor
            asns.append(50_000)  # after it: the count is the same as before
        return httpx.Response(200, json=keyset(asns, request))

    router.get(BASE + "/api/documents/").mock(side_effect=handler)
    found = await make().assigned_asns()
    assert found >= frozenset(BIG) - {5}  # every number there the whole time
    assert 50_000 in found
    assert 5 in found  # deleted after it was read: stays, the safe side


async def test_a_number_added_below_the_cursor_is_not_seen_and_is_no_error(router, make) -> None:
    """Not a snapshot: a number that arrives behind the cursor during the read is missed.

    The hub's reservations and Paperless, which refuses a duplicate at scan time, cover it.
    """
    asns = list(BIG)
    seen = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["n"] += 1
        if seen["n"] == 2:
            asns.append(101)  # below the cursor (the first page went up to 1852)
        return httpx.Response(200, json=keyset(asns, request))

    router.get(BASE + "/api/documents/").mock(side_effect=handler)
    assert await make().assigned_asns() == frozenset(BIG)


async def test_a_404_is_unavailable(router, make) -> None:
    route = router.get(BASE + "/api/documents/").respond(404, json={"detail": "Not found."})
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns()
    assert route.call_count == 1


async def test_a_cap_below_zero_is_a_programming_error(make) -> None:
    with pytest.raises(ValueError):
        await make().assigned_asns(cap=-1)


# -- the highest and the next number -----------------------------------------------------


async def test_highest_reads_two_rows_descending(router, make) -> None:
    route = router.get(BASE + "/api/documents/").respond(200, json=fx("documents_highest.json"))
    assert await make().highest_asn() == 150
    assert route.call_count == 1
    assert queries(route) == [
        {
            "archive_serial_number__isnull": "false",
            "fields": "archive_serial_number",
            "ordering": "-archive_serial_number",
            "page_size": "2",
        }
    ]


@pytest.mark.parametrize("rows", [[149, 150], [150, 150], [7, 7]])
async def test_an_ignored_ordering_is_noticed_by_the_second_row(router, make, rows) -> None:
    # Paperless ignores an ordering it does not know: the two rows are then not descending.
    body = cut(rows, 1, count=148, results=[{"archive_serial_number": a} for a in rows])
    router.get(BASE + "/api/documents/").respond(200, json=body)
    with pytest.raises(PaperlessUnavailableError):
        await make().highest_asn()


async def test_one_row_is_fine_when_the_count_is_one(router, make) -> None:
    router.get(BASE + "/api/documents/").respond(200, json=cut([42], 1))
    assert await make().highest_asn() == 42


async def test_one_row_of_a_larger_count_is_an_error(router, make) -> None:
    router.get(BASE + "/api/documents/").respond(
        200, json=cut([42], 1, count=9, results=[{"archive_serial_number": 42}])
    )
    with pytest.raises(PaperlessUnavailableError):
        await make().highest_asn()


async def test_highest_of_an_empty_archive_is_none(router, make) -> None:
    router.get(BASE + "/api/documents/").respond(200, json=fx("documents_empty.json"))
    assert await make().highest_asn() is None


async def test_highest_within_range_adds_range_filters(router, make) -> None:
    route = router.get(BASE + "/api/documents/").respond(
        200,
        json={
            "count": 2,
            "next": None,
            "previous": None,
            "results": [{"archive_serial_number": 107}, {"archive_serial_number": 105}],
        },
    )
    assert await make().highest_asn(within=(100, 20000)) == 107
    q = queries(route)[0]
    assert q["archive_serial_number__gte"] == "100"
    assert q["archive_serial_number__lte"] == "20000"
    assert q["ordering"] == "-archive_serial_number"
    assert q["page_size"] == "2"


async def test_highest_without_a_range_sends_no_range_filter(router, make) -> None:
    route = router.get(BASE + "/api/documents/").respond(200, json=fx("documents_highest.json"))
    await make().highest_asn()
    assert not [k for k in queries(route)[0] if k.endswith(("__gte", "__lte"))]


async def test_a_highest_outside_the_asked_range_is_an_error(router, make) -> None:
    # An older Paperless that ignores the range filter would answer 150 here.
    router.get(BASE + "/api/documents/").respond(200, json=fx("documents_highest.json"))
    with pytest.raises(PaperlessUnavailableError):
        await make().highest_asn(within=(100, 120))


async def test_a_highest_with_more_rows_than_asked_is_an_error(router, make) -> None:
    router.get(BASE + "/api/documents/").respond(200, json=cut([7, 6, 5], 1))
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
        # Every slot stays taken: only the deadline can end the wait, and it ends it near 0.05 s.
        async with ends_near(0.05):
            with pytest.raises(PaperlessUnavailableError):
                await make(timeout=0.05).next_asn()
    finally:
        for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
            gate.release()


async def test_a_slow_upstream_and_its_406_retry_share_one_deadline(router, make) -> None:
    never = asyncio.Event()  # the retry would wait for ever: only the shared deadline ends it

    async def slow(request: httpx.Request) -> httpx.Response:
        if "version" in request.headers["accept"]:
            await asyncio.sleep(0.04)
            return httpx.Response(406)
        await never.wait()
        return httpx.Response(200, json=151)

    router.get(BASE + "/api/documents/next_asn/").mock(side_effect=slow)
    async with ends_near(0.1):
        with pytest.raises(PaperlessUnavailableError):
            await make(timeout=0.1).next_asn()


async def test_a_whole_read_has_its_own_overall_deadline(router, make) -> None:
    async def slowish(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.05)
        return httpx.Response(200, json=keyset(list(range(5000)), request))

    router.get(BASE + "/api/documents/").mock(side_effect=slowish)
    # Five pages of 0.05 s each would finish without a deadline and raise nothing: the raise is
    # the proof that the overall deadline ended the read, and it did so near 0.12 s, not at the
    # 5 s of one request.
    async with ends_near(0.12):
        with pytest.raises(PaperlessUnavailableError):
            await make(timeout=5.0, read_deadline=0.12).assigned_asns()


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
        "item",
        None,
    ],
)
async def test_barcode_prefix_cannot_be_read_from_an_odd_answer(router, make, item) -> None:
    router.get(BASE + "/api/config/").respond(200, json=[item])
    assert await make().barcode_prefix() is None


@pytest.mark.parametrize("text", ["A SN", "ÄSN", "Q" * 33, "Q" * 5000, "‮ASN", "  "])
async def test_barcode_prefix_a_text_the_hub_cannot_write_is_told_apart_from_unreadable(
    router, make, text
) -> None:
    # Read, but never equal to a prefix of a connection (1 to 32 visible ASCII characters): the
    # caller must not mistake it for "cannot be checked" (review I1). The text is not returned.
    router.get(BASE + "/api/config/").respond(200, json=[{"id": 1, "barcode_asn_prefix": text}])
    got = await make().barcode_prefix()
    assert got is client_module.UNWRITABLE_PREFIX
    assert got is not None and not isinstance(got, str)


async def test_barcode_prefix_waits_for_a_gate_slot_apart_from_its_read_deadline(
    router, make, monkeypatch
) -> None:
    route = router.get(BASE + "/api/config/").respond(200, json=fx("config_prefix_default.json"))
    gate = asyncio.Semaphore(0)
    monkeypatch.setattr(client_module, "lookup_gate", lambda: gate)
    client = make()
    async with ends_near(0.2):  # the slot never comes: only the wait ends this, near 0.2 s
        with pytest.raises(client_module.LookupGateBusyError):  # a bounded wait for a slot
            await client.barcode_prefix(gate_wait=0.2, read_within=5.0)
    assert route.call_count == 0  # Paperless was never asked
    asyncio.get_running_loop().call_later(0.6, gate.release)
    # the wait (0.6 s) is longer than the read deadline (0.4 s) and does not count into it
    assert await client.barcode_prefix(gate_wait=3.0, read_within=0.4) == "ASN"
    assert route.call_count == 1


async def test_barcode_prefix_read_deadline_bounds_a_paperless_that_hangs(router, make) -> None:
    release = asyncio.Event()

    async def hang(request: httpx.Request) -> httpx.Response:
        await release.wait()
        return httpx.Response(200, json=fx("config_prefix_default.json"))

    router.get(BASE + "/api/config/").mock(side_effect=hang)
    try:
        async with ends_near(0.2):  # the answer is held shut until the test ends
            with pytest.raises(PaperlessUnavailableError):
                await make().barcode_prefix(gate_wait=1.0, read_within=0.2)
    finally:
        release.set()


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


# -- the trash is not read ---------------------------------------------------------------


def test_the_client_has_no_trash_method_and_names_the_decision() -> None:
    """Spec 10.8, ADR 0082: nothing reads ``/api/trash/``, and a comment says why."""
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


# -- closing: the slot pattern of live_config.py ------------------------------------------


async def test_aclose_twice_is_safe_and_closes_the_http_client() -> None:
    client = PaperlessClient(BASE, TOKEN, 5.0)
    http = client._slot.client
    await client.aclose()
    await client.aclose()
    assert http.is_closed


@pytest.mark.parametrize("what", ["assigned", "highest", "next", "prefix", "visibility"])
async def test_a_call_on_a_closed_client_is_unavailable_not_a_runtime_error(router, what) -> None:
    full_fake(router)
    client = PaperlessClient(BASE, TOKEN, 5.0)
    await client.aclose()
    calls: dict[str, Callable[[], Any]] = {
        "assigned": client.assigned_asns,
        "highest": client.highest_asn,
        "next": client.next_asn,
        "prefix": client.barcode_prefix,
        "visibility": client.visibility,
    }
    with pytest.raises(PaperlessUnavailableError):
        await calls[what]()
    assert not router.calls  # nothing was sent


async def test_a_retired_client_finishes_what_is_in_flight_and_closes_after_its_last_user(
    router,
) -> None:
    started, release = asyncio.Event(), asyncio.Event()

    async def slow(request: httpx.Request) -> httpx.Response:
        started.set()
        await release.wait()
        return httpx.Response(200, json=151)

    router.get(BASE + "/api/documents/next_asn/").mock(side_effect=slow)
    client = PaperlessClient(BASE, TOKEN, 5.0)
    http = client._slot.client
    running = asyncio.ensure_future(client.next_asn())
    await started.wait()
    await client.aclose()  # a user is still on it
    assert not http.is_closed
    with pytest.raises(PaperlessUnavailableError):  # a new call is refused at once
        await client.next_asn()
    release.set()
    assert await running == 151  # the request in flight was not cut
    assert http.is_closed  # closed by the last user


async def test_a_close_while_waiting_for_the_gate_is_unavailable(router) -> None:
    full_fake(router)
    client = PaperlessClient(BASE, TOKEN, 5.0)
    gate = lookup_gate.lookup_gate()
    for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
        await gate.acquire()
    waiting = asyncio.ensure_future(client.next_asn())
    await asyncio.sleep(0.05)
    await client.aclose()
    for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
        gate.release()
    with pytest.raises(PaperlessUnavailableError):
        await waiting
    assert not router.calls


# -- the address, queued failures, the config route ----------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "https://user:pw-canary-9@paperless.example.invalid",
        "https://user@paperless.example.invalid",
    ],
)
def test_a_base_address_with_credentials_is_refused_and_never_shown(address) -> None:
    with pytest.raises(ValueError) as caught:
        PaperlessClient(address, TOKEN, 5.0)
    assert "pw-canary-9" not in f"{caught.value!s} {caught.value!r}"
    assert "user" not in f"{caught.value!s}"


async def test_callers_queued_behind_a_failing_read_share_its_failure(router, make) -> None:
    async def hanging(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.05)
        return httpx.Response(500)

    route = router.get(BASE + "/api/documents/").mock(side_effect=hanging)
    client = make()
    results = await asyncio.gather(
        client.assigned_asns(),
        client.assigned_asns(),
        client.assigned_asns(),
        return_exceptions=True,
    )
    assert all(isinstance(r, PaperlessUnavailableError) for r in results)
    assert route.call_count == 1  # one failing read, not three in a row

    # The failure is not kept: the next call asks again and can succeed.
    route.mock(side_effect=lambda request: httpx.Response(200, json=keyset(BIG, request)))
    assert await client.assigned_asns() == frozenset(BIG)


async def test_a_queued_caller_does_not_get_a_failure_it_did_not_wait_for(router, make) -> None:
    route = router.get(BASE + "/api/documents/").respond(500)
    client = make()
    with pytest.raises(PaperlessUnavailableError):
        await client.assigned_asns()
    with pytest.raises(PaperlessUnavailableError):
        await client.assigned_asns()
    assert route.call_count == 2  # each later call reads again


async def test_a_404_on_the_config_route_cannot_be_checked(router, make) -> None:
    router.get(BASE + "/api/config/").respond(404, json={"detail": "Not found."})
    assert await make().barcode_prefix() is None


# -- one shared read: a cancelled caller does not lose it (N1, N2, N4) ----------------------


class Entered:
    """Counts the requests the fake was asked, also those that were cancelled before answering."""

    call_count = 0


def held_read(
    router: respx.MockRouter, asns: list[int], *, status: int = 200
) -> tuple[Entered, asyncio.Event, asyncio.Event]:
    """A documents list whose answers wait for ``release``; ``started`` is set at once."""
    started, release, entered = asyncio.Event(), asyncio.Event(), Entered()

    async def handler(request: httpx.Request) -> httpx.Response:
        entered.call_count += 1
        started.set()
        await release.wait()
        if status != 200:
            return httpx.Response(status)
        return httpx.Response(200, json=keyset(asns, request))

    router.get(BASE + "/api/documents/").mock(side_effect=handler)
    return entered, started, release


async def test_a_cancelled_first_caller_does_not_stop_the_read_the_others_wait_for(
    router, make
) -> None:
    route, started, release = held_read(router, BIG)
    client = make()
    first = asyncio.ensure_future(client.assigned_asns())
    await started.wait()
    second = asyncio.ensure_future(client.assigned_asns())
    third = asyncio.ensure_future(client.assigned_asns())
    await asyncio.sleep(0.02)
    first.cancel()
    release.set()
    assert await second == frozenset(BIG) == await third
    with pytest.raises(asyncio.CancelledError):
        await first
    assert route.call_count == 2  # one read: its two requests, not a second read from zero


async def test_when_every_caller_is_cancelled_the_read_goes_on_and_a_new_caller_gets_it(
    router, make
) -> None:
    route, started, release = held_read(router, BIG)
    client = make()
    callers = [asyncio.ensure_future(client.assigned_asns()) for _ in range(3)]
    await started.wait()
    for caller in callers:
        caller.cancel()
    await asyncio.gather(*callers, return_exceptions=True)
    late = asyncio.ensure_future(client.assigned_asns())  # a new caller joins the running read
    await asyncio.sleep(0.02)
    release.set()
    assert await late == frozenset(BIG)
    assert route.call_count == 2


async def test_a_read_nobody_waits_for_any_more_still_fills_the_cache(router, make) -> None:
    route, started, release = held_read(router, BIG)
    client = make()
    caller = asyncio.ensure_future(client.assigned_asns())
    await started.wait()
    caller.cancel()
    await asyncio.gather(caller, return_exceptions=True)
    release.set()
    task = client._read_task
    assert task is not None
    await asyncio.wait({task})
    calls = route.call_count
    assert await client.assigned_asns() == frozenset(BIG)  # from the cache
    assert route.call_count == calls


async def test_the_cache_is_stamped_when_the_read_starts(router, make) -> None:
    # 30 s mean the age of the numbers: a read that took 20 s leaves 10 s.
    clock = Clock()

    def slow(request: httpx.Request) -> httpx.Response:
        clock.now += 10.0
        return httpx.Response(200, json=keyset(BIG, request))

    route = router.get(BASE + "/api/documents/").mock(side_effect=slow)
    client = make(clock=clock)
    await client.assigned_asns()
    assert route.call_count == 2
    clock.now += 9.9
    await client.assigned_asns()
    assert route.call_count == 2
    clock.now += 0.1
    await client.assigned_asns()
    assert route.call_count == 4


async def test_a_long_read_can_be_picked_up_by_a_caller_that_polls(router, make) -> None:
    """The caller waits 20 s and asks again 5 s later: a read of 72 s ends between two of its
    requests. It must find the result then, or every read is followed by another for ever."""
    clock = Clock()
    entered, started, release = snapshot_read(router, [5])
    client = make(clock=clock)
    waiting = asyncio.ensure_future(client.assigned_asns(within=(1, 10)))
    await started.wait()
    waiting.cancel()  # the wait of the request ran out, the read goes on
    await asyncio.gather(waiting, return_exceptions=True)
    clock.now += 72.0
    release.set()
    await asyncio.wait({client._reads[(1, 10)].task})

    clock.now += 3.0
    assert await client.assigned_asns(within=(1, 10)) == frozenset({5})
    assert entered.call_count == 1  # the finished read, no second one

    clock.now += client_module.LONG_READ_IDLE_S  # nobody asked for a minute
    await client.assigned_asns(within=(1, 10))
    assert entered.call_count == 2


async def test_a_polling_caller_gets_through_several_long_ranges(router, make) -> None:
    """The series picker: ranges one after the other, 20 s of patience, again 5 s later. Each read
    takes 72 s here, so the first result must still count when the last one ends."""
    clock = Clock()
    ranges = [(1, 10), (11, 20), (21, 30), (31, 40), (41, 50)]
    ends: list[tuple[float, asyncio.Event]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        done = asyncio.Event()
        ends.append((clock.now + 72.0, done))
        await done.wait()
        return httpx.Response(200, json=keyset([5, 15, 25, 35, 45], request))

    route = router.get(BASE + "/api/documents/").mock(side_effect=handler)
    client = make(clock=clock)

    async def tick(seconds: float) -> None:
        for _ in range(int(seconds)):
            clock.now += 1.0
            for at, done in ends:
                if at <= clock.now:
                    done.set()
            for _ in range(20):
                await asyncio.sleep(0)

    async def poll() -> int:
        for ready, wanted in enumerate(ranges):
            call = asyncio.ensure_future(client.assigned_asns(within=wanted))
            await tick(1)
            for _ in range(19):
                if call.done():
                    break
                await tick(1)
            if not call.done():
                call.cancel()  # the patience of the request ran out, the read goes on
                await asyncio.gather(call, return_exceptions=True)
                return ready
            await call
        return len(ranges)

    for _ in range(24):  # ten minutes of polling, then the page gives up
        if await poll() == len(ranges):
            break
        await tick(5)
    else:
        pytest.fail("the picker never saw every range")
    assert route.call_count == len(ranges)  # no range was read twice

    reads = route.call_count
    clock.now += client_module.LONG_READ_IDLE_S  # nobody asked for a minute
    again = asyncio.ensure_future(client.assigned_asns(within=ranges[0]))
    await tick(80)
    await again
    assert route.call_count == reads + 1


async def test_asking_again_and_again_does_not_keep_a_long_read_for_ever(router, make) -> None:
    clock = Clock()
    entered, started, release = snapshot_read(router, [5])
    client = make(clock=clock)
    first = asyncio.ensure_future(client.assigned_asns(within=(1, 10)))
    await started.wait()
    began = clock.now
    clock.now += 72.0
    release.set()
    await first
    while clock.now + 25.0 - began < client_module.LONG_READ_MAX_AGE_S:
        clock.now += 25.0
        await client.assigned_asns(within=(1, 10))
    assert entered.call_count == 1

    clock.now += 25.0  # its numbers are ten minutes old now
    await client.assigned_asns(within=(1, 10))
    assert entered.call_count == 2


async def test_a_fresh_caller_never_picks_up_a_long_read(router, make) -> None:
    clock = Clock()
    entered, started, release = snapshot_read(router, [5])
    client = make(clock=clock)
    first = asyncio.ensure_future(client.assigned_asns(within=(1, 10)))
    await started.wait()
    clock.now += 72.0
    release.set()
    await first

    await client.assigned_asns(within=(1, 10), fresh=True)
    assert entered.call_count == 2


async def test_a_failed_read_whose_callers_were_all_cancelled_is_not_logged(
    router, make, caplog
) -> None:
    # A failed read that nobody waits for any more is consumed by the client and reported nowhere:
    # not as "never retrieved" and, since CPython 3.14, not by ``asyncio.shield`` either ("exception
    # in shielded future", through the loop's exception handler). The test fails on 3.14 if the
    # callers await the read through a shield.
    handled: list[object] = []
    asyncio.get_running_loop().set_exception_handler(lambda _loop, ctx: handled.append(ctx))
    route, started, release = held_read(router, BIG, status=500)
    client = make()
    caller = asyncio.ensure_future(client.assigned_asns())
    await started.wait()
    caller.cancel()
    await asyncio.gather(caller, return_exceptions=True)
    release.set()
    task = client._read_task
    assert task is not None
    await asyncio.wait({task})
    await asyncio.sleep(0)
    del task
    del client, caller  # nothing may keep the finished read alive: a collected task logs it
    for _ in range(3):
        gc.collect()
        await asyncio.sleep(0)
    asyncio.get_running_loop().set_exception_handler(None)
    assert "never retrieved" not in caplog.text
    assert not handled
    assert route.call_count == 1


async def test_retiring_the_client_ends_a_running_read_and_leaks_no_task(router) -> None:
    _route, started, _release = held_read(router, BIG)
    before = asyncio.all_tasks()
    client = PaperlessClient(BASE, TOKEN, 5.0)
    waiting = asyncio.ensure_future(client.assigned_asns())
    await started.wait()
    task = client._read_task
    assert task is not None
    await client.aclose()
    with pytest.raises(PaperlessUnavailableError):  # not a bare CancelledError
        await waiting
    assert task.done()
    assert client._read_task is None
    assert asyncio.all_tasks() - {asyncio.current_task()} <= before


async def test_a_read_that_is_cancelled_by_the_retirement_is_not_logged(router, caplog) -> None:
    # The loop's own exception handler is what sees a callback that raises (a bare
    # ``CancelledError`` out of the done callback is logged as "Exception in callback"): record it.
    handled: list[object] = []
    asyncio.get_running_loop().set_exception_handler(lambda _loop, ctx: handled.append(ctx))
    _route, started, _release = held_read(router, BIG)
    client = PaperlessClient(BASE, TOKEN, 5.0)
    waiting = asyncio.ensure_future(client.assigned_asns())
    await started.wait()
    await client.aclose()
    await asyncio.gather(waiting, return_exceptions=True)
    await asyncio.sleep(0)
    gc.collect()
    asyncio.get_running_loop().set_exception_handler(None)
    assert "never retrieved" not in caplog.text
    assert not handled


async def test_a_caller_with_a_larger_cap_does_not_inherit_a_smaller_cap_failure(
    router, make
) -> None:
    _route, started, release = held_read(router, BIG)
    client = make()
    small = asyncio.ensure_future(client.assigned_asns(cap=1000))
    await started.wait()
    large = asyncio.ensure_future(client.assigned_asns(cap=5000))
    await asyncio.sleep(0.02)
    release.set()
    with pytest.raises(TooManyDocumentsError):
        await small
    assert await large == frozenset(BIG)  # it read again with its own cap


# -- a range of the numbers (fix round 3) ---------------------------------------------------

SPREAD = list(range(1, 5001))
"""5000 invented numbers, 1 to 5000, for the tests that read a part of them."""


async def test_a_range_read_asks_only_for_that_range(router, make) -> None:
    route = serve(router, SPREAD)
    assert await make().assigned_asns(within=(1000, 1500)) == frozenset(range(1000, 1501))
    [q] = queries(route)
    assert q[GTE] == "1000"
    assert q[LTE] == "1500"
    assert GT not in q  # the first request has no cursor
    assert q["fields"] == "archive_serial_number"
    assert q["ordering"] == "archive_serial_number"
    assert q["page_size"] == "1000"
    assert "page" not in q


async def test_a_range_read_keeps_the_range_next_to_the_cursor(router, make) -> None:
    route = serve(router, list(range(1, 3001)))
    assert len(await make().assigned_asns(within=(1, 2500))) == 2500
    first, second, third = queries(route)
    assert GT not in first
    assert (second[GT], second[GTE], second[LTE]) == ("1000", "1", "2500")
    assert (third[GT], third[GTE], third[LTE]) == ("2000", "1", "2500")


async def test_a_read_without_a_range_sends_no_range_filter(router, make) -> None:
    route = serve(router, FIXTURE_ASNS)
    await make().assigned_asns()
    assert not [k for q in queries(route) for k in q if k in (GTE, LTE)]


@pytest.mark.parametrize("rows", [[5, 9000], [1, 20, 20_000], [3], [20, 9000], [101]])
async def test_a_row_outside_the_asked_range_is_refused(router, make, rows) -> None:
    # An upstream that ignores archive_serial_number__gte/__lte answers with numbers outside.
    body = cut(rows, 1)
    router.get(BASE + "/api/documents/").mock(return_value=httpx.Response(200, json=body))
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns(within=(10, 100))


async def test_the_cap_applies_to_the_ranges_count(router, make) -> None:
    route = serve(router, SPREAD)  # 5000 numbers in the archive
    assert len(await make().assigned_asns(within=(1, 40), cap=50)) == 40  # the range is small
    with pytest.raises(TooManyDocumentsError):
        await make().assigned_asns(within=(1, 100), cap=99)
    assert route.call_count == 2  # decided from the first answer's count of the range


async def test_a_cached_range_still_obeys_a_smaller_cap(router, make) -> None:
    serve(router, SPREAD)
    client = make()
    await client.assigned_asns(within=(1, 100))
    with pytest.raises(TooManyDocumentsError):
        await client.assigned_asns(within=(1, 100), cap=10)


async def test_each_range_has_its_own_cache(router, make) -> None:
    clock = Clock()
    route = serve(router, SPREAD)
    client = make(clock=clock)
    assert await client.assigned_asns(within=(1, 10)) == frozenset(range(1, 11))
    assert await client.assigned_asns(within=(1, 10)) == frozenset(range(1, 11))
    assert route.call_count == 1  # the same range: one read
    assert await client.assigned_asns(within=(11, 20)) == frozenset(range(11, 21))
    assert route.call_count == 2  # another range: its own read, not a slice of the first
    assert len(await client.assigned_asns()) == 5000  # the whole archive is a key of its own
    assert route.call_count == 2 + 6  # five full pages and the empty one that ends the read
    clock.now += 30.0
    await client.assigned_asns(within=(1, 10))
    assert route.call_count == 2 + 6 + 1  # the age is counted per key


async def test_callers_of_one_range_share_one_read_and_other_ranges_do_not_wait(
    router, make
) -> None:
    entered, started, release = held_read(router, SPREAD)
    client = make()
    same = [asyncio.ensure_future(client.assigned_asns(within=(1, 10))) for _ in range(3)]
    other = asyncio.ensure_future(client.assigned_asns(within=(11, 20)))
    await started.wait()
    await asyncio.sleep(0.05)
    assert entered.call_count == 2  # one read per range, running side by side
    release.set()
    first, second, third = await asyncio.gather(*same)
    assert first == second == third == frozenset(range(1, 11))
    assert await other == frozenset(range(11, 21))
    assert entered.call_count == 2


async def test_the_number_of_cached_ranges_is_bounded_and_the_oldest_goes(router, make) -> None:
    clock = Clock()
    route = serve(router, SPREAD)
    client = make(clock=clock)
    most = client_module.MAX_RANGE_KEYS
    for i in range(most + 1):  # one more than the bound, each inside the 30 s of the first
        clock.now += 1.0
        await client.assigned_asns(within=(i * 10 + 1, i * 10 + 5))
    assert route.call_count == most + 1
    await client.assigned_asns(within=(11, 15))  # the second one is still cached
    assert route.call_count == most + 1
    await client.assigned_asns(within=(1, 5))  # the first, the oldest, was given up
    assert route.call_count == most + 2


async def test_reads_of_too_many_ranges_at_once_are_refused_not_queued(router, make) -> None:
    entered, started, release = held_read(router, SPREAD)
    client = make()
    most = client_module.MAX_RANGE_KEYS
    running = [
        asyncio.ensure_future(client.assigned_asns(within=(i * 10 + 1, i * 10 + 5)))
        for i in range(most)
    ]
    await started.wait()
    await asyncio.sleep(0.05)
    assert len(client._reads) == most  # all running (the gate lets only eight send at once)
    sent = entered.call_count
    with pytest.raises(client_module.TooManyRangesError):
        await client.assigned_asns(within=(9001, 9005))
    assert entered.call_count == sent  # nothing was sent for it
    assert len(client._reads) == most
    release.set()
    await asyncio.gather(*running)
    assert len(await client.assigned_asns(within=(9001, 9005))) == 0  # a free slot again


@pytest.mark.parametrize(
    "within", [(5, 3), (-1, 5), (1, ASN_MAX + 1), ("1", 5), (True, 5), (1, 2, 3), 7, ()]
)
async def test_a_range_that_is_not_a_range_is_a_programming_error_for_the_read(
    router, make, within
) -> None:
    route = serve(router, SPREAD)
    with pytest.raises(ValueError):
        await make().assigned_asns(within=within)
    assert not route.called


@pytest.mark.parametrize("status", [401, 403, 500])
async def test_a_failed_range_read_is_unavailable_and_not_cached(router, make, status) -> None:
    route = router.get(BASE + "/api/documents/").respond(status)
    client = make()
    with pytest.raises(PaperlessUnavailableError):
        await client.assigned_asns(within=(1, 10))
    route.mock(side_effect=lambda request: httpx.Response(200, json=keyset(SPREAD, request)))
    assert await client.assigned_asns(within=(1, 10)) == frozenset(range(1, 11))


@pytest.mark.parametrize("error", [httpx.ConnectError("boom"), httpx.ReadTimeout("slow")])
async def test_a_range_read_with_a_network_error_is_unavailable(router, make, error) -> None:
    router.route(host="paperless.example.invalid").mock(side_effect=error)
    with pytest.raises(PaperlessUnavailableError):
        await make().assigned_asns(within=(1, 10))


async def test_retiring_the_client_ends_every_running_range_read(router) -> None:
    _route, started, _release = held_read(router, SPREAD)
    before = asyncio.all_tasks()
    client = PaperlessClient(BASE, TOKEN, 5.0)
    waiting = [
        asyncio.ensure_future(client.assigned_asns(within=(1, 10))),
        asyncio.ensure_future(client.assigned_asns(within=(11, 20))),
        asyncio.ensure_future(client.assigned_asns()),
    ]
    await started.wait()
    await asyncio.sleep(0.05)
    await client.aclose()
    results = await asyncio.gather(*waiting, return_exceptions=True)
    assert all(isinstance(r, PaperlessUnavailableError) for r in results)
    assert asyncio.all_tasks() - {asyncio.current_task()} <= before  # no read task is left


# -- exactly these numbers (fix round 3) ----------------------------------------------------


def spans(route: respx.Route) -> list[tuple[str | None, str | None, str | None]]:
    """(cursor, low, high) of every request the route saw, in order."""
    return [(q.get(GT), q.get(GTE), q.get(LTE)) for q in queries(route)]


async def test_taken_among_names_which_of_exactly_these_numbers_are_assigned(router, make) -> None:
    held = [a for a in range(1, 141) if a not in (7, 12)]
    route = serve(router, held)
    assert await make().taken_among([7, 12, 50, 141]) == frozenset({50})
    [q] = queries(route)
    assert (q[GTE], q[LTE]) == ("7", "141")
    assert GT not in q
    assert q["fields"] == "archive_serial_number"
    assert q["ordering"] == "archive_serial_number"
    assert q["page_size"] == "1000"
    assert q["archive_serial_number__isnull"] == "false"
    assert "page" not in q
    assert b"content" not in route.calls[0].request.url.query


async def test_taken_among_with_no_numbers_sends_nothing(router, make) -> None:
    route = serve(router, SPREAD)
    assert await make().taken_among([]) == frozenset()
    assert await make().taken_among(frozenset()) == frozenset()
    assert not route.called


@pytest.mark.parametrize(
    ("numbers", "wanted"),
    [
        ([5, 1005], [(None, "5", "1005")]),  # exactly 1000 apart: one span
        ([5, 1006], [(None, "5", "5"), (None, "1006", "1006")]),  # 1001 apart: two
        ([900, 5, 1900, 5], [(None, "5", "1900")]),  # unsorted and a duplicate: sorted, once
        ([1, 2, 3], [(None, "1", "3")]),
        (
            [1, 5000, 9000],
            [(None, "1", "1"), (None, "5000", "5000"), (None, "9000", "9000")],
        ),
        ([0], [(None, "0", "0")]),
        ([ASN_MAX], [(None, str(ASN_MAX), str(ASN_MAX))]),
    ],
)
async def test_taken_among_groups_neighbours_at_most_1000_apart_into_one_span(
    router, make, numbers, wanted
) -> None:
    route = serve(router, [])
    assert await make().taken_among(numbers) == frozenset()
    assert spans(route) == wanted


async def test_taken_among_pages_a_span_that_holds_very_many_assigned_numbers(router, make) -> None:
    # The four numbers share one span; 2500 numbers are assigned in between.
    route = serve(router, list(range(1, 2501)))
    assert await make().taken_among([1, 1000, 2000, 2500]) == frozenset({1, 1000, 2000, 2500})
    assert spans(route) == [(None, "1", "2500"), ("1000", "1", "2500"), ("2000", "1", "2500")]


async def test_taken_among_reads_the_numbers_between_but_returns_only_the_asked(
    router, make
) -> None:
    serve(router, [10, 11, 12, 13, 14])
    assert await make().taken_among([10, 14, 20]) == frozenset({10, 14})


async def test_taken_among_is_never_cached(router, make) -> None:
    asns = [5]
    route = serve(router, asns)
    client = make()
    assert await client.taken_among([5, 6]) == frozenset({5})
    asns.append(6)  # a document gets 6 a moment later
    assert await client.taken_among([5, 6]) == frozenset({5, 6})
    assert route.call_count == 2


async def test_taken_among_sees_what_the_cached_range_read_does_not_yet(router, make) -> None:
    asns = [5]
    route = serve(router, asns)
    client = make(clock=Clock())
    assert await client.assigned_asns(within=(1, 10)) == frozenset({5})
    asns.append(6)
    assert await client.assigned_asns(within=(1, 10)) == frozenset({5})  # the 30 s cache
    # The same span as the cached range (1 to 10): the check still does not use the cache.
    assert await client.taken_among([1, 5, 6, 10]) == frozenset({5, 6})
    assert route.call_count == 2


async def test_taken_among_does_not_fill_or_use_the_assigned_cache(router, make) -> None:
    route = serve(router, SPREAD)
    client = make(clock=Clock())
    await client.taken_among([1, 2])
    assert route.call_count == 1
    await client.assigned_asns(within=(1, 2))  # still has to read
    assert route.call_count == 2
    await client.assigned_asns(within=(1, 2))  # now cached
    await client.taken_among([1, 2])  # and the check asks again
    assert route.call_count == 3


@pytest.mark.parametrize(
    "rows",
    [
        [1, 9000],  # ignores gte/lte: a row outside the span
        [30, 20],  # not ascending
        [20, 20],  # a duplicate
        [0],  # below the span
        [20, 9000],  # a row above the span, the rest fine
        [41],  # just above the span
    ],
)
async def test_taken_among_refuses_an_answer_that_does_not_hold_together(
    router, make, rows
) -> None:
    body = cut(rows, 1)
    router.get(BASE + "/api/documents/").mock(return_value=httpx.Response(200, json=body))
    with pytest.raises(PaperlessUnavailableError):
        await make().taken_among([10, 40])


@pytest.mark.parametrize(
    "row",
    [
        {"archive_serial_number": "5"},
        {"archive_serial_number": None},
        {"archive_serial_number": True},
        {"archive_serial_number": ASN_MAX + 1},
        {"id": 3},
        None,
    ],
)
async def test_taken_among_refuses_a_row_that_is_not_a_valid_asn(router, make, row) -> None:
    serve(router, [10], results=[{"archive_serial_number": 10}, row])
    with pytest.raises(PaperlessUnavailableError):
        await make().taken_among([10, 40])


async def test_taken_among_asks_once_more_when_count_and_rows_disagree(router, make) -> None:
    seen = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["n"] += 1
        body = keyset([10, 20], request)
        if seen["n"] == 1:
            body["count"] += 5  # count and rows are two queries
        return httpx.Response(200, json=body)

    route = router.get(BASE + "/api/documents/").mock(side_effect=handler)
    assert await make().taken_among([10, 20]) == frozenset({10, 20})
    assert route.call_count == 2

    route.reset()
    route.mock(
        side_effect=lambda request: httpx.Response(200, json=keyset([10, 20], request, count=99))
    )
    with pytest.raises(PaperlessUnavailableError):
        await make().taken_among([10, 20])
    assert route.call_count == 2  # asked once more, then refused


async def test_taken_among_may_use_the_whole_request_budget_and_no_more(router, make) -> None:
    most = client_module.TAKEN_MAX_REQUESTS
    asns = list(range(1, 1000 * (most - 1) + 2))  # (most - 1) full pages and one more row
    route = serve(router, asns)
    numbers = list(range(1, len(asns) + 1, 1000))  # one span, the last number holds the last row
    assert await make().taken_among(numbers) == frozenset(numbers)
    assert route.call_count == most  # the last page is the short one with a single row


async def test_spans_with_too_many_assigned_numbers_between_are_refused_not_guessed(
    router, make
) -> None:
    most = client_module.TAKEN_MAX_REQUESTS
    asns = list(range(1, 1000 * most + 2))  # one request more than the budget allows
    route = serve(router, asns)
    numbers = list(range(1, len(asns) + 1, 1000))
    with pytest.raises(client_module.TooWideToCheckError):
        await make().taken_among(numbers)
    assert route.call_count == most  # it stopped at the budget, it did not read on


async def test_too_many_spans_are_refused_before_anything_is_sent(router, make) -> None:
    route = serve(router, [])
    numbers = [i * 2000 for i in range(client_module.TAKEN_MAX_REQUESTS + 1)]
    with pytest.raises(client_module.TooWideToCheckError):
        await make().taken_among(numbers)
    assert not route.called
    # As many spans as the budget has requests is fine.
    assert await make().taken_among(numbers[:-1]) == frozenset()
    assert route.call_count == client_module.TAKEN_MAX_REQUESTS


async def test_the_repeat_of_a_disagreeing_answer_counts_against_the_same_budget(
    router, make
) -> None:
    most = client_module.TAKEN_MAX_REQUESTS
    seen = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["n"] += 1
        body = keyset([], request)
        if seen["n"] == 1:
            body["count"] = 3  # the first answer disagrees once
        return httpx.Response(200, json=body)

    route = router.get(BASE + "/api/documents/").mock(side_effect=handler)
    numbers = [i * 2000 for i in range(most)]  # one span each: exactly the budget
    with pytest.raises(client_module.TooWideToCheckError):
        await make().taken_among(numbers)
    assert route.call_count == most


def test_the_too_wide_error_is_its_own_error() -> None:
    error = client_module.TooWideToCheckError
    assert not issubclass(error, PaperlessUnavailableError)
    assert not issubclass(error, TooManyDocumentsError)
    assert not issubclass(error, LookupFailedError)


@pytest.mark.parametrize(
    "numbers", [[-1], [ASN_MAX + 1], ["5"], [True], [1.5], [None], [3, -2], 5, "12"]
)
async def test_taken_among_refuses_numbers_that_are_not_asns(router, make, numbers) -> None:
    route = serve(router, SPREAD)
    with pytest.raises(ValueError):
        await make().taken_among(numbers)
    assert not route.called


async def test_taken_among_refuses_more_numbers_than_a_sheet_holds(router, make) -> None:
    route = serve(router, SPREAD)
    most = client_module.TAKEN_MAX_NUMBERS
    assert await make().taken_among(list(range(1, most + 1))) == frozenset(range(1, most + 1))
    route.reset()
    with pytest.raises(ValueError):
        await make().taken_among(list(range(1, most + 2)))
    assert not route.called
    assert await make().taken_among([7] * (most * 3)) == frozenset({7})  # duplicates are one


@pytest.mark.parametrize("status", [401, 403, 406, 500])
async def test_taken_among_with_an_upstream_error_is_unavailable_and_nothing_is_kept(
    router, make, status
) -> None:
    route = router.get(BASE + "/api/documents/").respond(status)
    client = make()
    with pytest.raises(PaperlessUnavailableError):
        await client.taken_among([5])
    route.mock(side_effect=lambda request: httpx.Response(200, json=keyset([5], request)))
    assert await client.taken_among([5]) == frozenset({5})


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("boom"), httpx.ConnectTimeout("slow"), httpx.ReadError("cut")],
)
async def test_taken_among_with_a_network_error_is_unavailable(router, make, error) -> None:
    router.route(host="paperless.example.invalid").mock(side_effect=error)
    with pytest.raises(PaperlessUnavailableError):
        await make().taken_among([5])


async def test_taken_among_on_a_closed_client_is_unavailable_and_sends_nothing(router) -> None:
    route = serve(router, SPREAD)
    client = PaperlessClient(BASE, TOKEN, 5.0)
    await client.aclose()
    with pytest.raises(PaperlessUnavailableError):
        await client.taken_among([5])
    with pytest.raises(PaperlessUnavailableError):
        await client.taken_among([])  # an empty check is not a way round a closed client
    assert not route.called


async def test_taken_among_takes_a_gate_slot_per_request_and_one_deadline_each(
    router, make, monkeypatch
) -> None:
    gate = RecordingGate()
    monkeypatch.setattr(client_module, "lookup_gate", lambda: gate)
    route = serve(router, [])
    await make().taken_among([1, 5000, 9000])  # three spans, three requests
    assert gate.entered == route.call_count == 3
    assert gate.most == 1  # one after the other

    never = asyncio.Event()  # the answer never comes: only the request deadline ends the wait

    async def slow(request: httpx.Request) -> httpx.Response:
        await never.wait()
        return httpx.Response(200, json=keyset([], request))

    router.get(BASE + "/api/documents/").mock(side_effect=slow)
    async with ends_near(0.05):
        with pytest.raises(PaperlessUnavailableError):
            await make(timeout=0.05).taken_among([5])


async def test_a_full_page_that_ends_on_the_top_of_the_range_needs_no_empty_request(
    router, make
) -> None:
    route = serve(router, list(range(1, 1001)))
    assert await make().taken_among([1, 1000]) == frozenset({1, 1000})
    assert route.call_count == 1  # nothing above 1000 can lie inside the span
    route.reset()
    assert len(await make().assigned_asns(within=(1, 1000))) == 1000
    assert route.call_count == 1
    route.reset()
    assert len(await make().assigned_asns()) == 1000  # the whole archive has no top to go by
    assert route.call_count == 2


async def test_taken_among_only_sends_get_and_the_token_to_the_host_only(router, make) -> None:
    route = serve(router, [5])
    await make().taken_among([5, 3000])
    assert {call.request.method for call in route.calls} == {"GET"}
    assert all(call.request.url.host == "paperless.example.invalid" for call in route.calls)
    assert all(call.request.headers["authorization"] == f"Token {TOKEN}" for call in route.calls)
    assert all(call.request.headers["accept"].endswith("version=10") for call in route.calls)
    assert route.call_count >= 2


# -- review round: fresh reads, own errors, hygiene (F7, F10 to F13, F15, F16, F18) -------------


def snapshot_read(
    router: respx.MockRouter, asns: list[int]
) -> tuple[Entered, asyncio.Event, asyncio.Event]:
    """Like ``held_read``, but each answer is the state of ``asns`` when the request *arrived*."""
    started, release, entered = asyncio.Event(), asyncio.Event(), Entered()

    async def handler(request: httpx.Request) -> httpx.Response:
        entered.call_count += 1
        body = keyset(list(asns), request)
        started.set()
        await release.wait()
        return httpx.Response(200, json=body)

    router.get(BASE + "/api/documents/").mock(side_effect=handler)
    return entered, started, release


async def test_a_fresh_read_ignores_the_cache(router, make) -> None:
    asns = [5]
    route = serve(router, asns)
    client = make(clock=Clock())
    assert await client.assigned_asns(within=(1, 10)) == frozenset({5})
    asns.append(6)
    assert await client.assigned_asns(within=(1, 10)) == frozenset({5})  # the cache
    assert await client.assigned_asns(within=(1, 10), fresh=True) == frozenset({5, 6})
    assert route.call_count == 2
    assert await client.assigned_asns(within=(1, 10)) == frozenset({5, 6})  # it refilled the cache
    assert route.call_count == 2


async def test_a_fresh_read_does_not_join_a_read_that_began_before_the_call(router, make) -> None:
    asns = [5]
    entered, started, release = snapshot_read(router, asns)
    client = make()
    early = asyncio.ensure_future(client.assigned_asns(within=(1, 10)))
    await started.wait()
    asns.append(6)  # a document gets 6 after the running read has asked
    fresh = asyncio.ensure_future(client.assigned_asns(within=(1, 10), fresh=True))
    await asyncio.sleep(0.05)
    release.set()
    assert await early == frozenset({5})  # the early read saw the old state
    assert await fresh == frozenset({5, 6})  # the fresh one started its own read after the call
    assert entered.call_count == 2


async def test_fresh_callers_that_waited_for_an_old_read_share_the_next_one(router, make) -> None:
    asns = [5]
    entered, started, release = snapshot_read(router, asns)
    client = make()
    old = asyncio.ensure_future(client.assigned_asns(within=(1, 10)))
    await started.wait()
    asns.append(6)
    first = asyncio.ensure_future(client.assigned_asns(within=(1, 10), fresh=True))
    second = asyncio.ensure_future(client.assigned_asns(within=(1, 10), fresh=True))
    await asyncio.sleep(0.05)
    release.set()
    assert await old == frozenset({5})
    assert await first == await second == frozenset({5, 6})
    assert entered.call_count == 2  # the old read and one new read, not one each


async def test_a_fresh_read_still_obeys_the_cap_and_the_errors(router, make) -> None:
    serve(router, SPREAD)
    client = make()
    with pytest.raises(TooManyDocumentsError):
        await client.assigned_asns(within=(1, 100), cap=10, fresh=True)
    router.get(BASE + "/api/documents/").respond(500)
    with pytest.raises(PaperlessUnavailableError):
        await client.assigned_asns(within=(1, 100), fresh=True)


async def test_a_fresh_read_on_a_closed_client_is_unavailable(router) -> None:
    route = serve(router, SPREAD)
    client = PaperlessClient(BASE, TOKEN, 5.0)
    await client.aclose()
    with pytest.raises(PaperlessUnavailableError):
        await client.assigned_asns(within=(1, 10), fresh=True)
    assert not route.called


async def test_a_fresh_caller_that_is_cancelled_leaves_the_read_it_waited_for(router, make) -> None:
    entered, started, release = snapshot_read(router, [5])
    client = make()
    old = asyncio.ensure_future(client.assigned_asns(within=(1, 10)))
    await started.wait()
    fresh = asyncio.ensure_future(client.assigned_asns(within=(1, 10), fresh=True))
    await asyncio.sleep(0.02)
    fresh.cancel()
    await asyncio.gather(fresh, return_exceptions=True)
    release.set()
    assert await old == frozenset({5})
    assert entered.call_count == 1  # the cancelled fresh caller started nothing


# -- fallback: the job's too-wide fallback joins a running read, or uses one that ended lately --


def test_the_fallback_bounds_are_ordered_and_the_start_bound_is_above_the_read_deadline() -> None:
    """A read that still runs began at most ``READ_DEADLINE_S`` ago, so a start bound above it
    always lets the fallback join it (a repeat leads forward); the end bound is the short one that
    keeps a finished read from being used long after it."""
    assert client_module.FALLBACK_STARTED_MAX_AGE_S > client_module.READ_DEADLINE_S
    assert 0 < client_module.FALLBACK_ENDED_MAX_AGE_S < client_module.FALLBACK_STARTED_MAX_AGE_S


async def test_a_fallback_caller_joins_a_running_read_that_began_before_the_call(
    router, make
) -> None:
    clock = Clock()
    asns = [5]
    entered, started, release = snapshot_read(router, asns)
    client = make(clock=clock)
    early = asyncio.ensure_future(client.assigned_asns(within=(1, 10)))
    await started.wait()
    clock.now += 100.0  # the read has been running for 100 s
    joined = asyncio.ensure_future(client.assigned_asns(within=(1, 10), fallback=True))
    release.set()
    assert await early == await joined == frozenset({5})
    assert entered.call_count == 1  # one read for both: ``fresh=True`` would have started a second


async def test_a_fallback_caller_uses_a_read_that_ended_a_minute_ago_or_less(router, make) -> None:
    """The read took 200 s and ended 30 s ago: it began 230 s ago, which the start bound allows,
    so the repeat of a request that waited for it finds it. Past the end bound it is not used any
    more. Counter-test: the end bound out (only the start bound) and the second half is red."""
    clock = Clock()
    entered, started, release = snapshot_read(router, [5])
    client = make(clock=clock)
    first = asyncio.ensure_future(client.assigned_asns(within=(1, 10)))
    await started.wait()
    clock.now += 200.0
    release.set()
    await first
    clock.now += client_module.FALLBACK_ENDED_MAX_AGE_S - 1.0

    assert await client.assigned_asns(within=(1, 10), fallback=True) == frozenset({5})
    assert entered.call_count == 1  # the finished read, no second one

    clock.now += 2.0  # now it ended more than the end bound ago

    assert await client.assigned_asns(within=(1, 10), fallback=True) == frozenset({5})
    assert entered.call_count == 2  # a read of its own


async def test_a_fast_read_that_ended_long_ago_is_not_used_by_the_fallback(router, make) -> None:
    """The end bound: a read that took a second and ended 100 s ago began less than 300 s ago,
    and a start bound alone would use it; a number a document got since must be seen.
    Counter-test: the end bound out and ``route.call_count`` stays 1."""
    clock = Clock()
    asns = [5]
    route = serve(router, asns)
    client = make(clock=clock)
    await client.assigned_asns(within=(1, 10))
    asns.append(6)  # a document gets 6 afterwards
    clock.now += 100.0

    assert await client.assigned_asns(within=(1, 10), fallback=True) == frozenset({5, 6})
    assert route.call_count == 2


async def test_a_read_that_began_too_long_ago_is_not_used_even_if_it_just_ended(
    router, make
) -> None:
    clock = Clock()
    asns = [5]
    entered, started, release = snapshot_read(router, asns)
    client = make(clock=clock)
    first = asyncio.ensure_future(client.assigned_asns(within=(1, 10)))
    await started.wait()
    clock.now += client_module.FALLBACK_STARTED_MAX_AGE_S + 1.0  # it ran (impossibly) that long
    release.set()
    await first
    asns.append(6)

    assert await client.assigned_asns(within=(1, 10), fallback=True) == frozenset({5, 6})
    assert entered.call_count == 2


async def test_a_running_read_that_began_too_long_ago_is_waited_for_and_not_used(
    router, make
) -> None:
    clock = Clock()
    asns = [5]
    entered, started, release = snapshot_read(router, asns)
    client = make(clock=clock)
    old = asyncio.ensure_future(client.assigned_asns(within=(1, 10)))
    await started.wait()
    asns.append(6)  # a document gets 6 after the running read has asked
    clock.now += client_module.FALLBACK_STARTED_MAX_AGE_S + 1.0
    late = asyncio.ensure_future(client.assigned_asns(within=(1, 10), fallback=True))
    release.set()
    assert await old == frozenset({5})
    assert await late == frozenset({5, 6})  # its own read, begun after the old one ended
    assert entered.call_count == 2


async def test_fallback_and_fresh_are_two_ways_and_cannot_be_asked_together(router, make) -> None:
    serve(router, [5])
    client = make()
    with pytest.raises(ValueError):
        await client.assigned_asns(within=(1, 10), fresh=True, fallback=True)


async def test_the_refused_range_has_an_own_error_not_a_did_not_answer(router, make) -> None:
    _entered, started, release = held_read(router, SPREAD)
    client = make()
    most = client_module.MAX_RANGE_KEYS
    running = [
        asyncio.ensure_future(client.assigned_asns(within=(i * 10 + 1, i * 10 + 5)))
        for i in range(most)
    ]
    await started.wait()
    await asyncio.sleep(0.05)
    with pytest.raises(client_module.TooManyRangesError) as refused:
        await client.assigned_asns(within=(9001, 9005))
    assert not isinstance(refused.value, (PaperlessUnavailableError, LookupFailedError))
    assert "did not answer" not in str(refused.value)
    release.set()
    await asyncio.gather(*running)


async def test_expired_cache_entries_are_dropped_when_another_is_stored(router, make) -> None:
    clock = Clock()
    serve(router, SPREAD)
    client = make(clock=clock)
    for i in range(5):
        await client.assigned_asns(within=(i * 10 + 1, i * 10 + 5))
    assert len(client._cached) == 5
    clock.now += client_module.FALLBACK_STARTED_MAX_AGE_S + 1.0  # no caller can use them any more
    await client.assigned_asns(within=(101, 105))
    assert list(client._cached) == [(101, 105)]  # the five expired ones went with the insert


async def test_a_huge_collection_is_refused_without_being_copied(router, make) -> None:
    route = serve(router, SPREAD)

    class Endless(Collection[int]):
        """Billions of numbers; counts how many the client pulled from it."""

        pulled = 0

        def __len__(self) -> int:
            return 10**10

        def __contains__(self, item: object) -> bool:
            return True

        def __iter__(self) -> Iterator[int]:
            for number in range(10**10):
                Endless.pulled += 1
                yield number

    # The proof is the count of numbers taken from the collection, not the time it took: the
    # client stops at the first number over the limit.
    with pytest.raises(ValueError):
        await make().taken_among(Endless())
    assert Endless.pulled == client_module.TAKEN_MAX_NUMBERS + 1
    with pytest.raises(ValueError):
        await make().taken_among(set(range(2000)))
    assert not route.called


async def test_retiring_while_waiting_for_the_reads_still_closes_the_http_client(router) -> None:
    _entered, started, release = held_read(router, SPREAD)
    client = PaperlessClient(BASE, TOKEN, 5.0)
    http = client._slot.client
    waiting = asyncio.ensure_future(client.assigned_asns())
    await started.wait()
    closing = asyncio.ensure_future(client.aclose())
    await asyncio.sleep(0)
    closing.cancel()  # the caller of aclose gives up while it waits for the read to end
    await asyncio.gather(closing, waiting, return_exceptions=True)
    release.set()
    await asyncio.sleep(0.05)
    assert http.is_closed


async def test_the_shared_read_does_not_inherit_the_context_of_its_first_caller(
    router, make
) -> None:
    import contextvars

    owner: contextvars.ContextVar[str] = contextvars.ContextVar("owner", default="nobody")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(owner.get())
        return httpx.Response(200, json=keyset(SPREAD, request))

    router.get(BASE + "/api/documents/").mock(side_effect=handler)
    owner.set("the first caller")
    await make().assigned_asns(within=(1, 10))
    assert seen == ["nobody"]  # the read runs in an empty context, not the caller's


async def test_callers_of_one_failed_read_get_their_own_exception_objects(router, make) -> None:
    async def hanging(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.05)
        return httpx.Response(500)

    router.get(BASE + "/api/documents/").mock(side_effect=hanging)
    client = make()
    first, second = await asyncio.gather(
        client.assigned_asns(), client.assigned_asns(), return_exceptions=True
    )
    assert isinstance(first, PaperlessUnavailableError)
    assert isinstance(second, PaperlessUnavailableError)
    assert first is not second  # no traceback stacked on a shared instance
    assert first.args == second.args
    assert first.__cause__ is None and first.__context__ is None
    assert second.__cause__ is None and second.__context__ is None


async def test_a_cancelled_caller_stays_cancelled_when_the_read_is_retired_at_the_same_time(
    router,
) -> None:
    held_read(router, SPREAD)
    client = PaperlessClient(BASE, TOKEN, 5.0)
    caller = asyncio.ensure_future(client.assigned_asns())
    await asyncio.sleep(0)  # the caller waits for the read, which has not taken its first step
    task = client._read_task
    assert task is not None
    caller.cancel()  # the caller is cancelled ...
    await client.aclose()  # ... and the read, cancelled before it began, is a cancelled task
    assert task.cancelled()
    with pytest.raises(asyncio.CancelledError):  # the caller's own cancellation, not "unavailable"
        await caller


async def _canary_failures(calls: list[Callable[[], Any]]) -> list[BaseException]:
    failures: list[BaseException] = []
    for call in calls:
        try:
            await call()
        except BaseException as exc:  # the canary looks at every kind of failure
            failures.append(exc)
    return failures


def _assert_no_token(failures: list[BaseException], caplog, client: PaperlessClient) -> None:
    assert failures
    own = (PaperlessUnavailableError, client_module.TooWideToCheckError)
    for exc in failures:
        assert isinstance(exc, own), type(exc)  # every failure is one of the client's own errors
        rendered = "".join(traceback.format_exception(exc))
        for text in (str(exc), repr(exc), repr(exc.args), rendered):
            assert TOKEN not in text
        assert exc.__cause__ is None and exc.__context__ is None
    assert TOKEN not in caplog.text
    assert TOKEN not in repr(client) and TOKEN not in str(client)


async def test_token_never_in_errors_or_logs_of_ranges_and_checks(router, make, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    client = make()
    calls: list[Callable[[], Any]] = []
    for status in (401, 403, 406, 500):
        router.route(host="paperless.example.invalid").respond(status)
        calls += [
            lambda: client.assigned_asns(within=(1, 10)),
            lambda: client.assigned_asns(within=(1, 10), fresh=True),
            lambda: client.taken_among([1, 5000]),
        ]
        calls.append(client.highest_asn)
    router.route(host="paperless.example.invalid").mock(side_effect=httpx.ConnectError("boom"))
    calls += [lambda: client.taken_among([5]), lambda: client.assigned_asns(within=(1, 10))]
    failures = await _canary_failures(calls)
    # the own errors too: too wide to check, and a spread that cannot be checked one by one
    full_fake(router)
    too_wide = [i * 2000 for i in range(client_module.TAKEN_MAX_REQUESTS + 1)]
    failures += await _canary_failures([lambda: client.taken_among(too_wide)])
    assert any(isinstance(f, client_module.TooWideToCheckError) for f in failures)
    await client.taken_among([1, 2])  # and a success leaves nothing behind either
    _assert_no_token(failures, caplog, client)


async def test_token_never_in_errors_or_logs_of_retired_and_cancelled_reads(router, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    _entered, started, _release = held_read(router, SPREAD)
    client = PaperlessClient(BASE, TOKEN, 5.0)
    waiting = [
        asyncio.ensure_future(client.assigned_asns(within=(1, 10))),
        asyncio.ensure_future(client.assigned_asns(within=(1, 10), fresh=True)),
    ]
    await started.wait()
    await asyncio.sleep(0.02)
    await client.aclose()
    failures = list(await asyncio.gather(*waiting, return_exceptions=True))
    failures += await _canary_failures([lambda: client.assigned_asns(), client.next_asn])
    assert all(isinstance(f, PaperlessUnavailableError) for f in failures)
    _assert_no_token([f for f in failures if isinstance(f, BaseException)], caplog, client)
    await asyncio.sleep(0)
    gc.collect()
    assert "never retrieved" not in caplog.text
