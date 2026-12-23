# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The sheet routes after the stop signal (1.9.0 P4, #151; review of the join, I-1 and I-2).

The sheet print and the routes that create a sheet with a label job refuse from the signal on in
the envelope of the sheet routes (``{"detail": {error_code: "hub_stopping", ...}}``) with
``Retry-After``, and they refuse **before** the sheet exists: a refused call leaves no sheet.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import respx

from tests.integration.api.asn_job_support import JobRig, job_rig
from tests.integration.api.test_asn_job_stopping import _code, _sheets, _signal

pytestmark = pytest.mark.asyncio


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


def _item(i: int) -> dict[str, Any]:
    return {
        "content_type": "qr_two_lines",
        "data": {
            "title": f"Item {i}",
            "primary_id": f"R-{i}",
            "qr_payload": f"https://r.example.invalid/{i}",
        },
    }


async def _post(env: JobRig, path: str, body: dict[str, Any]) -> Any:
    return await env.client.post(path, json=body, headers=env.rig.key)


async def test_a_sheet_print_onto_a_new_sheet_after_the_signal_is_503_and_makes_no_sheet(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        await _signal(env)

        response = await _post(
            env,
            f"/api/v1/print/{env.rig.printer_id}/sheet",
            {"items": [_item(0)], "placements": [{"new_sheet": {"type": "acme-t1"}}]},
        )

        assert response.status_code == 503, response.text
        assert response.headers["Retry-After"].isdigit()
        assert _code(response) == "hub_stopping"
        assert set(response.json()["detail"]) == {"error_code", "error_message", "error_detail"}
        assert await _sheets() == []


@pytest.mark.parametrize("placement", ["cell", "back_side"])
async def test_creating_a_sheet_with_its_label_job_after_the_signal_makes_no_sheet(
    router: Any, placement: str
) -> None:
    async with job_rig(router) as env:
        await _signal(env)

        response = await _post(
            env,
            "/api/v1/sheets",
            {"type": "acme-t1", "id_placement": placement, "printer": str(env.rig.printer_id)},
        )

        assert response.status_code == 503, response.text
        assert _code(response) == "hub_stopping"
        assert await _sheets() == [], "a refused call leaves no sheet without its label"
