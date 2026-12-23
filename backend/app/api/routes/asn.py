# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN job's view of the sheet archive (1.9.0 P4, #151, spec 10.1, ADR 0084).

``GET /api/v1/asn/sheets?type=<key>`` lists the sheets of a type that the ASN job printed (tagged
``asn``) and that still have a free cell: what "use up a started sheet" offers. It needs the
``print`` scope. The sheet list shows every sheet, ASN sheets included, and carries the flag;
this route is the narrow one the job's picker reads.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.sheet_common import mapped
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_print
from app.db.session import get_session
from app.schemas.asn import AsnSheetRow
from app.sheets import sheet_service as ss

router = APIRouter(prefix="/api/v1/asn", tags=["asn"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
PrintDep = Annotated[AuthContext, Depends(require_print)]


@router.get(
    "/sheets",
    response_model=list[AsnSheetRow],
    summary="List the ASN sheets of a type that still have room",
    description=(
        "The active sheets of the sheet type that the ASN job printed and that have at least "
        "one free cell, the fullest first (the job uses a started sheet up). Each row names the "
        "free and the total cells and when a label of the sheet last printed. A sheet the job "
        "did not print is never listed: it is an ordinary sheet and takes the other labels."
    ),
    responses={404: {"description": "The sheet type does not exist (`sheet_type_not_found`)."}},
)
async def list_asn_sheets(
    session: SessionDep,
    _auth: PrintDep,
    type_key: Annotated[
        str, Query(alias="type", max_length=64, description="The sheet type's key.")
    ],
) -> list[AsnSheetRow]:
    with mapped():
        rows = await ss.list_asn_sheets(session, type_key)
    return [
        AsnSheetRow(
            code=r.code,
            free_cells=r.free_cells,
            total_cells=r.total_cells,
            last_printed_at=r.last_printed_at,
        )
        for r in rows
    ]
