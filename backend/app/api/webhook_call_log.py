# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The webhook call log, recording side (P3 spec 9.3, M17, builder's call B39).

Every call to one of the hub's webhooks gets one row in ``webhook_calls``, rejected calls
included. The recorder is **one pure ASGI middleware**, placed *outside* the global body limit
(:mod:`app.api.body_limit`), so a call the limit refuses (413) and a call a route refuses before
any handler runs (401, 403, 415, 429) are recorded with their final status like any other.

What is recorded, exactly (no prefix wildcard, no other method):

=============================================  ==========================================
``POST /api/v1/webhook/grocy/label``           route ``grocy/label``
``POST /api/v1/webhook/grocy``                 route ``grocy``
``POST /api/v1/webhook/kept/label``            route ``kept/label`` (no query stored, no header)
``POST /api/v1/webhook/spoolman``              route ``spoolman``
``POST /api/v1/inbox/items``                   route ``inbox/items``, API-key adds only
=============================================  ==========================================

Any other path (a 404 under ``/api/v1/webhook/``, an attacker-chosen one) and ``PATCH``/``DELETE``
or ``GET`` on these paths are passed through untouched. A browser session, SSO or Basic bypass add
to the inbox is the user's own click and is not recorded (spec 9.3: "made with an API key", plan
review I8). That is decided from what authentication published (``request.state.auth_source``);
a call refused before authentication finished is recorded only when it carries
``X-Label-Hub-Key`` or no credential at all.

What is stored: the body is teed while the app reads it (at most :data:`TEE_CAP_BYTES`); a body
that is not JSON, one larger than the tee, and any body of a call refused before it was read are
not stored, only their size class. The JSON body is **projected onto the fields its route's
schema declares**
(:mod:`app.observability.payload_projection`, B50: any other key is dropped and only counted;
an invalid body stores nothing), then redacted (:mod:`app.observability.call_redaction`) and
only then cut (32 KiB, 2 KiB for an unauthenticated call). The query keeps only allow-listed
names. Of the headers only the content type and the user agent (200 characters) are kept;
never ``Authorization``,
``Cookie`` or ``X-Label-Hub-Key``. The key is named by id and name (looked up at write time),
never by its value. The row is written after the final response message; a failing write is
logged without any payload and swallowed, so recording never breaks a webhook.

Retention at write time (builder's call B23): rows older than 14 days go; the newest 2000 rows
that authenticated stay; unauthenticated rows have their own cap of 500, so an anonymous flood never
evicts the authenticated history.

A handler adds what only it knows with :func:`record`.
"""

from __future__ import annotations

import asyncio
import importlib
import ipaddress
import json
import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlmodel import col
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.auth import sessions as ui_sessions
from app.config import get_settings
from app.models.api_key import ApiKey
from app.models.webhook_call import WebhookCall
from app.observability.access_log import KEY_HEADER
from app.observability.call_redaction import redact_payload
from app.observability.payload_projection import project_payload, project_query
from app.observability.redact_query import hide_key_shapes

if TYPE_CHECKING:
    from fastapi import FastAPI

_log = logging.getLogger(__name__)

INBOX_ITEMS_PATH: Final = "/api/v1/inbox/items"


# The exact paths, POST only.
@dataclass(frozen=True)
class _Route:
    label: str
    integration: str | None
    schema: str  # ``module:Class`` of the request body schema; imported late (import cycle)
    query: frozenset[str] = frozenset()  # the only query parameters stored (B50)


RECORDED_PATHS: Final[dict[str, _Route]] = {
    "/api/v1/webhook/grocy/label": _Route(
        "grocy/label", "grocy", "app.schemas.grocy_label:GrocyLabelPayload", frozenset({"token"})
    ),
    "/api/v1/webhook/grocy": _Route("grocy", "grocy", "app.schemas.webhook:GrocyWebhookPayload"),
    "/api/v1/webhook/kept/label": _Route(
        "kept/label", "kept", "app.schemas.kept_label:KeptLabelPayload"
    ),
    "/api/v1/webhook/spoolman": _Route(
        "spoolman", "spoolman", "app.schemas.webhook:SpoolmanWebhookPayload"
    ),
    INBOX_ITEMS_PATH: _Route("inbox/items", None, "app.schemas.inbox:InboxAddRequest"),
}

TEE_CAP_BYTES: Final = 256 * 1024  # a larger body is not parsed, so not stored
PAYLOAD_CAP_BYTES: Final = 32 * 1024
UNKEYED_PAYLOAD_CAP_BYTES: Final = 2 * 1024
RESPONSE_CAP_BYTES: Final = 2 * 1024  # what is stored of the answer
RESPONSE_PARSE_CAP_BYTES: Final = 32 * 1024  # what is read of it to redact it before the cut
USER_AGENT_MAX: Final = 200
RETENTION_DAYS: Final = 14
MAX_KEYED_ROWS: Final = 2000
MAX_UNKEYED_ROWS: Final = 500
# Pre-authentication write budget (final review I1): an anonymous caller must not be able to take
# the hub's single write lock on every call. Per source address and window, the first
# UNAUTH_CALLS_PER_WINDOW calls are recorded; further ones are answered as always but only counted,
# and the count is written as one summary row when the window ends. The unauthenticated bucket is
# pruned at most once per window. The per-source budget is keyed by the IPv4 address or the IPv6 /64
# prefix (one subscriber can rotate through a whole /64), and a global cap bounds the recorded
# unauthenticated calls of one window across all sources (final re-review I-R1).
UNAUTH_CALLS_PER_WINDOW: Final = 30
UNAUTH_CALLS_PER_WINDOW_GLOBAL: Final = 300
UNAUTH_WINDOW_SECONDS: Final = 60.0
UNAUTH_TRACKED_ADDRESSES: Final = 4096
SUMMARY_OUTCOME: Final = "unrecorded"

_STATE_PENDING: Final = "webhook_call"
_LEGACY_USER_HEADER: Final = b"x-pangolin-user"


# --------------------------------------------------------------------------- the handler's side


@dataclass
class _Pending:
    """What a handler adds to the row of the call it is serving."""

    integration: str | None = None
    rule_id: UUID | None = None
    inbox_item_ids: list[str] = field(default_factory=list)
    job_ids: list[str] = field(default_factory=list)
    outcome: str | None = None
    reason: str | None = None


def record(
    request: Request,
    *,
    integration: str | None = None,
    rule_id: UUID | None = None,
    inbox_item_ids: Iterable[UUID | str] = (),
    job_ids: Iterable[UUID | str] = (),
    outcome: str | None = None,
    reason: str | None = None,
) -> None:
    """Add what only the handler knows to the call's row (no-op for an unrecorded request).

    Ids accumulate over several calls; a later ``integration``, ``rule_id``, ``outcome`` or
    ``reason`` replaces an earlier one. The middleware writes the row after the response.
    """
    state = request.scope.get("state")
    pending = state.get(_STATE_PENDING) if isinstance(state, dict) else None
    if not isinstance(pending, _Pending):
        return
    if integration is not None:
        pending.integration = integration
    if rule_id is not None:
        pending.rule_id = rule_id
    pending.inbox_item_ids.extend(str(i) for i in inbox_item_ids)
    pending.job_ids.extend(str(i) for i in job_ids)
    if outcome is not None:
        pending.outcome = outcome
    if reason is not None:
        pending.reason = reason


def publish_auth(request: Request, source: str, api_key_id: UUID | None) -> None:
    """Tell the recorder how the request authenticated (called by the auth dependencies)."""
    request.state.auth_source = source
    request.state.api_key_id = api_key_id


# ----------------------------------------------------------------------------- the middleware


def _size_class(size: int) -> str:
    if size <= 1024:
        return "≤ 1 KiB"
    if size <= 64 * 1024:
        return "≤ 64 KiB"
    if size <= 1024 * 1024:
        return "≤ 1 MiB"
    return "> 1 MiB"


def _declared_length(headers: dict[bytes, bytes]) -> int | None:
    text = headers.get(b"content-length", b"").decode("latin-1").strip()
    return int(text) if text.isascii() and text.isdigit() else None


def _media_type(content_type: str) -> str:
    """The media type alone: parameters (charset, boundary) are not stored."""
    return hide_key_shapes(content_type.split(";", 1)[0].strip().lower())[:128]


def _is_json_type(content_type: str) -> bool:
    media = _media_type(content_type)
    return media == "application/json" or media.endswith("+json")


def _carries_key_or_no_credential(headers: dict[bytes, bytes]) -> bool:
    """The I8 rule for a call refused before authentication finished.

    A call is recorded when it carries a hub key, or no credential at all. One carrying only a
    session cookie, an ``Authorization`` header, the SSO header or the legacy user header is taken
    for UI or proxy traffic and is not recorded.

    Known trade-off, accepted: this is decided from headers nobody has verified yet, so an
    anonymous caller can keep a refused call out of the log by adding such a header. The call is
    refused as always; it is not recorded, but it is counted in the unrecorded-calls summary row
    (``_UnauthBudget.hide``), so the volume stays visible.
    """
    if headers.get(KEY_HEADER):
        return True
    settings = get_settings()
    session_cookie, _csrf = ui_sessions.cookie_names(settings)
    cookies = headers.get(b"cookie", b"").decode("latin-1")
    if f"{session_cookie}=" in cookies:
        return False
    if headers.get(b"authorization"):
        return False
    if headers.get(settings.sso_trust_header.lower().encode("latin-1")):
        return False
    return not headers.get(_LEGACY_USER_HEADER)


def _reason_of(response: bytes) -> str | None:
    """The ``error_code`` of a JSON error answer, if it has one."""
    try:
        document = json.loads(response)
    except (ValueError, RecursionError):
        return None
    if not isinstance(document, dict):
        return None
    detail = document.get("detail", document)
    code = detail.get("error_code") if isinstance(detail, dict) else None
    return code[:200] if isinstance(code, str) else None


def _stored_response(raw: bytes, complete: bool) -> str | None:
    """The hub's answer, redacted, at most 2 KiB.

    ``complete`` means the whole answer was read (up to ``RESPONSE_PARSE_CAP_BYTES``): a JSON
    answer is then redacted as a document and only afterwards cut. An answer too large to read
    whole is not stored (a cut JSON text cannot be redacted by key).
    """
    if not raw or not complete:
        return None
    text = raw.decode("utf-8", errors="replace")
    try:
        redacted, _paths = redact_payload(json.loads(raw))
        text = json.dumps(redacted, separators=(",", ":"), ensure_ascii=False)
    except (ValueError, RecursionError):
        pass
    return hide_key_shapes(text)[:RESPONSE_CAP_BYTES]


def _load_schema(path: str) -> Any:
    module, _sep, name = path.partition(":")
    return getattr(importlib.import_module(module), name)


def _stored_payload(projected: object, *, keyed: bool) -> tuple[Any, bool, list[str]]:
    """``(payload, truncated, redacted_paths)`` of an already projected body."""
    redacted, paths = redact_payload(projected)
    cap = PAYLOAD_CAP_BYTES if keyed else UNKEYED_PAYLOAD_CAP_BYTES
    text = json.dumps(redacted, separators=(",", ":"), ensure_ascii=True)
    if len(text) <= cap:
        return redacted, False, paths
    return text[:cap], True, paths


def _projected_payload(
    raw: bytes, route: _Route, *, keyed: bool
) -> tuple[Any, bool, list[str], int]:
    """``(payload, truncated, redacted_paths, dropped)``; nothing for an invalid body (B50)."""
    try:
        document = json.loads(raw)
        projected = project_payload(_load_schema(route.schema), document)
    except (ValueError, RecursionError):
        return None, False, [], 0
    if projected is None:
        return None, False, [], 0
    payload, truncated, paths = _stored_payload(projected[0], keyed=keyed)
    return payload, truncated, paths, projected[1]


_UNKNOWN_SOURCE: Final = "unknown"


def _budget_key(address: str) -> str:
    """The budget bucket of a source: the IPv4 address, the IPv6 /64 prefix, else one shared one."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return _UNKNOWN_SOURCE
    if isinstance(parsed, ipaddress.IPv6Address):
        if parsed.ipv4_mapped is not None:  # a dual-stack socket reports IPv4 clients this way
            return str(parsed.ipv4_mapped)
        return str(ipaddress.ip_network((parsed, 64), strict=False))
    return str(parsed)


class _UnauthBudget:
    """In-memory write budget for unauthenticated calls (final review I1).

    Lives on the middleware instance (one per app). ``admit`` says whether a call is recorded;
    it also reports the count of calls left unrecorded in a window that just ended, so the caller
    writes one summary row for them, and whether the unauthenticated bucket may be pruned now.
    """

    def __init__(self) -> None:
        self._window: int | None = None
        self._seen: dict[str, int] = {}
        self._unrecorded = 0
        self._recorded = 0
        self._pruned_window: int | None = None

    def _roll(self, window: int) -> int:
        """Start a new window when ``window`` is one; return what the ended one left unrecorded."""
        if window == self._window:
            return 0
        summary = self._unrecorded
        self._window = window
        self._seen = {}
        self._unrecorded = 0
        self._recorded = 0
        return summary

    def hide(self) -> int:
        """Count a call the I8 rule kept out of the log, so the summary row shows its volume.

        Returns the unrecorded count of a window that just ended (to be written as a summary).
        """
        summary = self._roll(int(time.monotonic() // UNAUTH_WINDOW_SECONDS))
        self._unrecorded += 1
        return summary

    def admit(self, address: str) -> tuple[bool, int, bool]:
        """Return ``(record, summary_count, prune)`` for one unauthenticated call."""
        window = int(time.monotonic() // UNAUTH_WINDOW_SECONDS)
        summary = self._roll(window)
        address = _budget_key(address)
        if self._recorded >= UNAUTH_CALLS_PER_WINDOW_GLOBAL:
            self._unrecorded += 1
            return False, summary, False
        used = self._seen.get(address)
        if used is None and len(self._seen) >= UNAUTH_TRACKED_ADDRESSES:
            self._unrecorded += 1
            return False, summary, False
        used = (used or 0) + 1
        self._seen[address] = used
        if used > UNAUTH_CALLS_PER_WINDOW:
            self._unrecorded += 1
            return False, summary, False
        self._recorded += 1
        prune = self._pruned_window != window
        if prune:
            self._pruned_window = window
        return True, summary, prune


class WebhookCallLogMiddleware:
    """Pure ASGI recorder of the webhook calls named in :data:`RECORDED_PATHS`."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._budget = _UnauthBudget()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        route = RECORDED_PATHS.get(scope.get("path", ""))
        if scope["type"] != "http" or scope.get("method") != "POST" or route is None:
            await self.app(scope, receive, send)
            return

        started = time.monotonic()
        finished: float | None = None
        pending = _Pending()
        scope.setdefault("state", {})[_STATE_PENDING] = pending

        received = 0
        tee = bytearray()
        overflow = False
        complete = False
        status: int | None = None
        answer = bytearray()
        answer_complete = False

        async def tee_receive() -> Message:
            nonlocal received, overflow, complete
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                received += len(body)
                if not overflow:
                    if len(tee) + len(body) > TEE_CAP_BYTES:
                        overflow = True
                        tee.clear()
                    else:
                        tee.extend(body)
                if not message.get("more_body", False):
                    complete = True
            return message

        async def tee_send(message: Message) -> None:
            nonlocal status, finished, answer_complete
            if message["type"] == "http.response.start":
                status = int(message["status"])
            elif message["type"] == "http.response.body":
                body = message.get("body", b"")
                room = RESPONSE_PARSE_CAP_BYTES + 1 - len(answer)
                if room > 0:
                    answer.extend(body[:room])
                if not message.get("more_body", False):
                    finished = time.monotonic()
                    answer_complete = len(answer) <= RESPONSE_PARSE_CAP_BYTES
            await send(message)

        failed = False
        try:
            await self.app(scope, tee_receive, tee_send)
        except asyncio.CancelledError:
            raise
        except BaseException:
            failed = True
            raise
        finally:
            if status is not None or failed:
                await self._record(
                    scope,
                    route,
                    pending,
                    status=status if status is not None else 500,
                    duration_ms=int(((finished or time.monotonic()) - started) * 1000),
                    body=bytes(tee) if complete and not overflow else None,
                    body_complete=complete,
                    received=received,
                    overflow=overflow,
                    answer=bytes(answer[:RESPONSE_PARSE_CAP_BYTES]),
                    answer_complete=answer_complete,
                )

    async def _record(
        self,
        scope: Scope,
        route: _Route,
        pending: _Pending,
        *,
        status: int,
        duration_ms: int,
        body: bytes | None,
        body_complete: bool,
        received: int,
        overflow: bool,
        answer: bytes,
        answer_complete: bool,
    ) -> None:
        """Build and write the row; never raises (recording must not break the webhook)."""
        try:
            headers = {bytes(k).lower(): bytes(v) for k, v in scope.get("headers", [])}
            state = scope.get("state", {})
            if scope["path"] == INBOX_ITEMS_PATH:
                source = state.get("auth_source")
                wanted = (
                    source == "api-key"
                    if source is not None
                    else _carries_key_or_no_credential(headers)
                )
                if not wanted:
                    # Kept out of the log (I8). Only a REFUSED call hidden by an unverified
                    # header is counted for the summary row; a successful session/SSO/bypass
                    # add (auth_source set) is ordinary browser traffic and is not counted.
                    if source is None and status >= 400:
                        summarised = self._budget.hide()
                        if summarised:
                            await write_call_row(_summary_row(route, summarised), prune=False)
                    return
            row = self._build(
                scope,
                headers,
                route,
                pending,
                status=status,
                duration_ms=duration_ms,
                body=body,
                body_complete=body_complete,
                received=received,
                overflow=overflow,
                answer=answer,
                answer_complete=answer_complete,
            )
            prune = True
            if not row.authenticated:
                record_it, summarised, prune = self._budget.admit(row.source_ip or "")
                if summarised:
                    await write_call_row(_summary_row(route, summarised), prune=False)
                if not record_it:
                    return  # answered as always, only counted (summary row at the window's end)
            await write_call_row(row, prune=prune)
        except Exception as exc:  # recording must never break or reveal a call
            _log.warning("Could not record a webhook call (%s)", type(exc).__name__)

    @staticmethod
    def _build(
        scope: Scope,
        headers: dict[bytes, bytes],
        route: _Route,
        pending: _Pending,
        *,
        status: int,
        duration_ms: int,
        body: bytes | None,
        body_complete: bool,
        received: int,
        overflow: bool,
        answer: bytes,
        answer_complete: bool,
    ) -> WebhookCall:
        key_id = scope.get("state", {}).get("api_key_id")
        authenticated = scope.get("state", {}).get("auth_source") is not None
        content_type = headers.get(b"content-type", b"").decode("latin-1")
        agent = hide_key_shapes(headers.get(b"user-agent", b"").decode("latin-1"))
        declared = _declared_length(headers)
        # A body the app never finished reading is "refused before reading": only its size class.
        size = received if body_complete else declared
        payload: Any = None
        truncated = False
        paths: list[str] = []
        dropped = 0
        if body_complete and _is_json_type(content_type):
            if overflow:
                truncated = True
            elif body:
                payload, truncated, paths, dropped = _projected_payload(
                    body, route, keyed=authenticated
                )
        client = scope.get("client")
        query, dropped_params = project_query(scope.get("query_string", b""), route.query)
        reason = pending.reason or (
            _reason_of(answer) if status >= 400 and answer_complete else None
        )
        return WebhookCall(
            route=route.label,
            integration=pending.integration or route.integration,
            rule_id=pending.rule_id,
            source_ip=str(client[0])[:64] if client else None,
            user_agent=agent[:USER_AGENT_MAX] or None,
            authenticated=authenticated,
            key_id=key_id if isinstance(key_id, UUID) else None,
            content_type=_media_type(content_type) or None,
            body_bytes=size,
            body_size_class=_size_class(size) if size is not None else None,
            query=query[:512] or None,
            payload=payload,
            payload_truncated=truncated,
            dropped_fields=dropped + dropped_params,
            redacted_paths=paths,
            http_status=status,
            outcome=pending.outcome or ("accepted" if status < 400 else "rejected"),
            reason=reason[:200] if reason else None,
            duration_ms=duration_ms,
            inbox_item_ids=list(dict.fromkeys(pending.inbox_item_ids)),
            job_ids=list(dict.fromkeys(pending.job_ids)),
            response_body=_stored_response(answer, answer_complete),
        )


# ---------------------------------------------------------------------------------- the store


def _summary_row(route: _Route, count: int) -> WebhookCall:
    """One row standing for ``count`` unauthenticated calls that were answered but not recorded."""
    return WebhookCall(
        route=route.label,
        integration=route.integration,
        authenticated=False,
        http_status=0,
        outcome=SUMMARY_OUTCOME,
        reason=f"{count} unauthenticated calls not recorded"[:200],
    )


async def write_call_row(row: WebhookCall, *, prune: bool = True) -> None:
    """Insert ``row`` and enforce the retention in the same transaction (unless ``prune`` is off).

    Does **no** projection or redaction: the caller passes a row whose payload is already the
    projected, redacted one (the middleware does that in ``_build``; the replay copies the stored
    payload of a record that was redacted when it was written).
    """
    import app.db.engine as engine_module  # attribute lookup at call time (test engines)
    from app.repositories.write_lock import write_transaction

    async with engine_module.async_session() as session:
        async with write_transaction(session):
            if row.key_id is not None:
                name = (
                    await session.execute(
                        select(col(ApiKey.name)).where(col(ApiKey.id) == row.key_id)
                    )
                ).scalar_one_or_none()
                row.key_name = name[:200] if name else None
            session.add(row)
            await session.flush()
            if prune:
                await _prune(session, datetime.now(UTC))
            elif not row.authenticated:
                # The age-based delete is throttled, the row cap is not: many source addresses
                # can add budget x addresses rows within one window.
                await _enforce_unkeyed_cap(session)
        await session.commit()


async def _enforce_unkeyed_cap(session: Any) -> None:
    """Keep at most :data:`MAX_UNKEYED_ROWS` unauthenticated rows; a cheap count first."""
    authed, row_id, received = (
        col(WebhookCall.authenticated),
        col(WebhookCall.id),
        col(WebhookCall.received_at),
    )
    bucket = authed.is_(False)
    total = (
        await session.execute(select(func.count()).select_from(WebhookCall).where(bucket))
    ).scalar_one()
    if total <= MAX_UNKEYED_ROWS:
        return
    newest = (
        select(row_id)
        .where(bucket)
        .order_by(received.desc(), row_id.desc())
        .limit(MAX_UNKEYED_ROWS)
    )
    await session.execute(delete(WebhookCall).where(bucket, row_id.not_in(newest)))


async def _prune(session: Any, now: datetime) -> None:
    received, authed, row_id = (
        col(WebhookCall.received_at),
        col(WebhookCall.authenticated),
        col(WebhookCall.id),
    )
    await session.execute(
        delete(WebhookCall).where(received < now - timedelta(days=RETENTION_DAYS))
    )
    for keyed, cap in ((True, MAX_KEYED_ROWS), (False, MAX_UNKEYED_ROWS)):
        bucket = authed.is_(True) if keyed else authed.is_(False)
        newest = select(row_id).where(bucket).order_by(received.desc(), row_id.desc()).limit(cap)
        await session.execute(delete(WebhookCall).where(bucket, row_id.not_in(newest)))


async def prune_calls(session: Any, now: datetime) -> None:
    """Apply the retention (age and row caps) outside a write; the scheduled purge calls it."""
    await _prune(session, now)


def install_webhook_call_log(app: FastAPI) -> None:
    """Add the recorder; call it directly after ``install_body_limit`` so it is *outside* it."""
    app.add_middleware(WebhookCallLogMiddleware)
