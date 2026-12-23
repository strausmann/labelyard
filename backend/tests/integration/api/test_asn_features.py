# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``features.asn`` of ``GET /api/v1/info`` (1.9.0 P4, #151, Task 28b2, review 28a G7, plan P7).

True when a Paperless connection is **configured** (an address and a token; the default connection
counts) and at least one enabled page printer exists. Not when Paperless answers: the approved
"Paperless is not answering" view must stay reachable while it is down, and ``/info`` never probes.
The real app, queue and fake IPP page printer of the job tests. Every host and token is invented.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import respx
from app.models.printer import Printer
from sqlalchemy import update

from tests.integration.api.asn_job_support import job_rig
from tests.integration.api.asn_support import CANARY, HOST_B, configure_default
from tests.integration.api.test_sheet_print_api import running
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = pytest.mark.asyncio

INFO = "/api/v1/info"


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


async def _asn(env: Any) -> bool:
    """``features.asn`` as the shell reads it; ``env`` is a ``JobRig`` or a plain ``Rig``."""
    response = await env.client.get(INFO)
    assert response.status_code == 200, response.text
    flag = response.json()["features"]["asn"]
    assert isinstance(flag, bool)
    return flag


async def _enable_printers(enabled: bool) -> None:
    async with _factory()() as session:
        await session.execute(update(Printer).values(enabled=enabled))
        await session.commit()


async def test_features_asn_true_when_paperless_connected_and_page_printer_exists(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        assert await _asn(env) is True


async def test_features_asn_follows_the_settings_between_two_requests() -> None:
    """A page printer exists, no connection does: false; the address and token are saved: true;
    the address is cleared again: false. Computed per request, nothing is cached."""
    async with running() as rig:
        admin = {"X-Label-Hub-Key": await _insert_key(["admin"])}
        assert await _asn(rig) is False

        await configure_default(rig, admin, HOST_B)  # type: ignore[arg-type]
        assert await _asn(rig) is True

        cleared = await rig.client.put(
            "/api/v1/settings", json={"values": {"integrations.paperless.url": ""}}, headers=admin
        )
        assert cleared.status_code == 200, cleared.text
        assert await _asn(rig) is False


async def test_features_asn_needs_an_address_and_a_token() -> None:
    async with running() as rig:
        admin = {"X-Label-Hub-Key": await _insert_key(["admin"])}

        only_url = await rig.client.put(
            "/api/v1/settings",
            json={"values": {"integrations.paperless.url": HOST_B}},
            headers=admin,
        )
        assert only_url.status_code == 200, only_url.text
        assert await _asn(rig) is False

        await configure_default(rig, admin, HOST_B, CANARY)  # type: ignore[arg-type]
        assert await _asn(rig) is True


async def test_features_asn_is_false_without_an_enabled_page_printer(router: Any) -> None:
    async with job_rig(router) as env:
        await _enable_printers(False)
        assert await _asn(env) is False

        await _enable_printers(True)
        assert await _asn(env) is True


async def test_features_asn_does_not_depend_on_whether_paperless_answers_and_never_asks_it(
    router: Any,
) -> None:
    """The flag is about configuration: a Paperless that is down keeps the page reachable, and
    ``/info`` makes no request to it (a probe still running at start would hide the page)."""
    async with job_rig(router) as env:
        env.archive.network_error = True
        env.archive.requests.clear()

        assert await _asn(env) is True

        assert env.archive.requests == []


async def test_features_asn_counts_a_table_connection_when_the_default_is_not_set(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        # ``job_rig`` configures a table connection only: the default connection has no address
        response = await env.client.get("/api/v1/info")
        integrations = {i["name"]: i for i in response.json()["integrations"]}
        assert integrations["paperless"]["configured"] is False  # the default connection
        assert response.json()["features"]["asn"] is True  # the table connection is enough
