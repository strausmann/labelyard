# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The printer a webhook prints on when it names none (shared by the webhooks and the inbox)."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.printer import is_page_printer
from app.repositories import printers as printers_repo


async def resolve_default_printer_id(session: AsyncSession) -> str:
    """Return the first enabled *tape* printer's ID, or raise 503.

    Webhooks go to the first enabled tape printer: the payload names no printer and there is
    no per-webhook printer setting.  A webhook job is a tape label job, and
    tape jobs are never routed to an IPP page printer (spec 11.4).
    """
    printers = await printers_repo.list_all(session)
    enabled = [p for p in printers if p.enabled and not is_page_printer(p)]
    if not enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No enabled printers registered that print tape labels — cannot accept webhook",
        )
    return str(enabled[0].id)
