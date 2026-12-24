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

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.api.pagination import next_link
from app.api.print_errors import with_hub_stopping
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_admin
from app.db.session import get_session
from app.inbox.layouts import InboxApiError
from app.inbox.replay import replay_call
from app.models.inbox import InboxItem
from app.models.job import Job
from app.models.rules import PrintRule
from app.models.webhook_call import WebhookCall
from app.schemas.webhook_calls import (
    FinalStatus,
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


def _final_status(produced: Produced) -> FinalStatus:
    return FinalStatus(
        items=[i.state for i in produced.items], jobs=[j.state for j in produced.jobs]
    )


def _summary_fields(row: WebhookCall, produced: Produced) -> dict[str, Any]:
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
        "final_status": _final_status(produced),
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
    page = rows[:limit]
    produced = await _produced_many(session, page, with_sheet=False)
    return [WebhookCallSummary(**_summary_fields(row, produced[row.id])) for row in page]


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


def _sheet_of(payload: Any) -> tuple[str | None, list[int] | None]:
    """Sheet code and cells of a stored sheet-page payload; ``(None, None)`` for any other."""
    if not isinstance(payload, dict) or payload.get("kind") != "sheet_page":
        return None, None
    detail = payload.get("detail")
    if not isinstance(detail, dict):
        return None, None
    code = detail.get("sheet_code")
    cells = [
        c["cell"]
        for c in detail.get("cells") or []
        if isinstance(c, dict) and isinstance(c.get("cell"), int)
    ]
    return (code if isinstance(code, str) else None), sorted(cells)


async def _produced_many(
    session: AsyncSession, rows: Sequence[WebhookCall], *, with_sheet: bool
) -> dict[UUID, Produced]:
    """Lines and jobs of the calls, live first, then the noted final state.

    One select for every line and one for every job of all ``rows``, so a page of the list
    costs two queries however many calls it holds. ``with_sheet`` also reads the job payloads
    (the detail).
    """
    now = datetime.now(UTC)
    wanted_items = {i for row in rows for i in (row.inbox_item_ids or [])}
    parsed = {i: u for i in wanted_items if (u := _uuid(i)) is not None}
    live: dict[str, InboxItem] = {}
    if parsed:
        found = (
            (await session.execute(select(InboxItem).where(col(InboxItem.id).in_(parsed.values()))))
            .scalars()
            .all()
        )
        live = {str(r.id): r for r in found}
    per_row_jobs: dict[UUID, list[str]] = {}
    noted_by_row: dict[UUID, dict[str, str]] = {}
    for row in rows:
        noted: dict[str, str] = {}
        job_ids: list[str] = list(dict.fromkeys(row.job_ids or []))
        for note in _valid_notes(row.settlements):
            noted[str(note.get("item_id"))] = str(note.get("state"))
            job_ids.extend(j for j in note.get("job_ids", []) if j not in job_ids)
        per_row_jobs[row.id] = job_ids
        noted_by_row[row.id] = noted
    job_uuids = {j: u for ids in per_row_jobs.values() for j in ids if (u := _uuid(j)) is not None}
    states: dict[UUID, str] = {}
    sheets: dict[UUID, tuple[str | None, list[int] | None]] = {}
    if job_uuids:
        wanted = list(job_uuids.values())
        if with_sheet:
            for job_id, job_state, payload in (
                await session.execute(
                    select(col(Job.id), col(Job.state), col(Job.payload)).where(
                        col(Job.id).in_(wanted)
                    )
                )
            ).all():
                states[job_id] = job_state
                sheets[job_id] = _sheet_of(payload)
        else:
            for job_id, job_state in (
                await session.execute(
                    select(col(Job.id), col(Job.state)).where(col(Job.id).in_(wanted))
                )
            ).all():
                states[job_id] = job_state
    out: dict[UUID, Produced] = {}
    for row in rows:
        noted = noted_by_row[row.id]
        items: list[ProducedItem] = []
        for item_id in dict.fromkeys(row.inbox_item_ids or []):
            line = live.get(item_id)
            line_state: LineStatus
            if line is not None:
                claimed = (
                    line.claim_id is not None
                    and line.claimed_until is not None
                    and _aware(line.claimed_until) > now
                )
                line_state = "claimed" if claimed else "parked"
            elif item_id in noted:
                line_state = cast(LineStatus, noted[item_id])
            else:
                line_state = "gone"
            items.append(ProducedItem(id=item_id, state=line_state))
        jobs: list[ProducedJob] = []
        for j in per_row_jobs[row.id]:
            uid = job_uuids.get(j)
            code, cells = sheets.get(uid, (None, None)) if uid is not None else (None, None)
            jobs.append(
                ProducedJob(
                    id=j,
                    state=states.get(uid, "gone") if uid is not None else "gone",
                    sheet_code=code,
                    cells=cells,
                )
            )
        out[row.id] = Produced(items=items, jobs=jobs)
    return out


async def _detail_of(session: AsyncSession, row: WebhookCall) -> WebhookCallDetail:
    produced = (await _produced_many(session, [row], with_sheet=True))[row.id]
    rule = await session.get(PrintRule, row.rule_id) if row.rule_id is not None else None
    replayed_by = (
        await session.execute(
            select(col(WebhookCall.id))
            .where(col(WebhookCall.replay_of) == row.id, col(WebhookCall.http_status) < 400)
            .order_by(col(WebhookCall.received_at).desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return WebhookCallDetail(
        **_summary_fields(row, produced),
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
        rule_name=rule.name if rule is not None else None,
        settlements=[Settlement(**n) for n in _valid_notes(row.settlements)],
        produced=produced,
        replayed_by=replayed_by,
    )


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
    return await _detail_of(session, row)


@router.post(
    "/{call_id}/replay",
    response_model=WebhookCallDetail,
    status_code=201,
    summary="Replay a call that was refused for a configuration reason",
    description=(
        "Runs the stored payload of a Grocy label call through the **current** rules, as if "
        'Grocy had sent it again; a "print now" decision prints. The answer is the **new** '
        "record (`replay_of` names this one); its `http_status` says how the replay went, so "
        "a replay that was refused again is still `201`. Only a call refused with "
        "`grocy_label_printer_unavailable` or `grocy_label_sheet_type_unavailable` after its "
        "key was accepted. It runs with the admin's credentials: the original key and token "
        "are never re-sent. A double click runs once. Scope `admin`."
    ),
    responses=with_hub_stopping(
        {
            404: {"description": "`webhook_call_not_found`."},
            409: {
                "description": (
                    "`replay_not_allowed` (an authentication failure, a call that was not a "
                    "configuration rejection, or a key limited to some printers) or "
                    "`replay_already_done` (an earlier replay went through)."
                )
            },
            422: {
                "description": (
                    "`replay_not_possible`: no payload was stored, it was cut, or a field of it "
                    "was replaced by the redaction."
                )
            },
        }
    ),
)
async def replay_webhook_call(
    call_id: UUID, request: Request, session: SessionDep, auth: AdminAuth
) -> WebhookCallDetail:
    original = await session.get(WebhookCall, call_id)
    if original is None:
        raise WebhookCallNotFoundError
    new_id = await replay_call(request, session, auth, original)
    session.expire_all()
    created = await session.get(WebhookCall, new_id)
    if created is None:  # pruned at once by the retention caps
        raise WebhookCallNotFoundError
    return await _detail_of(session, created)
