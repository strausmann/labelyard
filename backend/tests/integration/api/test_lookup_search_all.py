# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""GET /api/v1/lookup/search: the search across integrations (#343).

The aggregate itself is patched where the route is the subject; ``test_search_service.py`` covers
its logic. All keys are fake.
"""

from __future__ import annotations

import logging
import typing
from typing import Any
from unittest.mock import AsyncMock, patch

import app.models  # noqa: F401
import pytest
from app.schemas.lookup import AggregateSearch, LookupHit, SearchGroup, SearchStatus
from app.services.lookup_service import UnknownAppError

from tests.integration.api.test_lookup_image import insert_key

pytestmark = pytest.mark.asyncio

SEARCH_ALL = "app.api.routes.lookup.search_all"
CANARY = "canary-search-text"


def _answer(**groups: object) -> AggregateSearch:
    return AggregateSearch(
        query_is_exact_id=False,
        exact=[],
        groups=[
            SearchGroup(
                app="spoolman",
                display_name="Spoolman",
                total=1,
                hits=[LookupHit(id="7", name="PLA", url="http://spoolman.internal.invalid/7")],
                status="ok",
                more=False,
            )
        ],
    )


def _args(mock: AsyncMock) -> tuple[Any, ...]:
    assert mock.await_args is not None
    return tuple(mock.await_args.args)


async def _get(client, path: str, key: str | None = None):
    return await client.get(path, headers={"X-Label-Hub-Key": key} if key else {})


async def test_requires_read_scope(api_client_with_seed) -> None:
    with patch(SEARCH_ALL, new=AsyncMock(return_value=_answer())) as svc:
        anonymous = await _get(api_client_with_seed, "/api/v1/lookup/search?q=pla")
    assert anonymous.status_code == 401
    svc.assert_not_called()


async def test_inbox_scope_refused(api_client_with_seed) -> None:
    key = await insert_key(["inbox"])
    with patch(SEARCH_ALL, new=AsyncMock(return_value=_answer())) as svc:
        resp = await _get(api_client_with_seed, "/api/v1/lookup/search?q=pla", key)
    assert resp.status_code == 403
    svc.assert_not_called()


async def test_a_read_key_gets_the_answer_with_defaults(api_client_with_seed) -> None:
    key = await insert_key(["read"])
    with patch(SEARCH_ALL, new=AsyncMock(return_value=_answer())) as svc:
        resp = await _get(api_client_with_seed, "/api/v1/lookup/search?q=pla", key)
    assert resp.status_code == 200, resp.text
    assert _args(svc)[:2] == ("pla", 5)  # default limit 5
    assert _args(svc)[2] is None  # no apps filter
    body = resp.json()
    assert set(body) == {"query_is_exact_id", "exact", "groups"}
    assert set(body["groups"][0]) == {"app", "display_name", "total", "hits", "status", "more"}


async def test_limit_and_apps_reach_the_service(api_client_with_seed) -> None:
    key = await insert_key(["read"])
    with patch(SEARCH_ALL, new=AsyncMock(return_value=_answer())) as svc:
        resp = await _get(
            api_client_with_seed, "/api/v1/lookup/search?q=pla&limit=20&apps=kept,grocy", key
        )
    assert resp.status_code == 200, resp.text
    assert _args(svc)[1] == 20
    assert _args(svc)[2] == frozenset({"kept", "grocy"})


@pytest.mark.parametrize(
    "path", ["q=a", "q=", "q=%20%20a%20", "", "q=pla&limit=0", "q=pla&limit=21"]
)
async def test_query_under_two_chars_is_422(api_client_with_seed, path: str) -> None:
    key = await insert_key(["read"])
    with patch(SEARCH_ALL, new=AsyncMock(return_value=_answer())) as svc:
        resp = await _get(api_client_with_seed, f"/api/v1/lookup/search?{path}", key)
    assert resp.status_code == 422
    svc.assert_not_called()


async def test_a_query_over_200_chars_is_422(api_client_with_seed) -> None:
    key = await insert_key(["read"])
    with patch(SEARCH_ALL, new=AsyncMock(return_value=_answer())) as svc:
        resp = await _get(api_client_with_seed, f"/api/v1/lookup/search?q={'x' * 201}", key)
    assert resp.status_code == 422
    svc.assert_not_called()


async def test_unknown_app_in_the_filter_is_422(api_client_with_seed) -> None:
    key = await insert_key(["read"])
    with patch(SEARCH_ALL, new=AsyncMock(side_effect=UnknownAppError("nope"))):
        resp = await _get(api_client_with_seed, "/api/v1/lookup/search?q=pla&apps=nope", key)
    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "integration_unknown_app"


async def test_query_not_in_any_body_or_log(
    api_client_with_seed, caplog: pytest.LogCaptureFixture
) -> None:
    key = await insert_key(["read"])
    queries = [CANARY, "z", f"{CANARY * 10}"]  # a good one, too short, too long
    seen: list[str] = []
    with caplog.at_level(logging.DEBUG):
        for query in queries:
            with patch(SEARCH_ALL, new=AsyncMock(return_value=_answer())):
                seen.append(
                    (await _get(api_client_with_seed, f"/api/v1/lookup/search?q={query}", key)).text
                )
            with patch(SEARCH_ALL, new=AsyncMock(side_effect=UnknownAppError(query))):
                seen.append(
                    (
                        await _get(
                            api_client_with_seed, f"/api/v1/lookup/search?q={query}&apps=nope", key
                        )
                    ).text
                )
    assert all(CANARY not in body for body in seen)
    assert "z" not in "".join(s for s in seen if '"input"' in s)  # no echoed input at all
    assert CANARY not in caplog.text


async def test_the_links_move_to_the_web_address(api_client_with_seed) -> None:
    key = await insert_key(["read"])
    with (
        patch(SEARCH_ALL, new=AsyncMock(return_value=_answer())),
        patch("app.api.routes.lookup._public_link", return_value=None) as link,
    ):
        resp = await _get(api_client_with_seed, "/api/v1/lookup/search?q=pla", key)
    assert resp.json()["groups"][0]["hits"][0]["url"] is None
    link.assert_called_once()
    assert link.call_args.args[:2] == ("spoolman", "http://spoolman.internal.invalid/7")


async def test_status_strings_are_fixed() -> None:
    assert set(typing.get_args(SearchStatus)) == {"ok", "unreachable", "timeout", "error"}


async def test_route_is_not_shadowed_by_app_route(api_client_with_seed) -> None:
    key = await insert_key(["read"])
    with patch(SEARCH_ALL, new=AsyncMock(return_value=_answer())) as svc:
        resp = await _get(api_client_with_seed, "/api/v1/lookup/search?q=pla", key)
    assert resp.status_code == 200  # not "app 'search' is not one of snipeit, grocy, ..."
    svc.assert_awaited_once()


async def test_aggregate_counts_as_one_request(api_client_with_seed) -> None:
    """A key allowed two requests a minute: two aggregates pass, the third is refused."""
    key = await insert_key(["read"], rate=2)
    with patch(SEARCH_ALL, new=AsyncMock(return_value=_answer())):
        codes = [
            (await _get(api_client_with_seed, "/api/v1/lookup/search?q=pla", key)).status_code
            for _ in range(3)
        ]
    assert codes == [200, 200, 429]


async def test_blank_query_on_the_per_integration_route_still_lists_everything(
    api_client_with_seed,
) -> None:
    from app.integrations.base import SearchHits

    key = await insert_key(["read"])
    found = SearchHits(hits=(LookupHit(id="7", name="PLA"),), total=1)
    with patch(
        "app.api.routes.lookup._lookup_service.search", new=AsyncMock(return_value=found)
    ) as svc:
        resp = await _get(api_client_with_seed, "/api/v1/lookup/spoolman", key)
    assert resp.status_code == 200
    svc.assert_awaited_once_with("spoolman", "", offset=0, limit=50)
