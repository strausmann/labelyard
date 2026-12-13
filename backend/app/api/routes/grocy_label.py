# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Grocy's label printer webhook: ``POST /api/v1/webhook/grocy/label`` (#281, spec section 6).

Grocy calls one fixed URL from its ``config.php`` (``LABEL_PRINTER_WEBHOOK``) with a 2.0 s
timeout and sends no headers of its own, so the key travels as the URL ``token`` (D24, ADR
0027). On an error answer or a timeout Grocy shows that URL — token included — to its user.
The route therefore answers within ``GROCY_LABEL_BUDGET_S`` and turns everything that is the
label's fault into a ``failed`` job instead of an error status.

Order (R-281-8, P3 spec 9):

1. ``require_print_token``: the token (401 ``invalid_token``, 403 for a read, inbox or admin key)
   and the key's rate limit (429) -> ``integrations.grocy.label.enabled`` (503
   ``grocy_label_disabled``) -> the media type (415 ``json_required``) -> the bounded read
   (413 ``body_too_large``).
2. The rule set of Grocy (the default and the ordered rules, ``print_rules``) decides from the
   label's properties: "do not print", or one to four decisions, each "print now" or "park in
   the inbox". Every ``print_now`` decision is checked before anything is stored: an unknown
   printer slug answers 503 ``grocy_label_printer_unavailable`` before the access check, so the
   answer says nothing about printers the key may not use; then ``check_printer_access`` (403
   with the fixed message); then a disabled printer answers 503
   ``grocy_label_printer_unavailable``, and an enabled page printer whose decision names no
   sheet type, an unknown or an archived one 503 ``grocy_label_sheet_type_unavailable``
   (R-281-14). A failed check stores and prints nothing, parked decisions included.
3. A content error (unparseable JSON, a schema failure, a code outside ``GROCYCODE_PATTERN``,
   a text over 512 characters: ``grocy_label_invalid``; a name field that does not match the
   type: ``grocy_label_mismatch``) never parks. It answers 202 with a ``failed`` job on the first
   ``print_now`` target, or ``rejected`` without a job when no decision prints now.
4. Otherwise the ``inbox`` decisions park a line built from the payload alone (no plugin call,
   no call to Grocy), then each ``print_now`` decision is accepted as a deferred job and the
   route answers 202: on a tape printer ``PrintService.accept_deferred_job`` (preflight, render
   and the queue hand-off run after the answer, R-281-11), on a page printer
   ``GrocySheetLabels.accept`` (the sheet choice, the reservation and the hand-off run after the
   answer, R-281-16).

No answer names a printer, and none repeats the body or the token.
"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.bounded_body import read_bounded
from app.api.dependencies.token_auth import require_print_token
from app.api.webhook_call_log import record as record_call
from app.auth.dependencies import AuthContext
from app.db.session import get_session
from app.inbox import execute
from app.inbox.rules import load_rule_set
from app.inbox.sources import RULE_SOURCES
from app.schemas.grocy_label import (
    MAX_GROCY_LABEL_BODY,
    GrocyLabelAccepted,
    GrocyLabelMismatchError,
    GrocyLabelPayload,
)

router = APIRouter(prefix="/api/v1/webhook", tags=["webhooks"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
TokenAuth = Annotated[AuthContext, Depends(require_print_token)]

SOURCE_APP = execute.SOURCE_APP
ENABLED_KEY = "integrations.grocy.label.enabled"

_CONTENT_ERROR_MESSAGES = {
    "grocy_label_invalid": "Grocy sent a label request the hub cannot read.",
    "grocy_label_mismatch": "The name field does not match the label type of the Grocycode.",
}


def _error(http_status: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=http_status, detail={"error_code": code, "error_message": message}
    )


def _too_large() -> HTTPException:
    return _error(
        status.HTTP_413_CONTENT_TOO_LARGE,
        "body_too_large",
        "The request body is larger than 1 MiB.",
    )


def _is_json(content_type: str) -> bool:
    """``application/json``, with or without parameters; nothing that only looks like it."""
    return content_type.split(";", 1)[0].strip().lower() == "application/json"


def _decode(raw: bytes) -> object:
    """The JSON value of the body, or ``None`` when it is not JSON."""
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):  # JSONDecodeError and UnicodeDecodeError are ValueErrors
        return None


_OPENAPI_EXTRA: dict[str, Any] = {
    "parameters": [
        {
            "name": "token",
            "in": "query",
            "required": False,
            "description": (
                "A Labelyard API key with the print scope (D24, ADR 0059). Read from a literal "
                "'token=' parameter only; the X-Label-Hub-Key header wins when both are sent. "
                "The hub hides the value in its own logs"
            ),
            "schema": {"type": "string", "maxLength": 128},
        },
        {
            "name": "X-Label-Hub-Key",
            "in": "header",
            "required": False,
            "description": "The same key as a header, for callers that can send headers",
            "schema": {"type": "string", "maxLength": 128},
        },
    ],
    "requestBody": {
        "required": True,
        "description": (
            "The JSON object Grocy sends with LABEL_PRINTER_HOOK_JSON=true, at most 1 MiB. "
            "Fields not listed are ignored"
        ),
        "content": {"application/json": {"schema": GrocyLabelPayload.model_json_schema()}},
    },
}

_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"description": "``invalid_token``: the token is missing, unknown, disabled or expired."},
    403: {
        "description": (
            "``insufficient_scope`` (a read key), ``token_scope_too_wide`` (an admin key) or "
            "``printer_not_allowed`` (the key may not use the label's printer; the message "
            "does not name it)."
        )
    },
    413: {"description": "``body_too_large``: the body is larger than 1 MiB."},
    415: {"description": "``json_required``: set LABEL_PRINTER_HOOK_JSON=true in Grocy."},
    429: {"description": "``rate_limit_exceeded``: the key's per-minute limit, with Retry-After."},
    409: {
        "description": (
            "``inbox_full``: a decision parks in the print inbox and the inbox is at its limit. "
            "The whole call is refused: nothing is parked or printed, and the same call is "
            "processed normally once there is room."
        )
    },
    503: {
        "description": (
            "``grocy_label_disabled`` (the webhook is switched off), "
            "``grocy_label_printer_unavailable`` (the mapped printer is unknown or disabled), "
            "``grocy_label_sheet_type_unavailable`` (a page printer whose sheet type is not "
            "set, unknown or archived) or no enabled tape printer."
        )
    },
}


@router.post(
    "/grocy/label",
    response_model=GrocyLabelAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Accept a label request of Grocy's label printer webhook",
    description=(
        "Grocy's label printer webhook (``LABEL_PRINTER_WEBHOOK``) for products, stock "
        "entries, chores, batteries and recipes.  **Authentication:** an API key with the "
        "``print`` scope as the ``token`` query parameter (Grocy sends no headers) or the "
        "``X-Label-Hub-Key`` header; a read key answers 403 ``insufficient_scope``, an admin "
        "key 403 ``token_scope_too_wide``, every other failure of the token 401 "
        "``invalid_token``.  The key's printer restriction and rate limit apply.  "
        "The webhook is off until ``integrations.grocy.label.enabled`` is set.  The label "
        "type comes from the Grocycode; content type and printer come from the mapping of "
        "that type in Settings > Integrations > Grocy (a type without a printer uses the "
        "default target, and without one the first enabled tape printer).  A page printer "
        "prints the label onto one cell of its sheet type: the lowest free cell of the "
        "started sheet with the fewest free cells, else a new sheet with its ID in the "
        "margin.  The route "
        "answers 202 within 1.5 s with the job's UUID: printing runs afterwards, and a "
        "printer failure (offline, no tape) sets the job ``failed`` with the code "
        "``POST /api/v1/print`` would answer; on a page printer a sheet failure sets the code "
        "of the sheet print (for example ``content_type_data_mismatch``).  A "
        "label that cannot be built (unreadable body, invalid Grocycode, name field of "
        "another type) also answers 202, with a ``failed`` job (``grocy_label_invalid``, "
        "``grocy_label_mismatch``)."
    ),
    openapi_extra=_OPENAPI_EXTRA,
    responses=_RESPONSES,
)
async def grocy_label_webhook(
    request: Request, session: SessionDep, auth: TokenAuth
) -> GrocyLabelAccepted:
    """Route one Grocy label through the rule set (R-281-8, R-281-11, P3 spec 9)."""
    store = request.app.state.settings_store
    if not store.get(ENABLED_KEY):
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "grocy_label_disabled",
            "The Grocy label printer webhook is switched off in Labelyard.",
        )
    if not _is_json(request.headers.get("content-type", "")):
        raise _error(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "json_required",
            "Send the label as JSON: set LABEL_PRINTER_HOOK_JSON to true in Grocy's config.php.",
        )
    raw = await read_bounded(request, MAX_GROCY_LABEL_BODY, _too_large)
    document = _decode(raw)
    rule_set = await load_rule_set(session, SOURCE_APP, skip_corrupt=True)
    properties = RULE_SOURCES[SOURCE_APP].extract_properties(document)
    rule_id, decisions, skipped = execute.decide(rule_set, properties)
    record_call(request, integration=SOURCE_APP, rule_id=rule_id)
    if skipped:
        record_call(request, outcome="skipped")
        await session.commit()
        return GrocyLabelAccepted(job_id=None, outcome="skipped", item_ids=[], job_ids=[])
    prepared = await execute.prepare(request, session, auth, decisions, rule_id=rule_id)
    source_ip = request.client.host if request.client else None
    await session.commit()  # no read transaction stays open behind the job insert

    error_code: str | None = None
    try:
        payload = GrocyLabelPayload.model_validate(document)
        label = payload.to_raw_label()
    except GrocyLabelMismatchError:
        error_code = "grocy_label_mismatch"
    except ValidationError:
        error_code = "grocy_label_invalid"
    if error_code is not None:
        job_id = await execute.record_failed(
            prepared,
            error_code,
            message=_CONTENT_ERROR_MESSAGES[error_code],
            request=request,
            auth=auth,
            source_ip=source_ip,
        )
        record_call(
            request,
            outcome="rejected",
            reason=error_code,
            job_ids=[] if job_id is None else [job_id],
        )
        return GrocyLabelAccepted(
            job_id=job_id,
            outcome="rejected",
            item_ids=[],
            job_ids=[] if job_id is None else [job_id],
        )

    result = await execute.run(
        request,
        session,
        prepared,
        label=label,
        payload=payload,
        auth=auth,
        body_hash=hashlib.sha256(raw).hexdigest(),
        source_ip=source_ip,
    )
    record_call(
        request, outcome=result.outcome, inbox_item_ids=result.item_ids, job_ids=result.job_ids
    )
    return GrocyLabelAccepted(
        job_id=result.job_id,
        outcome=result.outcome,
        item_ids=result.item_ids,
        job_ids=result.job_ids,
    )
