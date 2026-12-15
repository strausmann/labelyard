# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from typing import Any
from unittest.mock import patch

import httpx
import pytest
import respx
from app.integrations.snipeit.plugin import (
    SnipeITAmbiguousLocationError,
    SnipeITLocationSearchTruncatedError,
    SnipeITNotFoundError,
    SnipeITPlugin,
)
from app.services.errors import (
    AmbiguousLookupError,
    AppLookupNotFoundError,
    LookupTooBroadError,
)

from tests.unit.integrations._bound import bound

# ---------------------------------------------------------------------------
# Settings fixture — env vars are read by the plugin constructor via get_settings()
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _stub_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the plugin at a fake host. respx mocks the actual HTTP."""
    monkeypatch.setenv("LABELYARD_SNIPEIT_URL", "https://snipe-it.example")
    monkeypatch.setenv("LABELYARD_SNIPEIT_API_KEY", "test-key")
    monkeypatch.setenv("LABELYARD_SNIPEIT_TIMEOUT", "5.0")
    # Clear the lru_cache so the plugin picks up the patched env vars.
    from app.config import get_settings

    get_settings.cache_clear()


def test_not_found_error_is_app_lookup_not_found() -> None:
    """All concrete NotFoundErrors must inherit from AppLookupNotFoundError.

    Ensures the aggregator can catch any client's not-found in a single clause.
    """
    from app.integrations.grocy.plugin import GrocyNotFoundError
    from app.integrations.spoolman.plugin import SpoolmanNotFoundError
    from app.services.errors import AppLookupNotFoundError

    assert issubclass(SnipeITNotFoundError, AppLookupNotFoundError)
    assert issubclass(GrocyNotFoundError, AppLookupNotFoundError)
    assert issubclass(SpoolmanNotFoundError, AppLookupNotFoundError)


@pytest.mark.asyncio
@respx.mock
async def test_lookup_asset_returns_label_data() -> None:
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/ASSET-12345").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 123,
                "asset_tag": "ASSET-12345",
                "name": "MacBook Pro 16",
                "serial": "C02XYZ",
            },
        )
    )

    client = bound(SnipeITPlugin)
    data = await client.lookup("ASSET-12345")

    assert data.title == "MacBook Pro 16"
    assert data.primary_id == "ASSET-12345"
    assert data.qr_payload == "https://snipe-it.example/hardware/123"
    assert data.source_app == "snipeit"
    assert data.secondary == ("S/N: C02XYZ",)


@pytest.mark.asyncio
@respx.mock
async def test_lookup_asset_404_raises_not_found() -> None:
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/UNKNOWN").mock(
        return_value=httpx.Response(404)
    )

    client = bound(SnipeITPlugin)

    with pytest.raises(SnipeITNotFoundError, match="UNKNOWN"):
        await client.lookup("UNKNOWN")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_asset_without_serial_has_no_secondary_line() -> None:
    """Missing optional serial field must not add a 'S/N: None' line."""
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/A-1").mock(
        return_value=httpx.Response(
            200,
            json={"id": 1, "asset_tag": "A-1", "name": "Thing"},
        )
    )

    client = bound(SnipeITPlugin)
    data = await client.lookup("A-1")

    assert data.secondary == ()


@pytest.mark.asyncio
@respx.mock
async def test_lookup_strips_trailing_slash_from_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """base_url='https://snipe-it.example/' must not produce a double slash."""
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/A-1").mock(
        return_value=httpx.Response(200, json={"id": 1, "asset_tag": "A-1", "name": "Thing"})
    )
    # Trailing slash is injected via env var — the plugin must strip it.
    from app.config import get_settings

    monkeypatch.setenv("LABELYARD_SNIPEIT_URL", "https://snipe-it.example/")
    get_settings.cache_clear()
    client = bound(SnipeITPlugin)
    data = await client.lookup("A-1")
    assert data.qr_payload == "https://snipe-it.example/hardware/1"


@pytest.mark.asyncio
@respx.mock
async def test_lookup_missing_id_raises_value_error() -> None:
    """Snipe-IT response without 'id' field must fail loudly.

    Regression guard: must not silently produce …/hardware/None.
    """
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/A-1").mock(
        return_value=httpx.Response(
            200,
            json={"asset_tag": "A-1", "name": "Broken Asset"},  # no 'id'
        )
    )
    client = bound(SnipeITPlugin)
    with pytest.raises(ValueError, match="missing required field 'id'"):
        await client.lookup("A-1")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_5xx_raises_httpx_error() -> None:
    """A 500 from upstream must surface as httpx.HTTPStatusError (no swallowing)."""
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/A-1").mock(
        return_value=httpx.Response(500)
    )
    client = bound(SnipeITPlugin)
    with pytest.raises(httpx.HTTPStatusError):
        await client.lookup("A-1")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_url_encodes_asset_tag() -> None:
    """Asset tags with special chars (/, ?, space) must be percent-encoded."""
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/A.1-test_x").mock(
        return_value=httpx.Response(
            200,
            json={"id": 1, "asset_tag": "A.1-test_x", "name": "Thing"},
        )
    )
    client = bound(SnipeITPlugin)
    data = await client.lookup("A.1-test_x")
    assert data.title == "Thing"


@pytest.mark.asyncio
@respx.mock
async def test_lookup_sends_bearer_auth_header(monkeypatch: pytest.MonkeyPatch) -> None:
    """lookup() must send Authorization: Bearer … and Accept: application/json."""
    from app.config import get_settings

    monkeypatch.setenv("LABELYARD_SNIPEIT_API_KEY", "secret-key-42")
    get_settings.cache_clear()

    route = respx.get("https://snipe-it.example/api/v1/hardware/bytag/A-1").mock(
        return_value=httpx.Response(200, json={"id": 1, "asset_tag": "A-1", "name": "T"})
    )
    client = bound(SnipeITPlugin)
    await client.lookup("A-1")

    assert route.called
    sent_request = route.calls.last.request
    assert sent_request.headers["Authorization"] == "Bearer secret-key-42"
    assert sent_request.headers["Accept"] == "application/json"


@pytest.mark.asyncio
@respx.mock
async def test_lookup_reuses_http_client_across_calls() -> None:
    """The plugin must reuse a single AsyncClient — no new connection per lookup().

    Two consecutive lookups must use the SAME AsyncClient instance so TCP/TLS
    connections are pooled rather than re-established on every call.
    """
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/A-1").mock(
        return_value=httpx.Response(200, json={"id": 1, "asset_tag": "A-1", "name": "T"})
    )
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/A-2").mock(
        return_value=httpx.Response(200, json={"id": 2, "asset_tag": "A-2", "name": "U"})
    )

    instances: list[httpx.AsyncClient] = []
    real_init = httpx.AsyncClient.__init__

    def capturing_init(self: httpx.AsyncClient, *args: object, **kwargs: object) -> None:
        real_init(self, *args, **kwargs)
        instances.append(self)

    with patch.object(httpx.AsyncClient, "__init__", capturing_init):
        plugin = bound(SnipeITPlugin)
        await plugin.lookup("A-1")
        await plugin.lookup("A-2")

    await plugin.aclose()

    assert len(instances) == 1, (
        f"Expected exactly one AsyncClient to be created (connection pooling), "
        f"but {len(instances)} were created"
    )


# ---------------------------------------------------------------------------
# E-INT: locations (`loc:<id>`) and numeric asset ids
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_by_loc_prefix() -> None:
    route = respx.get("https://snipe-it.example/api/v1/locations/17").mock(
        return_value=httpx.Response(
            200, json={"id": 17, "name": "Basement shelf 3", "address": "Cellar"}
        )
    )
    data = await bound(SnipeITPlugin).lookup("loc:17")

    assert route.called
    assert data.title == "Basement shelf 3"
    assert data.primary_id == "loc:17"
    assert data.qr_payload == "https://snipe-it.example/locations/17"
    assert data.source_app == "snipeit"
    assert data.secondary == ("Cellar",)


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_never_touches_the_asset_endpoints() -> None:
    respx.get("https://snipe-it.example/api/v1/locations/3").mock(
        return_value=httpx.Response(200, json={"id": 3, "name": "Rack"})
    )
    asset = respx.get(url__regex=r"https://snipe-it\.example/api/v1/hardware/.*")
    await bound(SnipeITPlugin).lookup("loc:3")
    assert not asset.called


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404),
        httpx.Response(200, json={"status": "error", "messages": "Location does not exist."}),
    ],
)
async def test_lookup_unknown_location_raises_not_found(response: httpx.Response) -> None:
    respx.get("https://snipe-it.example/api/v1/locations/99").mock(return_value=response)
    with pytest.raises(SnipeITNotFoundError, match="99"):
        await bound(SnipeITPlugin).lookup("loc:99")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_5xx_raises_httpx_error() -> None:
    respx.get("https://snipe-it.example/api/v1/locations/1").mock(return_value=httpx.Response(500))
    with pytest.raises(httpx.HTTPStatusError):
        await bound(SnipeITPlugin).lookup("loc:1")


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("bad", ["loc:", "loc:1/2", "loc:a b", "loc:..", "loc:" + "x" * 65])
async def test_lookup_location_with_an_unusable_value_is_not_found_without_a_request(
    bad: str,
) -> None:
    anything = respx.route().mock(return_value=httpx.Response(200, json={"id": 1}))
    with pytest.raises(SnipeITNotFoundError):
        await bound(SnipeITPlugin).lookup(bad)
    assert not anything.called


# --- location codes (`loc:SH-A01-D03`): resolved by name, never "not found" unasked (#236) ---

_SEARCH = "https://snipe-it.example/api/v1/locations"
_EM = "\u2014"
_EN = "\u2013"


def _row(i: int, name: str) -> dict[str, object]:
    return {"id": i, "name": name, "address": None}


def _rows(*rows: tuple[int, str]) -> httpx.Response:
    return httpx.Response(200, json={"total": len(rows), "rows": [_row(i, n) for i, n in rows]})


def _paged(names: list[tuple[int, str]], *, total: int | None = None) -> Any:
    """A Snipe-IT list answer that honours ``offset`` and ``limit`` like the real API."""

    def answer(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        limit = int(request.url.params["limit"])
        page = [_row(i, n) for i, n in names[offset : offset + limit]]
        return httpx.Response(
            200, json={"total": len(names) if total is None else total, "rows": page}
        )

    return answer


def _fillers(count: int) -> list[tuple[int, str]]:
    return [(1000 + n, f"SH-1{n}") for n in range(count)]


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_resolves_an_exact_name_match() -> None:
    route = respx.get(_SEARCH, params={"search": "SH-A01-D03"}).mock(
        return_value=_rows((9, "SH-A01-D03-X1"), (7, "SH-A01-D03"))
    )
    data = await bound(SnipeITPlugin).lookup("loc:SH-A01-D03")

    assert route.called
    assert data.title == "SH-A01-D03"
    assert data.primary_id == "loc:7"
    assert data.qr_payload == "https://snipe-it.example/locations/7"


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_pins_the_search_query() -> None:
    route = respx.get(_SEARCH).mock(return_value=_rows((7, "SH-1")))
    await bound(SnipeITPlugin).lookup("loc:SH-1")

    query = route.calls.last.request.url.params
    assert dict(query) == {"search": "SH-1", "limit": "100", "offset": "0"}


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("sep", ["-", _EN, _EM])
async def test_lookup_location_code_matches_a_name_with_a_title(sep: str) -> None:
    respx.get(_SEARCH, params={"search": "SH-A01-D03"}).mock(
        return_value=_rows((8, f"SH-A01-D03 {sep} Desk drawer 3"), (9, "SH-A01-D030"))
    )
    data = await bound(SnipeITPlugin).lookup("loc:SH-A01-D03")
    assert data.primary_id == "loc:8"
    assert data.title == f"SH-A01-D03 {sep} Desk drawer 3"


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("scanned", "name"),
    [("sh-a01-d03", "SH-A01-D03"), ("SH-A01-D03", "sh-a01-d03"), ("sh-1", f"SH-1 {_EM} Box")],
)
async def test_lookup_location_code_ignores_case(scanned: str, name: str) -> None:
    respx.get(_SEARCH).mock(return_value=_rows((3, name)))
    data = await bound(SnipeITPlugin).lookup(f"loc:{scanned}")
    assert data.primary_id == "loc:3"


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_never_calls_the_id_endpoint() -> None:
    respx.get(_SEARCH, params={"search": "SH-1"}).mock(return_value=_rows((1, "SH-1")))
    by_id = respx.get(url__regex=r"https://snipe-it\.example/api/v1/locations/.+")
    await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert not by_id.called


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        _rows(),
        _rows(
            (9, "SH-A01-D03-X1"), (5, "OTHER-SH-A01-D03"), (6, "SH-A01-D03Z"), (4, "SH-A01-D03-")
        ),
        _rows((9, "SH-A01-D03 -X"), (5, "SH-A01-D03 x Title")),
    ],
)
async def test_lookup_location_code_without_an_exact_match_is_not_found(
    response: httpx.Response,
) -> None:
    route = respx.get(_SEARCH, params={"search": "SH-A01-D03"}).mock(return_value=response)
    with pytest.raises(SnipeITNotFoundError, match="has the code 'SH-A01-D03'"):
        await bound(SnipeITPlugin).lookup("loc:SH-A01-D03")
    assert route.called


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("name", "matches"),
    [
        ("SH", True),
        ("SH - Shelf", True),  # code, spaced dash, title: the title may be anything
        ("SH-A01 - D03", False),  # a dash without spaces belongs to a longer code
        ("SH-A01", False),
        ("SH -Shelf", False),  # the dash needs a space on both sides
    ],
)
async def test_lookup_location_code_title_rule_needs_a_spaced_dash(
    name: str, matches: bool
) -> None:
    respx.get(_SEARCH).mock(return_value=_rows((3, name)))
    if matches:
        assert (await bound(SnipeITPlugin).lookup("loc:SH")).primary_id == "loc:3"
    else:
        with pytest.raises(SnipeITNotFoundError):
            await bound(SnipeITPlugin).lookup("loc:SH")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_finds_an_exact_match_on_the_second_page() -> None:
    names = [*_fillers(120), (7, "SH-1"), *_fillers(10)]
    route = respx.get(_SEARCH).mock(side_effect=_paged(names))
    data = await bound(SnipeITPlugin).lookup("loc:SH-1")

    assert data.primary_id == "loc:7"
    assert [c.request.url.params["offset"] for c in route.calls] == ["0", "100"]


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_finds_a_duplicate_on_the_second_page() -> None:
    names = [(7, "SH-1"), *_fillers(130), (8, f"SH-1 {_EM} Again")]
    respx.get(_SEARCH).mock(side_effect=_paged(names))
    with pytest.raises(SnipeITAmbiguousLocationError) as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert [c["id"] for c in caught.value.candidates] == [7, 8]
    assert caught.value.total == 2


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_pages_until_a_short_page_when_total_is_missing() -> None:
    names = [*_fillers(100), (7, "SH-1")]

    def answer(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        return httpx.Response(
            200, json={"rows": [_row(i, n) for i, n in names[offset : offset + 100]]}
        )

    respx.get(_SEARCH).mock(side_effect=answer)
    data = await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert data.primary_id == "loc:7"


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_announced_total_over_the_cap_is_refused_after_one_request() -> (
    None
):
    route = respx.get(_SEARCH).mock(side_effect=_paged(_fillers(100) * 30, total=3000))
    with pytest.raises(SnipeITLocationSearchTruncatedError, match="too many") as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert route.call_count == 1  # no amplification: the total says it is too large
    assert (caught.value.status, caught.value.code) == (422, "app-lookup-too-broad")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_stops_at_the_page_cap_when_no_total_is_announced() -> None:
    def endless(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"rows": [_row(i, f"SH-1{i}") for i in range(100)]})

    route = respx.get(_SEARCH).mock(side_effect=endless)
    with pytest.raises(SnipeITLocationSearchTruncatedError, match="too many"):
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert route.call_count == 20


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_a_slow_first_page_stays_an_upstream_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One slow request is a slow Snipe-IT, not a code that is too broad: no 422, no blame."""
    monkeypatch.setattr("app.integrations.snipeit.plugin._LOCATION_SEARCH_BUDGET_S", 0.05)

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.2)
        return httpx.Response(200, json={"total": 1, "rows": [_row(7, "SH-1")]})

    respx.get(_SEARCH).mock(side_effect=slow)
    with pytest.raises(TimeoutError) as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert not isinstance(caught.value, SnipeITLocationSearchTruncatedError)


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_answers_too_broad_when_a_later_page_runs_out_of_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.integrations.snipeit.plugin._LOCATION_SEARCH_BUDGET_S", 0.1)

    async def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] != "0":
            await asyncio.sleep(0.5)
        return httpx.Response(
            200, json={"total": 250, "rows": [_row(i, f"SH-1{i}") for i in range(100)]}
        )

    respx.get(_SEARCH).mock(side_effect=answer)
    with pytest.raises(SnipeITLocationSearchTruncatedError, match="took too long") as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert caught.value.code == "app-lookup-too-broad"


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_a_timeout_raised_by_the_upstream_call_is_not_the_budget() -> (
    None
):
    respx.get(_SEARCH).mock(side_effect=TimeoutError("not our budget"))
    with pytest.raises(TimeoutError, match="not our budget") as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert not isinstance(caught.value, SnipeITLocationSearchTruncatedError)


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_candidate_names_are_cleaned_and_capped() -> None:
    long_name = "SH-1 - " + "x" * 300
    rows = [
        _row(1, "SH-1 - Box\x07\x1b[31m"),
        _row(2, long_name),
    ]
    respx.get(_SEARCH).mock(return_value=httpx.Response(200, json={"total": 2, "rows": rows}))
    with pytest.raises(SnipeITAmbiguousLocationError) as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")

    first, second = caught.value.candidates
    assert first["name"] == "SH-1 - Box[31m"  # control characters are gone
    assert len(second["name"]) == 120 and second["name"].endswith("\u2026")


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("announced", [250, 160])
async def test_lookup_location_code_a_short_page_before_the_total_is_an_upstream_failure(
    announced: int,
) -> None:
    """Page 2 is empty (250) or short (160 needs 60 more but has 50): never complete."""
    names = _fillers(100) if announced == 250 else _fillers(150)
    route = respx.get(_SEARCH).mock(side_effect=_paged(names, total=announced))
    with pytest.raises(ValueError, match="incomplete") as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert not isinstance(caught.value, SnipeITNotFoundError)
    assert route.call_count == 2


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "second_page",
    [
        {"status": "error", "messages": "nope"},
        {"total": 150},  # rows missing
        {"total": 150, "rows": "x"},  # rows no list
    ],
)
async def test_lookup_location_code_a_bad_later_page_never_yields_a_partial_answer(
    second_page: dict[str, object],
) -> None:
    """One exact match on page 1 must not succeed while page 2 (a possible duplicate) is unseen."""

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "0":
            rows = [_row(7, "SH-1"), *[_row(1000 + i, f"SH-1{i}") for i in range(99)]]
            return httpx.Response(200, json={"total": 150, "rows": rows})
        return httpx.Response(200, json=second_page)

    route = respx.get(_SEARCH).mock(side_effect=answer)
    with pytest.raises(ValueError, match="incomplete"):
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert route.call_count == 2


def test_the_search_errors_are_not_not_found() -> None:
    assert not issubclass(SnipeITAmbiguousLocationError, AppLookupNotFoundError)
    assert issubclass(SnipeITAmbiguousLocationError, AmbiguousLookupError)
    assert issubclass(SnipeITLocationSearchTruncatedError, LookupTooBroadError)
    assert not issubclass(SnipeITLocationSearchTruncatedError, AppLookupNotFoundError)


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_ambiguity_carries_validated_candidates_and_the_total() -> None:
    rows: list[dict[str, object]] = [_row(n, f"SH-1 {_EM} Box {n}") for n in range(1, 13)]
    rows.insert(
        2, {"id": "<script>", "name": "SH-1"}
    )  # an id that is no integer: counted, not listed
    respx.get(_SEARCH).mock(return_value=httpx.Response(200, json={"total": 13, "rows": rows}))
    with pytest.raises(SnipeITAmbiguousLocationError) as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")

    error = caught.value
    assert error.total == 13  # twelve named boxes and the one with the odd id
    assert [c["id"] for c in error.candidates] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert error.candidates[0] == {"id": 1, "name": f"SH-1 {_EM} Box 1"}
    assert error.detail() == {"candidates": list(error.candidates), "total": 13}
    assert "<script>" not in repr(error.detail())


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
async def test_lookup_location_code_upstream_error_raises_httpx_error(status: int) -> None:
    respx.get(_SEARCH, params={"search": "SH-1"}).mock(return_value=httpx.Response(status))
    with pytest.raises(httpx.HTTPStatusError):
        await bound(SnipeITPlugin).lookup("loc:SH-1")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_upstream_error_on_a_later_page_propagates() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "0":
            return httpx.Response(200, json={"total": 150, "rows": [_row(1, "X")] * 100})
        return httpx.Response(503)

    respx.get(_SEARCH).mock(side_effect=answer)
    with pytest.raises(httpx.HTTPStatusError):
        await bound(SnipeITPlugin).lookup("loc:SH-1")


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("error", [httpx.ConnectError("down"), httpx.ReadTimeout("slow")])
async def test_lookup_location_code_network_error_propagates(error: httpx.HTTPError) -> None:
    respx.get(_SEARCH, params={"search": "SH-1"}).mock(side_effect=error)
    with pytest.raises(type(error)):
        await bound(SnipeITPlugin).lookup("loc:SH-1")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_non_object_answer_is_a_value_error() -> None:
    route = respx.get(_SEARCH).mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(ValueError, match="not an object"):
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert route.called


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "body",
    [
        {"rows": "x"},
        {},
        {"total": 0},
        {"status": "error", "messages": "nope"},
    ],
)
async def test_lookup_location_code_a_malformed_first_page_is_an_upstream_failure(
    body: object,
) -> None:
    route = respx.get(_SEARCH).mock(return_value=httpx.Response(200, json=body))
    with pytest.raises(ValueError, match="incomplete") as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert not isinstance(caught.value, SnipeITNotFoundError)
    assert route.called


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("bad_row", ["x", None, {"id": 3}, {"id": 3, "name": 5}])
async def test_lookup_location_code_a_row_without_a_string_name_is_an_upstream_failure(
    bad_row: object,
) -> None:
    """A location's name is mandatory in Snipe-IT: a row without one is a broken answer."""
    rows = [_row(7, "SH-1"), bad_row]
    respx.get(_SEARCH).mock(return_value=httpx.Response(200, json={"total": 2, "rows": rows}))
    with pytest.raises(ValueError, match="incomplete") as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert not isinstance(caught.value, SnipeITNotFoundError)


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_a_bad_row_on_a_later_page_is_an_upstream_failure() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "0":
            rows = [_row(1000 + i, f"SH-1{i}") for i in range(100)]
            return httpx.Response(200, json={"total": 101, "rows": rows})
        return httpx.Response(200, json={"total": 101, "rows": [{"id": 5}]})

    respx.get(_SEARCH).mock(side_effect=answer)
    with pytest.raises(ValueError, match="incomplete"):
        await bound(SnipeITPlugin).lookup("loc:SH-1")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_pages_by_the_size_snipe_it_clamps_the_limit_to() -> None:
    """MAX_RESULTS clamps ``limit``: the step follows the first page, the match is on page 3."""
    names = [*_fillers(100), (7, "SH-1"), *_fillers(10)]  # 111 rows
    seen: list[tuple[str, str]] = []

    def clamped(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        seen.append((request.url.params["offset"], request.url.params["limit"]))
        page = [_row(i, n) for i, n in names[offset : offset + 50]]  # never more than 50
        return httpx.Response(200, json={"total": len(names), "rows": page})

    respx.get(_SEARCH).mock(side_effect=clamped)
    data = await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert data.primary_id == "loc:7"
    assert seen == [("0", "100"), ("50", "50"), ("100", "50")]


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_a_page_shorter_than_the_clamped_step_is_incomplete() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        count = 50 if offset == 0 else 30  # step 50, then a page of 30 before total 150
        return httpx.Response(
            200, json={"total": 150, "rows": [_row(offset + i, f"SH-1{i}") for i in range(count)]}
        )

    respx.get(_SEARCH).mock(side_effect=answer)
    with pytest.raises(ValueError, match="incomplete"):
        await bound(SnipeITPlugin).lookup("loc:SH-1")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_the_request_cap_holds_with_a_clamped_step() -> None:
    def endless(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"rows": [_row(i, f"SH-1{i}") for i in range(50)]})

    route = respx.get(_SEARCH).mock(side_effect=endless)
    with pytest.raises(SnipeITLocationSearchTruncatedError, match="too many"):
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert route.call_count == 20  # 2000 rows would be 40 pages of 50: the request cap is 20


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_numeric_id_still_uses_the_id_endpoint() -> None:
    by_id = respx.get("https://snipe-it.example/api/v1/locations/17").mock(
        return_value=httpx.Response(200, json={"id": 17, "name": "Shelf"})
    )
    search = respx.get(_SEARCH, params={"search": "17"})
    data = await bound(SnipeITPlugin).lookup("loc:17")
    assert by_id.called
    assert not search.called
    assert data.primary_id == "loc:17"


@pytest.mark.asyncio
@respx.mock
async def test_lookup_numeric_value_falls_back_to_the_asset_id() -> None:
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/42").mock(
        return_value=httpx.Response(
            200, json={"status": "error", "messages": "Asset does not exist."}
        )
    )
    by_id = respx.get("https://snipe-it.example/api/v1/hardware/42").mock(
        return_value=httpx.Response(200, json={"id": 42, "asset_tag": "HH-0042", "name": "Drill"})
    )
    data = await bound(SnipeITPlugin).lookup("42")

    assert by_id.called
    assert data.title == "Drill"
    assert data.qr_payload == "https://snipe-it.example/hardware/42"


@pytest.mark.asyncio
@respx.mock
async def test_lookup_numeric_asset_tag_wins_over_the_id() -> None:
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/1001").mock(
        return_value=httpx.Response(200, json={"id": 7, "asset_tag": "1001", "name": "Tagged"})
    )
    by_id = respx.get("https://snipe-it.example/api/v1/hardware/1001")
    data = await bound(SnipeITPlugin).lookup("1001")

    assert data.title == "Tagged"
    assert not by_id.called


@pytest.mark.asyncio
@respx.mock
async def test_lookup_numeric_unknown_everywhere_is_not_found() -> None:
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/5").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://snipe-it.example/api/v1/hardware/5").mock(return_value=httpx.Response(404))
    with pytest.raises(SnipeITNotFoundError, match="5"):
        await bound(SnipeITPlugin).lookup("5")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_non_numeric_tag_never_tries_the_id_endpoint() -> None:
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/NOPE").mock(
        return_value=httpx.Response(404)
    )
    by_id = respx.get("https://snipe-it.example/api/v1/hardware/NOPE")
    with pytest.raises(SnipeITNotFoundError):
        await bound(SnipeITPlugin).lookup("NOPE")
    assert not by_id.called


# ---------------------------------------------------------------------------
# Identifier validation: dots survive quote() and httpx collapses dot-segments,
# so ".." would reach /api/v1/hardware. Nothing unsafe may leave the hub.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "bad",
    [
        "..", ".", "...", "a/b", "../x", "%2e%2e", "a%2Fb", "a?b", "a#b", "a b", " ", "",
        "a\\b", "x" * 65, "é1", "A/1 test",
        "loc:", "loc:1/2", "loc:..", "loc:a?b", "loc:a#b", "loc:%2e%2e", "loc:é1", "loc:a&limit=1",
    ],
)  # fmt: skip
async def test_lookup_rejects_unsafe_identifiers_without_a_request(bad: str) -> None:
    anything = respx.route().mock(return_value=httpx.Response(200, json={"id": 1}))
    with pytest.raises(SnipeITNotFoundError):
        await bound(SnipeITPlugin).lookup(bad)
    assert not anything.called


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("tag", ["HH-AK0042", "A_1", "ab.cd", "x" * 64, "2024.001"])
async def test_lookup_accepts_realistic_asset_tags(tag: str) -> None:
    route = respx.get(f"https://snipe-it.example/api/v1/hardware/bytag/{tag}").mock(
        return_value=httpx.Response(200, json={"id": 3, "asset_tag": tag, "name": "Thing"})
    )
    data = await bound(SnipeITPlugin).lookup(tag)
    assert route.called
    assert data.title == "Thing"


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("body", [[], "text", 5])
async def test_lookup_non_object_responses_are_a_clean_error(body: object) -> None:
    respx.get("https://snipe-it.example/api/v1/hardware/bytag/A-1").mock(
        return_value=httpx.Response(200, json=body)
    )
    respx.get("https://snipe-it.example/api/v1/locations/4").mock(
        return_value=httpx.Response(200, json=body)
    )
    with pytest.raises(ValueError, match="not an object"):
        await bound(SnipeITPlugin).lookup("A-1")
    with pytest.raises(ValueError, match="not an object"):
        await bound(SnipeITPlugin).lookup("loc:4")


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_candidate_names_lose_bidi_and_zero_width_characters() -> None:
    spoof = "SH-1 - Box\u202e\u2066\u200b\ufeff\u200f\u2028Evil"
    rows = [_row(1, spoof), _row(2, "SH-1 - \u200b\u202e"), _row(3, "SH-1")]
    respx.get(_SEARCH).mock(return_value=httpx.Response(200, json={"total": 3, "rows": rows}))
    with pytest.raises(SnipeITAmbiguousLocationError) as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")

    error = caught.value
    assert error.total == 3
    names = {c["id"]: c["name"] for c in error.candidates}
    assert names == {1: "SH-1 - BoxEvil", 2: "SH-1 -", 3: "SH-1"}


def test_candidates_omit_a_name_that_is_empty_once_cleaned_but_the_caller_still_counts_it() -> None:
    from app.integrations.snipeit.plugin import _candidates

    hits = [{"id": 1, "name": "\u200b\u202e"}, {"id": 2, "name": "SH-1"}]
    assert _candidates(hits) == [{"id": 2, "name": "SH-1"}]


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_refuses_at_once_when_the_step_cannot_reach_the_total() -> None:
    """Snipe-IT clamps the limit to 1 row and announces 150: 150 requests would be an amplifier."""

    def one_row(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        return httpx.Response(200, json={"total": 150, "rows": [_row(offset, f"SH-1{offset}")]})

    route = respx.get(_SEARCH).mock(side_effect=one_row)
    with pytest.raises(SnipeITLocationSearchTruncatedError, match="too many") as caught:
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert route.call_count == 1  # 20 requests of 1 row cannot read 150
    assert caught.value.code == "app-lookup-too-broad"


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_without_a_total_a_short_first_page_costs_two_requests() -> None:
    """No total to say it is the end: one more request, empty, then done; the page-1 hit stands."""

    def answer(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        rows = [_row(7, "SH-1"), _row(8, "SH-1-X")] if offset == 0 else []
        return httpx.Response(200, json={"rows": rows})

    route = respx.get(_SEARCH).mock(side_effect=answer)
    data = await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert data.primary_id == "loc:7"
    assert [c.request.url.params["offset"] for c in route.calls] == ["0", "2"]


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_a_clamp_without_a_total_reads_on_until_a_short_page() -> None:
    names = [*_fillers(60), (7, "SH-1"), *_fillers(59)]  # 120 rows, clamped to 50 per page

    def answer(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        return httpx.Response(
            200, json={"rows": [_row(i, n) for i, n in names[offset : offset + 50]]}
        )

    route = respx.get(_SEARCH).mock(side_effect=answer)
    data = await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert data.primary_id == "loc:7"
    assert [c.request.url.params["offset"] for c in route.calls] == ["0", "50", "100"]


@pytest.mark.asyncio
@respx.mock
async def test_lookup_location_code_total_beyond_the_clamped_reach_is_refused_at_once() -> None:
    """Clamped to 10 rows a page, 20 requests read 200 rows: a total of 300 cannot be completed."""

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"total": 300, "rows": [_row(i, f"SH-1{i}") for i in range(10)]}
        )

    route = respx.get(_SEARCH).mock(side_effect=answer)
    with pytest.raises(SnipeITLocationSearchTruncatedError, match="too many"):
        await bound(SnipeITPlugin).lookup("loc:SH-1")
    assert route.call_count == 1
