# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Public shell info and the admin system-log view.

``GET /api/v1/info`` is public by design: the web shell and the sign-in screen need
version, default language and auth hints before anyone is signed in. It returns
build info, booleans and display settings, never a secret.
"""

from __future__ import annotations

from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import sessions as ui_sessions
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_admin
from app.build_info import PROJECT_LICENSE, source_url
from app.config import get_settings
from app.db.session import get_session
from app.integrations.base import DetailsPlugin
from app.integrations.capabilities import capabilities_of
from app.integrations.registry import IntegrationRegistry
from app.models.printer import is_page_printer
from app.observability.log_buffer import LOG_BUFFER, LOG_BUFFER_CAPACITY
from app.repositories import printers as printers_repo
from app.schemas.info import Info, InfoAuth, InfoIntegration, LogEntry

router = APIRouter(tags=["info"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
AdminDep = Annotated[AuthContext, Depends(require_admin)]

# Modules that always ship. The rest is computed per request in ``compute_features``.
_STATIC_FEATURES: dict[str, bool] = {
    "jobs": True,
    "lookup": True,
    "scan": True,
    "parts": False,
    "sheets": True,
    "calibration": True,
}


async def _asn_available(request: Request, db: AsyncSession) -> bool:
    """Whether the ASN job can be offered: a Paperless connection is **configured** (an address
    and a token; the default connection counts) and an enabled page printer exists.

    **Reachability is not part of it** (review of Task 28a, G7): the approved "Paperless is not
    answering" view, with the last known numbers, must stay reachable while Paperless is down, and
    a probe that is still running at start (``/info`` never probes) would hide the page for the
    first seconds. So this reads what is saved and the printer list, never a probe or the cached
    status. The page printer is read like the job does: ``is_page_printer`` and ``enabled``.
    """
    holder = getattr(request.app.state, "paperless_connections", None)
    if holder is None or not holder.any_configured():
        return False  # a hub that has not built its connections (yet) offers no ASN job
    # The request's own session: ``get_info`` already holds a pooled connection on it, and a
    # second session here would make parallel requests wait for each other's second connection.
    printers = await printers_repo.list_all(db)  # the enabled ones
    return any(is_page_printer(printer) for printer in printers)


async def compute_features(request: Request, db: AsyncSession) -> dict[str, bool]:
    """The feature flags for this request; nothing is cached across requests. ``db`` is the
    request's own session (never open another one on this path)."""
    return {**_STATIC_FEATURES, "asn": await _asn_available(request, db)}


#: The integrations the web UI knows, in the order its navigation lists them. Kept in step
#: with ``CAPABILITIES`` by tests/unit/integrations/test_capabilities.py.
INTEGRATIONS: tuple[Literal["snipeit", "grocy", "spoolman", "kept", "paperless"], ...] = (
    "snipeit",
    "grocy",
    "spoolman",
    "kept",
    "paperless",
)


def _paperless_configured(request: Request) -> bool:
    """Paperless is not a plugin: it is set up when its address and token are in the store."""
    store = request.app.state.settings_store
    return bool(
        str(store.get("integrations.paperless.url")).strip()
        and str(store.get("integrations.paperless.token")).strip()
    )


def _integration_status(request: Request) -> list[InfoIntegration]:
    plugins = IntegrationRegistry.all()
    out: list[InfoIntegration] = []
    for name in INTEGRATIONS:
        caps = capabilities_of(name)
        plugin = plugins.get(name)
        configured = (
            _paperless_configured(request)
            if plugin is None and name == "paperless"
            else bool(plugin is not None and plugin.is_configured())
        )
        out.append(
            InfoIntegration(
                name=name,
                configured=configured,
                searchable=caps.search,  # kept for API compatibility; same fact as ``search``
                lookup=caps.lookup,
                search=caps.search,
                details=caps.details,
                asn=caps.asn,
                label_defaults=caps.label_defaults,
                person_facts=(
                    sorted(plugin.person_fact_keys) if isinstance(plugin, DetailsPlugin) else []
                ),
            )
        )
    return out


@router.get(
    "/api/v1/info",
    response_model=Info,
    summary="Version, language, sign-in hints, feature flags and integration status",
    description=(
        "Public: the web shell and the sign-in screen read it before anyone is signed in. It "
        "returns no secret, only booleans and build facts. `features.asn` is true when a "
        "Paperless connection has an address and a token (the default connection or one of the "
        "table) and an enabled page printer exists, so a stranger learns before the sign-in "
        "that a Paperless connection is set up at all, the same class of fact as `integrations`. "
        "Reachability is never part of it: nothing is probed and no Paperless is asked, so the "
        "page stays reachable while Paperless is down. A key with the `read` scope sees "
        "`asn: true` like everyone else; the web app decides by the key's scope whether to show "
        "the page."
    ),
)
async def get_info(request: Request, db: SessionDep) -> Info:
    # Imported lazily: app.main imports this module.
    from app.main import HUB_BUILD_DATE, HUB_REPO_URL, HUB_REVISION, HUB_VERSION

    settings = get_settings()
    store = request.app.state.settings_store
    language = str(store.get("general.language"))
    first_run = not await ui_sessions.admin_key_exists(db)
    bootstrap_open = bool(settings.bootstrap_admin_key.get_secret_value() and first_run)
    return Info(
        version=HUB_VERSION,
        revision=HUB_REVISION,
        build_date=HUB_BUILD_DATE,
        license=PROJECT_LICENSE,
        source_url=source_url(HUB_REPO_URL, HUB_VERSION, HUB_REVISION),
        default_language=cast(Literal["en", "de"], language if language in ("en", "de") else "en"),
        display_name=str(store.get("general.display_name")),
        time_zone=str(store.get("general.time_zone")),
        auth=InfoAuth(
            sso_configured=bool(settings.sso_trust_token),
            bootstrap_open=bootstrap_open,
            first_run=first_run,
        ),
        features=await compute_features(request, db),
        integrations=_integration_status(request),
    )


@router.get("/api/v1/system/logs", response_model=list[LogEntry])
async def get_system_logs(
    _auth: AdminDep,
    limit: Annotated[int, Query(ge=1)] = 200,
) -> list[LogEntry]:
    """Newest ``limit`` WARNING+ records (capped at the buffer size), oldest first."""
    entries = LOG_BUFFER.snapshot(min(limit, LOG_BUFFER_CAPACITY))
    return [LogEntry(**e) for e in entries]
