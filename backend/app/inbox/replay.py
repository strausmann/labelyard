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

Everything here is self-contained; the only shared code it calls is :mod:`app.inbox.grocy_execute`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import weakref
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.api.webhook_call_log import write_call_row
from app.auth.dependencies import AuthContext, effective_scope, key_is_expired
from app.inbox import grocy_execute
from app.inbox.layouts import InboxApiError
from app.models.api_key import ApiKey
from app.models.webhook_call import WebhookCall
from app.schemas.grocy_label import GrocyLabelAccepted
from app.services.errors import HUB_STOPPING_CODE, HUB_STOPPING_MESSAGE, HubStoppingError

logger = logging.getLogger(__name__)

ROUTE = "grocy/label"
REPLAYABLE_REASONS = frozenset(
    {"grocy_label_printer_unavailable", "grocy_label_sheet_type_unavailable"}
)
"""The refusals a replay can cure: the configuration was wrong, the label was fine."""


class ReplayFailedError(RuntimeError):
    """An unexpected replay failure; carries the original error's type name only, no values."""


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
    """Refuse unless the original key could make this call **now**, with the same reach.

    The replay runs with the admin's credentials, so it must never do what the original caller
    could not do today (B36): a key that is gone, disabled, expired, no longer exactly a
    ``print`` key (Grocy's webhook refuses ``read`` and ``admin`` keys) or limited to some
    printers is refused. A key that cannot be looked up cannot be shown to be fine.
    """
    key = await session.get(ApiKey, call.key_id) if call.key_id is not None else None
    if key is None:
        raise ReplayNotAllowedError("The key of this call is not known any more.")
    if not key.enabled:
        raise ReplayNotAllowedError("The key of this call is disabled.")
    if key_is_expired(key.expires_at):
        raise ReplayNotAllowedError("The key of this call has expired.")
    if effective_scope(key.scopes) != "print":
        raise ReplayNotAllowedError("The key of this call no longer has the print scope.")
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


def _remember_rule(result: _Result) -> Callable[[UUID | None], None]:
    def remember(rule_id: UUID | None) -> None:
        result.rule_id = rule_id

    return remember


async def _run(
    request: Request,
    session: AsyncSession,
    auth: AuthContext,
    document: dict[str, Any],
    result: _Result,
    *,
    attempt_id: UUID,
) -> None:
    """The route's gates and flow for one stored payload: the very code the webhook runs."""
    grocy_execute.require_enabled(request)
    # The window key is this attempt's own id: a deliberate re-run is never a "duplicate".
    done = await grocy_execute.process_label(
        request,
        session,
        auth,
        document,
        body_hash=hashlib.sha256(f"replay:{attempt_id}".encode()).hexdigest(),
        on_rule=_remember_rule(result),
    )
    result.outcome, result.reason = done.outcome, done.reason
    result.item_ids = [str(i) for i in done.item_ids]
    result.job_ids = [str(j) for j in done.job_ids]
    result.response = GrocyLabelAccepted(
        job_id=done.job_id, outcome=done.outcome, item_ids=done.item_ids, job_ids=done.job_ids
    ).model_dump_json()


async def replay_call(
    request: Request, session: AsyncSession, auth: AuthContext, original: WebhookCall
) -> UUID:
    """Replay ``original`` and write the new record; returns the new record's id.

    From the stop signal on the replay is refused at the door (``HubStoppingError``, 503 with
    ``Retry-After``, no record): it would print after the restart for an admin who was told to try
    again. A stop that lands inside the run is recorded like any other refusal of a replay
    (503 ``hub_stopping``), so the call can be replayed again after the restart.
    """
    queue = getattr(request.app.state, "print_queue", None)
    if queue is not None:
        queue.require_accepting()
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
        unexpected: str | None = None
        try:
            await _run(request, session, auth, document, result, attempt_id=attempt_id)
        except (HTTPException, InboxApiError) as exc:
            result.http_status, result.reason, message = _error_answer(exc)
            result.outcome = "rejected"
            result.response = json.dumps(
                {"detail": {"error_code": result.reason, "error_message": message}}
            )
        except HubStoppingError:
            result.http_status, result.reason, result.outcome = 503, HUB_STOPPING_CODE, "rejected"
            result.response = json.dumps(
                {"detail": {"error_code": HUB_STOPPING_CODE, "error_message": HUB_STOPPING_MESSAGE}}
            )
        except Exception as exc:
            # Anything else: the attempt may already have printed, so it is recorded all the
            # same (never the error's message), and the error goes on to the route's 500.
            # The type name only: a validation error carries the replayed payload's values.
            logger.error("a replay failed unexpectedly (%s)", type(exc).__name__)
            unexpected = type(exc).__name__
            result.http_status, result.reason, result.outcome = 500, "internal_error", "rejected"
            result.response = json.dumps(
                {
                    "detail": {
                        "error_code": "internal_error",
                        "error_message": "The replay failed unexpectedly.",
                    }
                }
            )
        await write_call_row(
            WebhookCall(
                id=attempt_id,
                received_at=datetime.now(UTC),
                route=ROUTE,
                integration=grocy_execute.SOURCE_APP,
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
        if unexpected is not None:
            # A sanitised error: the original (a pydantic ValidationError, say) carries the
            # replayed payload's values and the framework would log its message.
            raise ReplayFailedError(unexpected) from None
    return attempt_id
