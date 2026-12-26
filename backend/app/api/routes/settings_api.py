# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Runtime settings API (admin scope).

The request bodies are parsed by hand on purpose: FastAPI's default 422 body echoes the
offending ``input``, which for a settings update could be a secret (D5).
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.bounded_body import read_bounded
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_admin
from app.db.session import get_session
from app.integrations.spoolman.auth import spoolman_auth_headers
from app.schemas.settings_api import (
    IntegrationStatus,
    IntegrationTestRequest,
    IntegrationTestResult,
    SettingsExport,
    SettingsUpdate,
    SettingView,
)
from app.settings_store import (
    SETTINGS,
    SecretRequiredForNewUrlError,
    SettingsError,
    SettingsStore,
)
from app.settings_store.probes import ProbeOutcome, ProbeResult, probe_integration
from app.settings_store.registry import (
    INTEGRATIONS,
    MANAGED_KEYS,
    SPOOLMAN_HEADER_VALUE_KEY,
    SPOOLMAN_PASSWORD_KEY,
    integration_url_key,
)
from app.settings_store.status_cache import StatusCache

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
AdminDep = Annotated[AuthContext, Depends(require_admin)]

# The largest settings body is a handful of short values; 64 KiB matches the sheet type
# import limit and leaves ample room (R-281-3 Global Constraint: bounded reads only).
MAX_SETTINGS_BODY_BYTES = 65_536
_TOO_LARGE_RESPONSE: dict[int | str, dict[str, Any]] = {
    413: {"description": "Request body larger than 64 KiB."}
}

_BODY_EXTRA_UPDATE = {
    "requestBody": {
        "required": True,
        "content": {"application/json": {"schema": SettingsUpdate.model_json_schema()}},
    }
}
_BODY_EXTRA_TEST = {
    "requestBody": {
        "required": False,
        "content": {"application/json": {"schema": IntegrationTestRequest.model_json_schema()}},
    }
}


def _store(request: Request) -> SettingsStore:
    store: SettingsStore = request.app.state.settings_store
    return store


def _status_cache(request: Request) -> StatusCache:
    state = request.app.state
    cache: StatusCache | None = getattr(state, "integration_status_cache", None)
    if cache is None:
        cache = state.integration_status_cache = StatusCache()
    return cache


def _http(exc: SettingsError) -> HTTPException:
    code = status.HTTP_409_CONFLICT if exc.code == "setting_locked" else 422
    return HTTPException(
        status_code=code,
        detail={"error_code": exc.code, "error_message": str(exc), "keys": exc.keys},
    )


def _bad_body(message: str) -> HTTPException:
    return HTTPException(
        status_code=422, detail={"error_code": "invalid_body", "error_message": message}
    )


def _too_large() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
        detail={
            "error_code": "body_too_large",
            "error_message": "The request body is larger than 64 KiB.",
        },
    )


async def _values_from_body(request: Request, *, required: bool) -> dict[str, Any]:
    raw = await read_bounded(request, MAX_SETTINGS_BODY_BYTES, _too_large)
    if not raw.strip():
        if required:
            raise _bad_body("a JSON body with a 'values' object is required")
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise _bad_body("the body is not valid JSON") from None
    values = data.get("values") if isinstance(data, dict) else None
    if values is None and not required and isinstance(data, dict) and not data:
        return {}
    if not isinstance(values, dict):
        raise _bad_body("the body must be an object with a 'values' object")
    return values


@router.get("", response_model=list[SettingView], summary="List settings")
async def list_settings(request: Request, _auth: AdminDep) -> list[SettingView]:
    return _store(request).describe()


@router.put(
    "",
    response_model=list[SettingView],
    summary="Update settings",
    description=(
        "Writes the given settings. A secret of an integration is bound to its address: send "
        "`integrations.<name>.url` in the same request as the secret, or the answer is `422` "
        '`secret_address_required`. Not needed to clear a secret (`""`), or when the container '
        "sets the address."
    ),
    openapi_extra=_BODY_EXTRA_UPDATE,
    responses=_TOO_LARGE_RESPONSE,
)
async def update_settings(
    request: Request, session: SessionDep, _auth: AdminDep
) -> list[SettingView]:
    values = await _values_from_body(request, required=True)
    store = _store(request)
    # The mapping of Grocy labels to printers lives in the rule set now (P3, spec 14.2): the
    # old keys are no longer read, so a write would have no effect.
    moved = sorted(k for k in values if k in SETTINGS and SETTINGS[k].deprecated)
    if moved:
        raise HTTPException(
            status_code=422,
            detail={
                "error_code": "setting_moved_to_rules",
                "error_message": (
                    "These settings moved to the print rules and no longer have an effect: "
                    "use /api/v1/print-rules/grocy."
                ),
                "keys": moved,
            },
        )
    try:
        store.require_secret_addresses(values)
        await store.set_many(session, values)
    except SettingsError as exc:
        raise _http(exc) from None
    cache = _status_cache(request)
    for name in INTEGRATIONS:
        if any(key.startswith(f"integrations.{name}.") for key in values):
            cache.invalidate(name)
    return store.describe()


@router.get(
    "/export",
    summary="Export the non-secret, non-locked settings",
    responses={200: {"model": SettingsExport}},
)
async def export_settings(request: Request, _auth: AdminDep) -> Response:
    store = _store(request)
    data = {
        key: store.get(key)
        for key, d in SETTINGS.items()
        if d.kind != "secret" and key not in MANAGED_KEYS and not store.is_locked(key)
    }
    return Response(
        content=json.dumps(data, indent=2, sort_keys=True),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="labelyard-settings.json"'},
    )


@router.post(
    "/integrations/{name}/test",
    response_model=IntegrationTestResult,
    summary="Test an integration with unsaved form values",
    description=(
        "Probes the integration with the given values over the saved ones; nothing is stored. A "
        "typed secret needs `integrations.<name>.url` in the same request (`422` "
        "`secret_address_required`), unless the container sets the address."
    ),
    openapi_extra=_BODY_EXTRA_TEST,
    responses=_TOO_LARGE_RESPONSE,
)
async def test_integration(name: str, request: Request, _auth: AdminDep) -> IntegrationTestResult:
    if name not in INTEGRATIONS:
        raise HTTPException(
            status_code=404,
            detail={"error_code": "not_found", "error_message": "unknown integration"},
        )
    form = await _values_from_body(request, required=False)
    try:
        _store(request).require_secret_addresses(form)
        result = await _probe_with_form(_store(request), name, form)
    except SettingsError as exc:
        raise _http(exc) from None
    if result is None:
        return IntegrationTestResult(
            ok=False, status=None, detail="no URL configured", outcome="not_configured"
        )
    return IntegrationTestResult(
        ok=result.ok, status=result.status, detail=result.detail, outcome=result.outcome
    )


async def _probe_with_form(
    store: SettingsStore, name: str, form: dict[str, Any]
) -> ProbeResult | None:
    """Resolve ``form`` over the saved settings, build the credentials and probe.

    The one path the test route (typed values) and the status route (empty form) share.
    ``None`` means there is no URL, so nothing was requested. Raises :class:`SettingsError`.
    """
    url, secrets, timeout = store.resolve_probe(name, form)
    if not url:
        return None
    extra: dict[str, str] = {}
    if name == "spoolman":
        mode, username, header_name = store.resolve_spoolman_auth_fields(form)
        extra = spoolman_auth_headers(
            mode,
            username,
            secrets.get(SPOOLMAN_PASSWORD_KEY, ""),
            header_name,
            secrets.get(SPOOLMAN_HEADER_VALUE_KEY, ""),
        )
    # The other integrations have one secret; Spoolman sends its credentials as ``extra``.
    secret = next(iter(secrets.values())) if len(secrets) == 1 and name != "spoolman" else ""
    return await probe_integration(
        name, url=url, secret=secret, timeout=timeout, extra_headers=extra
    )


async def _integration_status(store: SettingsStore, name: str) -> IntegrationStatus:
    web_key = f"integrations.{name}.web_url"
    web_url_set = bool(store.get(web_key)) if web_key in SETTINGS else None
    configured = bool(store.get(integration_url_key(name)))

    def status(
        state: ProbeOutcome, result: ProbeResult | None = None, *, cfg: bool
    ) -> IntegrationStatus:
        return IntegrationStatus(
            name=name,
            configured=cfg,
            state=state,
            http_status=result.status if result else None,
            checked_at=datetime.now(UTC) if result else None,
            web_url_set=web_url_set,
        )

    if not configured:
        return status("not_configured", cfg=False)
    try:
        result = await _probe_with_form(store, name, {})
    except SecretRequiredForNewUrlError:
        return status("not_configured", cfg=False)
    except Exception:
        # One tile's failure never fails the others; no detail, it could echo a secret.
        return status("error", cfg=True)
    if result is None:
        return status("not_configured", cfg=False)
    return status(result.outcome, result, cfg=True)


@router.get(
    "/integrations/status",
    response_model=list[IntegrationStatus],
    summary="State of every integration (cached for 60 s)",
)
async def integrations_status(
    request: Request, _auth: AdminDep, refresh: bool = False
) -> list[IntegrationStatus]:
    store = _store(request)
    cache = _status_cache(request)

    async def one(name: str) -> IntegrationStatus:
        if not refresh and (hit := cache.get(name)) is not None:
            return hit  # type: ignore[no-any-return]
        generation = cache.generation(name)
        fresh = await _integration_status(store, name)
        cache.put(name, fresh, generation)
        return fresh

    return list(await asyncio.gather(*(one(name) for name in INTEGRATIONS)))
