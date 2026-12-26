# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN routes answer only codes their OpenAPI entry lists, in one body shape.

A connection without address or token is ``integration_not_configured`` in the envelope of the ASN
API (not a problem body, and not the 503 of a stopping hub). Every host is invented.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
from app.asn.errors import ERRORS

from tests.integration.api.asn_support import CONNECTIONS, make_series, seed_reservation
from tests.integration.api.inbox_support import Hub, running_hub

pytestmark = pytest.mark.asyncio

NOT_SET_UP = "integration_not_configured"
BASE = f"{CONNECTIONS}/default"
ASN = "/api/v1/asn"


@pytest_asyncio.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as running:
        yield running


async def _default_series(hub: Hub) -> tuple[dict[str, str], str]:
    admin = await hub.make_key("admin")
    series = await make_series(hub, admin, "default", range_from=20001, range_to=20100)
    return admin, str(series["id"])


def _assert_not_set_up(response: httpx.Response) -> None:
    assert response.status_code == 503, response.text
    detail: dict[str, Any] = response.json()["detail"]
    assert set(detail) == {"error_code", "error_message", "error_detail"}, detail
    assert detail["error_code"] == NOT_SET_UP
    assert "Retry-After" not in response.headers  # asking again cannot help


@pytest.mark.parametrize("mode", ["fill_gaps", "continue"])
async def test_the_numbers_of_an_unconfigured_connection(hub: Hub, mode: str) -> None:
    admin, series = await _default_series(hub)
    query = {"connection": "default", "series": series, "mode": mode}

    _assert_not_set_up(await hub.client.get(f"{ASN}/numbers", params=query, headers=admin))


async def test_the_other_reads_of_an_unconfigured_connection(hub: Hub) -> None:
    admin, _series = await _default_series(hub)

    for response in (
        await hub.client.get(f"{BASE}/series/summary", headers=admin),
        await hub.client.get(f"{BASE}/prefix-check", headers=admin),
        await hub.client.post(f"{BASE}/prefix-confirmation", json={"prefix": "ASN"}, headers=admin),
    ):
        _assert_not_set_up(response)


@pytest.mark.parametrize("action", ["lost", "release"])
async def test_lost_and_release_of_an_unconfigured_connection(hub: Hub, action: str) -> None:
    admin, series = await _default_series(hub)
    await seed_reservation("default", series, 20005, "printed")

    response = await hub.client.post(
        f"{BASE}/numbers/20005/{action}", json={"confirm_label_destroyed": True}, headers=admin
    )

    _assert_not_set_up(response)


def _text(responses: dict[str, Any], status: int) -> str:
    return str(responses.get(str(status), {}).get("description", ""))


async def test_every_route_documents_what_it_answers(hub: Hub) -> None:
    paths = hub.app.openapi()["paths"]
    number = "/api/v1/asn/connections/{connection}/numbers/{number}"
    routes = [
        ("/api/v1/asn/numbers", "get"),
        ("/api/v1/asn/connections/{connection}/series/summary", "get"),
        (f"{number}/lost", "post"),
        (f"{number}/release", "post"),
        ("/api/v1/asn/preview", "post"),
        ("/api/v1/asn/jobs", "post"),
        ("/api/v1/asn/connections/{connection}/prefix-check", "get"),
        ("/api/v1/asn/connections/{connection}/prefix-confirmation", "post"),
    ]
    assert ERRORS[NOT_SET_UP][0] == 503
    for path, method in routes:
        responses = paths[path][method]["responses"]
        assert f"`{NOT_SET_UP}`" in _text(responses, 503), path
    for action in ("lost", "release"):
        responses = paths[f"{number}/{action}"]["post"]["responses"]
        assert "`asn_busy`" in _text(responses, 409), action
        assert "Retry-After" in responses["409"]["headers"], action


async def test_the_job_names_the_codes_it_really_sends(hub: Hub) -> None:
    job = hub.app.openapi()["paths"]["/api/v1/asn/jobs"]["post"]
    description = " ".join(job["description"].split())
    # A list longer than the cells is stale (spec 10.2), not invalid.
    invalid = description.index("`asn_previewed_invalid`")
    assert "cells to fill" not in description[:invalid]
    assert "more numbers than the cells to fill, is `asn_preview_stale`" in description
    for path in ("/api/v1/asn/preview", "/api/v1/asn/jobs"):
        responses = hub.app.openapi()["paths"][path]["post"]["responses"]
        every = " ".join(r.get("description", "") for r in responses.values())
        assert "insufficient_cells" not in every, path
        assert "sheet_not_found" not in every, path
