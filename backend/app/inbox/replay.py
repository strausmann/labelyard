# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Replay of a recorded Grocy label call (P3 Task 28, builder's call B36; cuttable).

An admin re-runs the **stored** payload of a call that was refused for a configuration reason
(printer unavailable, sheet type unavailable) through the **current** rule set. The result is a
new record in the call log, linked to the old one by ``replay_of``.

What the replay is, and is not:

- It runs from the stored projection (B50), never from the raw body. A record that has no payload
  (the body was invalid), a cut one, or one in which the redaction replaced a field cannot be
  replayed faithfully: ``replay_not_possible``.
- It runs with the **admin's** credentials, so a record of a key restricted to some printers is
  refused (``replay_not_allowed``): the replay would widen what that key may print on. The
  original key and token are never re-sent; the new record carries the admin's key.
- Only a call refused for a configuration reason is replayed; an authentication failure never is.
- It is a deliberate re-run: the duplicate window of the original call does not apply (the
  window key is the new record's id). A double click does not run twice: one replay at a time per
  record, and a record that was replayed successfully is not replayed again
  (``replay_already_done``). A replay that was refused again leaves the record open for a retry.

Everything here is self-contained; the only shared code it calls is :mod:`app.inbox.execute`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import weakref
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.api.webhook_call_log import _write_row
from app.auth.dependencies import AuthContext
from app.inbox import execute
from app.inbox.layouts import InboxApiError
from app.inbox.rules import load_rule_set
from app.inbox.sources import RULE_SOURCES
from app.models.api_key import ApiKey
from app.models.webhook_call import WebhookCall
from app.schemas.grocy_label import GrocyLabelAccepted, GrocyLabelMismatchError, GrocyLabelPayload

ROUTE = "grocy/label"
REPLAYABLE_REASONS = frozenset(
    {"grocy_label_printer_unavailable", "grocy_label_sheet_type_unavailable"}
)
"""The refusals a replay can cure: the configuration was wrong, the label was fine."""

_CONTENT_ERROR_MESSAGES = {
    "grocy_label_invalid": "Grocy sent a label request the hub cannot read.",
    "grocy_label_mismatch": "The name field does not match the label type of the Grocycode.",
}


class ReplayNotAllowedError(InboxApiError):
    status = 409
    error_code = "replay_not_allowed"
    message = "This call cannot be replayed."


class ReplayNotPossibleError(InboxApiError):
    status = 422
    error_code = "replay_not_possible"
    message = "The stored payload is not complete enough to replay."


class ReplayAlreadyDoneError(InboxApiError):
    status = 409
    error_code = "replay_already_done"
    message = "This call was replayed already."


_locks: weakref.WeakValueDictionary[UUID, asyncio.Lock] = weakref.WeakValueDictionary()
"""One lock per replayed record; an entry lives only while a replay of it is running."""


def _lock_for(call_id: UUID) -> asyncio.Lock:
    lock = _locks.get(call_id)
    if lock is None:
        lock = _locks[call_id] = asyncio.Lock()
    return lock


def check_replayable(call: WebhookCall) -> None:
    """Refuse a record that is not a configuration rejection of a Grocy label call."""
    if call.route != ROUTE or not call.authenticated:
        raise ReplayNotAllowedError("Only a call that was refused after its key was accepted.")
    if call.http_status != 503 or call.reason not in REPLAYABLE_REASONS:
        raise ReplayNotAllowedError(
            "Only a call that was refused because a printer or sheet type was not available."
        )


async def check_key(session: AsyncSession, call: WebhookCall) -> None:
    """Refuse when the original key was restricted to printers, or cannot be looked up.

    The replay runs with the admin's credentials; for a restricted key it would print where that
    key may not. A key that is gone cannot be shown to be unrestricted, so that is refused too.
    """
    key = await session.get(ApiKey, call.key_id) if call.key_id is not None else None
    if key is None:
        raise ReplayNotAllowedError("The key of this call is not known any more.")
    if key.allowed_printer_ids:
        raise ReplayNotAllowedError(
            "The key of this call was limited to some printers; a replay would widen that."
        )


def check_payload(call: WebhookCall) -> dict[str, Any]:
    """The stored payload, when it is exactly what was sent; else ``replay_not_possible``."""
    payload = call.payload
    if not isinstance(payload, dict) or call.payload_truncated:
        raise ReplayNotPossibleError("No complete payload was stored for this call.")
    if call.redacted_paths:
        raise ReplayNotPossibleError("A field of the payload was replaced before it was stored.")
    return payload


def _error_answer(exc: HTTPException | InboxApiError) -> tuple[int, str, str]:
    if isinstance(exc, InboxApiError):
        return exc.status, exc.error_code, exc.message
    raw: Any = getattr(exc, "detail", None)
    detail: dict[str, Any] = raw if isinstance(raw, dict) else {}
    return exc.status_code, str(detail.get("error_code", "")), str(detail.get("error_message", ""))


class _Result:
    """What the run decided, ready to become the new record."""

    def __init__(self) -> None:
        self.http_status = 202
        self.outcome: str | None = None
        self.reason: str | None = None
        self.rule_id: UUID | None = None
        self.item_ids: list[str] = []
        self.job_ids: list[str] = []
        self.response: str | None = None


async def _run(
    request: Request,
    session: AsyncSession,
    auth: AuthContext,
    document: dict[str, Any],
    *,
    attempt_id: UUID,
) -> _Result:
    """The route's flow for one stored payload (the same order as ``grocy_label_webhook``)."""
    result = _Result()
    rule_set = await load_rule_set(session, execute.SOURCE_APP, skip_corrupt=True)
    properties = RULE_SOURCES[execute.SOURCE_APP].extract_properties(document)
    rule_id, decisions, skipped = execute.decide(rule_set, properties)
    result.rule_id = rule_id
    if skipped:
        await session.commit()
        accepted = GrocyLabelAccepted(job_id=None, outcome="skipped", item_ids=[], job_ids=[])
        result.outcome = "skipped"
        result.response = accepted.model_dump_json()
        return result
    prepared = await execute.prepare(request, session, auth, decisions, rule_id=rule_id)
    source_ip = request.client.host if request.client else None
    await session.commit()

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
        result.outcome, result.reason = "rejected", error_code
        result.job_ids = [] if job_id is None else [str(job_id)]
        result.response = GrocyLabelAccepted(
            job_id=job_id,
            outcome="rejected",
            item_ids=[],
            job_ids=[] if job_id is None else [job_id],
        ).model_dump_json()
        return result

    # The window key is this attempt's own id: a deliberate re-run is never a "duplicate".
    done = await execute.run(
        request,
        session,
        prepared,
        label=label,
        payload=payload,
        auth=auth,
        body_hash=hashlib.sha256(f"replay:{attempt_id}".encode()).hexdigest(),
        source_ip=source_ip,
    )
    result.outcome = done.outcome
    result.item_ids = [str(i) for i in done.item_ids]
    result.job_ids = [str(j) for j in done.job_ids]
    result.response = GrocyLabelAccepted(
        job_id=done.job_id, outcome=done.outcome, item_ids=done.item_ids, job_ids=done.job_ids
    ).model_dump_json()
    return result


async def replay_call(
    request: Request, session: AsyncSession, auth: AuthContext, original: WebhookCall
) -> UUID:
    """Replay ``original`` and write the new record; returns the new record's id."""
    check_replayable(original)
    await check_key(session, original)
    document = check_payload(original)

    async with _lock_for(original.id):
        done = (
            await session.execute(
                select(col(WebhookCall.id))
                .where(
                    col(WebhookCall.replay_of) == original.id, col(WebhookCall.http_status) < 400
                )
                .limit(1)
            )
        ).first()
        if done is not None:
            raise ReplayAlreadyDoneError
        attempt_id = uuid4()
        started = time.monotonic()
        result = _Result()
        try:
            result = await _run(request, session, auth, document, attempt_id=attempt_id)
        except (HTTPException, InboxApiError) as exc:
            result.http_status, result.reason, message = _error_answer(exc)
            result.outcome = "rejected"
            result.response = json.dumps(
                {"detail": {"error_code": result.reason, "error_message": message}}
            )
        await _write_row(
            WebhookCall(
                id=attempt_id,
                received_at=datetime.now(UTC),
                route=ROUTE,
                integration=execute.SOURCE_APP,
                rule_id=result.rule_id,
                source_ip=request.client.host[:64] if request.client else None,
                authenticated=True,
                key_id=auth.api_key_id,
                content_type=original.content_type,
                payload=original.payload,
                http_status=result.http_status,
                outcome=result.outcome,
                reason=result.reason,
                duration_ms=int((time.monotonic() - started) * 1000),
                inbox_item_ids=result.item_ids,
                job_ids=result.job_ids,
                response_body=result.response,
                replay_of=original.id,
            )
        )
    return attempt_id
