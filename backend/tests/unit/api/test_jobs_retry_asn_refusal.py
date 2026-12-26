# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The jobs retry route answers a label that does not fit with its own code (1.9.0 P4, #151,
review 28a, I2).

``retry_sheet_page`` checks every stored cell at the printer's current dpi before it reserves
anything. For an ASN cell that is the label design, and its refusal is
``AsnLabelDoesNotFitError``: it was a ``ValueError`` once, which the route turns into "the stored
page payload is not valid", a wrong text for a retry on a printer whose resolution changed. It is
now a content mismatch, and the route answers it with the registered 422 code of its reason.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Literal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app.api.routes import jobs
from app.asn import job as asn_job
from app.asn.errors import ERRORS
from app.asn.labels import AsnLabelDoesNotFitError
from app.sheets import print_service
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.parametrize(
    ("reason", "code"), [("qr", "asn_label_qr_too_small"), ("text", "asn_label_text_too_long")]
)
async def test_a_label_that_does_not_fit_at_the_new_dpi_is_its_own_422_not_a_bad_payload(
    monkeypatch: pytest.MonkeyPatch, reason: Literal["qr", "text"], code: str
) -> None:
    async def refuses(*_args: Any, **_kwargs: Any) -> Any:
        raise AsnLabelDoesNotFitError(reason, "ASN00107")

    monkeypatch.setattr(print_service, "retry_sheet_page", refuses)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings_store=None)))
    job = SimpleNamespace(printer_id=uuid4(), payload={})

    with pytest.raises(HTTPException) as refused:
        await jobs._retry_sheet_page(request, AsyncMock(spec=AsyncSession), object(), job, None)  # type: ignore[arg-type]

    assert refused.value.status_code == 422
    assert refused.value.detail["error_code"] == code  # type: ignore[index]
    assert refused.value.detail["error_message"] == ERRORS[code][1]  # type: ignore[index]


ASN_PAGE = {"detail": {"cells": [{"source": "paperless-asn", "ref": "20001"}]}}


def _request() -> Any:
    state = SimpleNamespace(settings_store=None, paperless_connections=object(), event_bus=None)
    return SimpleNamespace(app=SimpleNamespace(state=state))


@pytest.mark.parametrize(
    ("reason", "code"), [("qr", "asn_label_qr_too_small"), ("text", "asn_label_text_too_long")]
)
async def test_the_same_refusal_comes_out_of_the_retry_of_an_asn_page(
    monkeypatch: pytest.MonkeyPatch, reason: Literal["qr", "text"], code: str
) -> None:
    async def refuses(*_args: Any, **_kwargs: Any) -> Any:
        raise AsnLabelDoesNotFitError(reason, "ASN00107")

    monkeypatch.setattr(asn_job, "retry_asn_page", refuses)
    job = SimpleNamespace(printer_id=uuid4(), payload=ASN_PAGE)

    with pytest.raises(HTTPException) as refused:
        await jobs._retry_sheet_page(_request(), AsyncMock(spec=AsyncSession), object(), job, None)  # type: ignore[arg-type]

    assert refused.value.status_code == 422
    assert refused.value.detail["error_code"] == code  # type: ignore[index]


async def test_the_route_hands_an_asn_page_to_retry_asn_page_and_any_other_page_to_the_old_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recognised by the source of the cells. The route never writes ``allow_asn`` or
    ``on_reserved``: only ``retry_asn_page`` does (the callers guard pins it in the syntax tree)."""
    called: list[tuple[str, dict[str, Any]]] = []

    def recorder(name: str) -> Any:
        async def record(*_args: Any, **kwargs: Any) -> Any:
            called.append((name, kwargs))
            return uuid4()

        return record

    monkeypatch.setattr(asn_job, "retry_asn_page", recorder("asn"))
    monkeypatch.setattr(print_service, "retry_sheet_page", recorder("sheet"))
    monkeypatch.setattr(jobs, "_read_new_job", AsyncMock(return_value="read"))
    session = AsyncMock(spec=AsyncSession)

    other = SimpleNamespace(printer_id=uuid4(), payload={"detail": {"cells": [{"source": "api"}]}})
    await jobs._retry_sheet_page(_request(), session, object(), other, None)  # type: ignore[arg-type]
    asn = SimpleNamespace(printer_id=uuid4(), payload=ASN_PAGE)
    await jobs._retry_sheet_page(_request(), session, object(), asn, None)  # type: ignore[arg-type]

    assert [name for name, _kwargs in called] == ["sheet", "asn"]
    assert all({"allow_asn", "on_reserved", "asn_page"}.isdisjoint(k) for _n, k in called)
