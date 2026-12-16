# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Admin API of the Kept label webhook (scope ``admin``, P5a spec 9.2).

The shared secret is write-only: no response, log line or error carries it, only its
fingerprint. The request bodies are parsed by hand because FastAPI's default 422 echoes the
offending ``input``, which here is the secret.
"""

from __future__ import annotations

import json
from datetime import UTC
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.api.bounded_body import read_bounded
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_admin
from app.db.session import get_session
from app.integrations.kept.webhook_secret import (
    KeptSecretError,
    KeptWebhookSecrets,
)
from app.models.app_setting import AppSetting
from app.models.webhook_call import WebhookCall
from app.settings_store import SecretState
from app.settings_store.registry import KEPT_WEBHOOK_SECRET_KEY

router = APIRouter(prefix="/api/v1/integrations/kept/label-webhook", tags=["integrations"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
AdminDep = Annotated[AuthContext, Depends(require_admin)]

MAX_BODY_BYTES = 1024
WEBHOOK_ROUTE = "kept/label"
WEBHOOK_PATH = "/api/v1/webhook/kept/label"


class LastCall(BaseModel):
    """The newest call of the route: when, how it ended, why. No payload, no addresses."""

    received_at: str
    outcome: str | None
    reason: str | None


class WebhookStatus(BaseModel):
    enabled: bool
    url: str | None
    secret_set: bool
    secret_state: SecretState
    fingerprint: str | None
    secret_changed_at: int | None = None
    previous_valid_until: int | None
    last_call: LastCall | None


class RotationResult(BaseModel):
    fingerprint: str
    previous_valid_until: int | None


_BODY_ENABLED = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "properties": {"enabled": {"type": "boolean"}},
                    "required": ["enabled"],
                }
            }
        },
    }
}
_BODY_SECRET = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "properties": {"secret": {"type": "string", "writeOnly": True}},
                    "required": ["secret"],
                }
            }
        },
    }
}


class ErrorBody(BaseModel):
    error_code: str
    error_message: str


class ErrorEnvelope(BaseModel):
    detail: ErrorBody


_BODY_ERRORS: dict[int | str, dict[str, Any]] = {
    413: {"model": ErrorEnvelope, "description": "The request body is too large."},
    422: {
        "model": ErrorEnvelope,
        "description": "invalid_body, secret_invalid or secret_required.",
    },
}


def _secrets(request: Request) -> KeptWebhookSecrets:
    service: KeptWebhookSecrets = request.app.state.kept_webhook_secrets
    return service


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code, detail={"error_code": code, "error_message": message}
    )


def _too_large() -> HTTPException:
    return _error(413, "body_too_large", "The request body is too large.")


async def _body_field(request: Request, field: str) -> Any:
    raw = await read_bounded(request, MAX_BODY_BYTES, _too_large)
    try:
        data = json.loads(raw)
    except ValueError:
        raise _error(422, "invalid_body", "the body is not valid JSON") from None
    if not isinstance(data, dict) or field not in data:
        raise _error(422, "invalid_body", f"the body must be an object with '{field}'")
    return data[field]


async def _last_call(session: AsyncSession) -> LastCall | None:
    row = (
        (
            await session.execute(
                select(WebhookCall)
                .where(col(WebhookCall.route) == WEBHOOK_ROUTE)
                .order_by(col(WebhookCall.received_at).desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if row is None:
        return None
    received = row.received_at
    if received.tzinfo is None:
        received = received.replace(tzinfo=UTC)
    return LastCall(received_at=received.isoformat(), outcome=row.outcome, reason=row.reason)


async def _secret_changed_at(session: AsyncSession) -> int | None:
    """When the current secret was written (Unix seconds): its settings row's ``updated_at``."""
    row = await session.get(AppSetting, KEPT_WEBHOOK_SECRET_KEY)
    if row is None:
        return None
    changed = row.updated_at
    if changed.tzinfo is None:
        changed = changed.replace(tzinfo=UTC)
    return int(changed.timestamp())


async def _status(request: Request, session: AsyncSession) -> WebhookStatus:
    service = _secrets(request)
    store = request.app.state.settings_store
    public_url = str(store.get("general.public_url") or "").rstrip("/")
    state = service.secret_state()
    return WebhookStatus(
        enabled=service.enabled(),
        url=f"{public_url}{WEBHOOK_PATH}" if public_url else None,
        secret_set=state != "not_set",
        secret_state=state,
        fingerprint=service.fingerprint(),
        secret_changed_at=await _secret_changed_at(session) if state != "not_set" else None,
        previous_valid_until=service.previous_valid_until(),
        last_call=await _last_call(session),
    )


def _failed(exc: KeptSecretError) -> HTTPException:
    return _error(422, exc.code, str(exc))


@router.get("", response_model=WebhookStatus, summary="State of the Kept label webhook")
async def get_webhook(request: Request, session: SessionDep, _auth: AdminDep) -> WebhookStatus:
    return await _status(request, session)


@router.put(
    "",
    response_model=WebhookStatus,
    summary="Switch the Kept label webhook on or off",
    openapi_extra=_BODY_ENABLED,
    responses=_BODY_ERRORS,
)
async def put_enabled(request: Request, session: SessionDep, _auth: AdminDep) -> WebhookStatus:
    enabled = await _body_field(request, "enabled")
    if not isinstance(enabled, bool):
        raise _error(422, "invalid_body", "'enabled' must be a boolean")
    try:
        await _secrets(request).set_enabled(session, enabled)
    except KeptSecretError as exc:
        raise _failed(exc) from None
    return await _status(request, session)


@router.put(
    "/secret",
    response_model=RotationResult,
    summary="Set or rotate the shared secret (the previous one stays valid for an hour)",
    openapi_extra=_BODY_SECRET,
    responses=_BODY_ERRORS,
)
async def put_secret(request: Request, session: SessionDep, _auth: AdminDep) -> RotationResult:
    secret = await _body_field(request, "secret")
    if not isinstance(secret, str):
        raise _error(422, "secret_invalid", "the secret must be a string")
    try:
        rotation = await _secrets(request).rotate(session, secret)
    except KeptSecretError as exc:
        raise _failed(exc) from None
    return RotationResult(
        fingerprint=rotation.fingerprint, previous_valid_until=rotation.previous_valid_until
    )


@router.delete(
    "/secret",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove the shared secrets and switch the webhook off",
)
async def delete_secret(request: Request, session: SessionDep, _auth: AdminDep) -> Response:
    await _secrets(request).remove(session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/secret/previous",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="End the overlap: the previous secret stops working at once",
)
async def delete_previous(request: Request, session: SessionDep, _auth: AdminDep) -> Response:
    await _secrets(request).drop_previous(session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
