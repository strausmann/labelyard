# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A print client cannot mint the cell source ``paperless-asn`` (1.9.0 P4, #151, Task 26 review B7).

The settlement of ASN reservations (``app/asn/settle.py``) and the retry of a failed ASN page
(Task 28) recognise an ASN page by the source of its cells. A source is written by the hub from
the request in two places only: ``SheetItem.source`` (the sheet print and preview routes) and the
``source_app`` of an inbox line (the inbox sheet routes, through ``inbox/sheet_plan.py``). Both
refuse ``paperless-asn`` the way they refuse ``hub``: the item schema with a fixed error, the inbox
by recording the line under the default source. The ASN job builds its items with the context of
``ASN_JOB_CONTEXT`` and is the one caller that may. Every key, name and address is invented.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.asn.settle import ASN_CELL_SOURCE
from app.schemas.sheet_print import ASN_JOB_CONTEXT, ASN_SOURCE, RESERVED_SOURCE, SheetItem
from pydantic import ValidationError

from tests.integration.api import test_inbox_print_sheet as inbox
from tests.integration.api.test_sheet_print_api import _body, _cells, _item, _sheet, running

ITEM: dict[str, Any] = _item(0)


def test_the_schema_names_the_source_the_settlement_reads() -> None:
    assert ASN_SOURCE == ASN_CELL_SOURCE


@pytest.mark.parametrize("source", [RESERVED_SOURCE, ASN_SOURCE])
def test_an_item_cannot_claim_a_reserved_source(source: str) -> None:
    with pytest.raises(ValueError, match="reserved"):
        SheetItem.model_validate({**ITEM, "source": source})


def test_the_reserved_text_is_fixed_and_names_no_input() -> None:
    with pytest.raises(ValidationError) as caught:
        SheetItem.model_validate({**ITEM, "source": ASN_SOURCE, "ref": "42"})
    (error,) = caught.value.errors()
    assert error["msg"] == "Value error, source is reserved for the ASN job"


def test_the_asn_job_may_build_an_item_with_its_own_source_and_hub_stays_refused() -> None:
    item = SheetItem.model_validate({**ITEM, "source": ASN_SOURCE}, context=ASN_JOB_CONTEXT)
    assert item.source == ASN_SOURCE
    with pytest.raises(ValueError, match="reserved"):
        SheetItem.model_validate({**ITEM, "source": RESERVED_SOURCE}, context=ASN_JOB_CONTEXT)


@pytest.mark.parametrize("path", ["print", "preview"])
async def test_the_sheet_routes_refuse_the_asn_source_and_reserve_nothing(path: str) -> None:
    async with running() as rig:
        code = await _sheet()
        body = _body(code, 1)
        body["items"][0]["source"] = ASN_SOURCE
        url = rig.url() if path == "print" else f"{rig.url()}/preview"

        resp = await rig.client.post(url, json=body, headers=rig.key)

        assert resp.status_code == 422, resp.text
        detail = resp.json()["detail"]  # the hub's one fixed answer for a request that is invalid
        assert (detail["error_code"], detail["error_detail"]) == (
            "invalid_request",
            {"errors": ["items.0"]},
        )
        assert ASN_SOURCE not in resp.text  # nothing the caller sent comes back
        assert await _cells() == []


async def test_an_inbox_line_that_names_the_asn_source_prints_under_the_default_source() -> None:
    async with inbox.running() as rig:
        code = await _sheet()
        line = await inbox._park("Milk", source_app=ASN_SOURCE)

        resp = await rig.print([line], code)

        assert resp.status_code == 202, resp.text
        (job,) = await rig.jobs()
        sources = [c["source"] for c in job.payload["detail"]["cells"]]
        assert sources == ["api"], sources
        assert {c.source for c in await _cells()} == {"api"}
