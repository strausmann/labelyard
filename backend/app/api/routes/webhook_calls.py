# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The webhook call log, read side: ``/api/v1/admin/webhook-calls`` (P3 Task 16b, spec 9.3).

Scope ``admin``. The list is a bounded page (ADR 0051: a plain array, the next page in the
``Link`` header). The detail returns what the recorder stored (the projected, redacted payload),
never anything re-derived from raw data, and joins what the call produced live: a parked or
claimed line, a job's state. A line that has left the inbox is shown by the final status noted
when it was settled (B47).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.api.pagination import next_link
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_admin
from app.db.session import get_session
from app.inbox.layouts import InboxApiError
from app.models.inbox import InboxItem
from app.models.job import Job
from app.models.webhook_call import WebhookCall
from app.schemas.webhook_calls import (
    LineStatus,
    Produced,
    ProducedItem,
    ProducedJob,
    Settlement,
    WebhookCallDetail,
    WebhookCallSummary,
)

router = APIRouter(prefix="/api/v1/admin/webhook-calls", tags=["admin"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
AdminAuth = Annotated[AuthContext, Depends(require_admin)]

PAGE_MAX = 200
"""The most calls one page lists; the log itself holds at most 2500 rows (B23)."""


class WebhookCallNotFoundError(InboxApiError):
    status = 404
    error_code = "webhook_call_not_found"
    message = "The webhook call is not known."


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _summary_fields(row: WebhookCall) -> dict[str, Any]:
    return {
        "id": row.id,
        "received_at": _aware(row.received_at),
        "route": row.route,
        "integration": row.integration,
        "authenticated": row.authenticated,
        "key_id": row.key_id,
        "key_name": row.key_name,
        "http_status": row.http_status,
        "outcome": row.outcome,
        "reason": row.reason,
        "duration_ms": row.duration_ms,
        "inbox_item_count": len(row.inbox_item_ids or []),
        "job_count": len(row.job_ids or []),
        "replay_of": row.replay_of,
    }


@router.get(
    "",
    response_model=list[WebhookCallSummary],
    summary="List recorded webhook calls",
    description=(
        "Newest first, at most `limit` (default and largest 200). When more match, the `Link` "
        'header names the next page (`rel="next"`). Filters: `integration`, `outcome`, `since` '
        "(received at or after) and `until` (received before). The list carries no payload. "
        "Scope `admin`."
    ),
    responses={
        200: {
            "headers": {
                "Link": {
                    "description": 'The next page (`rel="next"`); absent on the last page.',
                    "schema": {"type": "string"},
                }
            }
        }
    },
)
async def list_webhook_calls(
    request: Request,
    response: Response,
    session: SessionDep,
    _auth: AdminAuth,
    integration: Annotated[str | None, Query(max_length=32)] = None,
    outcome: Annotated[str | None, Query(max_length=32)] = None,
    since: Annotated[datetime | None, Query()] = None,
    until: Annotated[datetime | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = PAGE_MAX,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[WebhookCallSummary]:
    query = select(WebhookCall)
    if integration is not None:
        query = query.where(col(WebhookCall.integration) == integration)
    if outcome is not None:
        query = query.where(col(WebhookCall.outcome) == outcome)
    if since is not None:
        query = query.where(col(WebhookCall.received_at) >= _aware(since))
    if until is not None:
        query = query.where(col(WebhookCall.received_at) < _aware(until))
    rows = (
        (
            await session.execute(
                query.order_by(col(WebhookCall.received_at).desc(), col(WebhookCall.id))
                .limit(limit + 1)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    response.headers.update(
        next_link(request, limit=limit, offset=offset, has_more=len(rows) > limit)
    )
    return [WebhookCallSummary(**_summary_fields(row)) for row in rows[:limit]]


def _valid_notes(notes: Any) -> list[dict[str, Any]]:
    """The stored settlement notes that have the expected shape (a bad one is skipped)."""
    out: list[dict[str, Any]] = []
    for note in notes if isinstance(notes, list) else []:
        try:
            Settlement(**note)
        except Exception:
            continue
        out.append(note)
    return out


def _uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


async def _produced(session: AsyncSession, row: WebhookCall) -> Produced:
    """Lines and jobs of the call, live first, then the noted final state."""
    now = datetime.now(UTC)
    item_ids = list(dict.fromkeys(row.inbox_item_ids or []))
    live: dict[str, InboxItem] = {}
    parsed = {i: u for i in item_ids if (u := _uuid(i)) is not None}
    if parsed:
        found = (
            (await session.execute(select(InboxItem).where(col(InboxItem.id).in_(parsed.values()))))
            .scalars()
            .all()
        )
        live = {str(r.id): r for r in found}
    noted: dict[str, str] = {}
    job_ids: list[str] = list(dict.fromkeys(row.job_ids or []))
    for note in _valid_notes(row.settlements):
        noted[str(note.get("item_id"))] = str(note.get("state"))
        job_ids.extend(j for j in note.get("job_ids", []) if j not in job_ids)
    items: list[ProducedItem] = []
    for item_id in item_ids:
        line = live.get(item_id)
        state: LineStatus
        if line is not None:
            claimed = (
                line.claim_id is not None
                and line.claimed_until is not None
                and _aware(line.claimed_until) > now
            )
            state = "claimed" if claimed else "parked"
        elif item_id in noted:
            state = noted[item_id]  # type: ignore[assignment]
        else:
            state = "gone"
        items.append(ProducedItem(id=item_id, state=state))
    job_uuids = {j: u for j in job_ids if (u := _uuid(j)) is not None}
    states: dict[UUID, str] = {}
    if job_uuids:
        found_jobs = await session.execute(
            select(col(Job.id), col(Job.state)).where(col(Job.id).in_(job_uuids.values()))
        )
        states = dict(found_jobs.all())
    jobs = [
        ProducedJob(id=j, state=states.get(job_uuids[j], "gone") if j in job_uuids else "gone")
        for j in job_ids
    ]
    return Produced(items=items, jobs=jobs)


@router.get(
    "/{call_id}",
    response_model=WebhookCallDetail,
    summary="Read one recorded webhook call",
    description=(
        "What the recorder stored (the payload is the projected, redacted one; no key value is "
        "ever stored) and `produced`: the lines and jobs the call made, joined live. A line "
        "that is gone shows the final status noted when it left the inbox (`printed`, "
        "`removed` or `expired`), else `gone`. Scope `admin`."
    ),
    responses={404: {"description": "`webhook_call_not_found`."}},
)
async def get_webhook_call(
    call_id: UUID, session: SessionDep, _auth: AdminAuth
) -> WebhookCallDetail:
    row = await session.get(WebhookCall, call_id)
    if row is None:
        raise WebhookCallNotFoundError
    return WebhookCallDetail(
        **_summary_fields(row),
        source_ip=row.source_ip,
        user_agent=row.user_agent,
        content_type=row.content_type,
        body_bytes=row.body_bytes,
        body_size_class=row.body_size_class,
        query=row.query,
        payload=row.payload,
        payload_truncated=row.payload_truncated,
        dropped_fields=row.dropped_fields,
        redacted_paths=list(row.redacted_paths or []),
        response_body=row.response_body,
        rule_id=row.rule_id,
        settlements=[Settlement(**n) for n in _valid_notes(row.settlements)],
        produced=await _produced(session, row),
    )
