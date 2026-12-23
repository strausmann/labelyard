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
