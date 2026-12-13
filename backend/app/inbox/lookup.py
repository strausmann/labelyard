# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Look an item up for the print inbox (P3 spec 8.2, 10.1).

The same path a print takes: the lookup gate bounds the integration calls of fan-out requests,
the request's ``BatchDeadline`` bounds the wait, and ``printed_label`` puts the payload a print
would carry (ADR 0033). A snapshot stored from this therefore prints what a fresh print would.
"""

from __future__ import annotations

from app.integrations.links import bound_settings, printed_label
from app.schemas.label_data import LabelData
from app.services.lookup_gate import BatchDeadline, lookup_gate
from app.services.lookup_service import AppLookupService


async def lookup_snapshot(
    lookup: AppLookupService, app: str, identifier: str, deadline: BatchDeadline
) -> LabelData:
    """The label ``app`` knows for ``identifier``, as a print would resolve it.

    Raises:
        UnknownAppError, AppLookupNotFoundError, IntegrationNotConfiguredError,
        LookupFailedError, LookupDeadlineError: as the lookup service and the deadline raise them.
    """

    async def gated() -> LabelData:
        async with lookup_gate():
            found = await lookup.lookup(app, identifier)
        return printed_label(app, identifier, found, bound_settings())

    return await deadline.run(gated())
