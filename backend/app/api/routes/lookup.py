# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""REST endpoint for the Lookup aggregate (Phase 6a Task 4).

Routes
------
GET /api/v1/lookup/search — search across all integrations (AggregateSearch)
GET /api/v1/lookup/{app} — list or search the integration's items, newest first (LookupPage)
GET /api/v1/lookup/{app}/{id} — resolve an integration entity and return LookupResult
GET /api/v1/lookup/{app}/{id}/details — the item's facts, person names hidden (ItemDetails)
GET /api/v1/lookup/snipeit/loc/{id}/assets — the assets at a Snipe-IT location (LocationAssetsPage)
GET /api/v1/lookup/grocy/batteries/{id} — a few facts about one Grocy battery
GET /api/v1/lookup/grocy/chores/{id} — a few facts about one Grocy chore

Design notes
------------
This is a thin REST wrapper around ``AppLookupService.lookup()``.  The service
already exists (used by the print pipeline and the web app's item view) and does
all the heavy lifting.  The route's job is:

1. Validate ``app`` against the known-apps enum so FastAPI returns 422 for
   unsupported apps before even calling the service.
2. Delegate to the service.
3. Project the returned ``LabelData`` into a ``LookupResult``.

Auth
----
Read scope (a key or a signed-in browser session). The endpoint answers with data from the
connected apps, so it is not public; the QR landing paths only serve the app shell.

Error mapping
-------------
``AppLookupNotFoundError`` propagates to the global exception handler
registered in ``app.api.error_handlers`` which returns 404 ProblemDetail;
``IntegrationNotConfiguredError`` is 503 there too.  ``UnknownAppError`` is 422
``integration_unknown_app`` and ``LookupFailedError`` 502 ``integration_lookup_failed``
(as in the batch print), both with a fixed message.

``UnknownAppError`` cannot be raised here because the ``app`` path parameter is
validated as a ``Literal`` — FastAPI returns 422 before the handler runs.

References:
    docs/superpowers/specs/2026-05-16-phase6a-rest-api-design.md — Lookup section
    docs/superpowers/plans/2026-05-16-phase6a-rest-api.md — Task 4
"""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_read
from app.integrations.links import WEB_ADDRESS_ONLY_APPS, web_link_for
from app.schemas.grocy_object import GrocyBatteryResult, GrocyChoreResult
from app.schemas.label_data import LabelData
from app.schemas.lookup import (
    LOOKUP_PAGE_SIZE_MAX,
    LOOKUP_QUERY_MAX,
    AggregateSearch,
    ItemDetails,
    LocationAssetsPage,
    LookupHit,
    LookupPage,
    LookupResult,
)
from app.schemas.print_request import LOOKUP_IDENTIFIER_MAX
from app.services.errors import AppLookupNotFoundError, LookupRefusedError
from app.services.lookup_service import (
    AppLookupService,
    DetailsUnsupportedError,
    LookupFailedError,
    SearchUnsupportedError,
    UnknownAppError,
    typed_id,
)
from app.services.search_service import search_all

router = APIRouter(prefix="/api/v1/lookup", tags=["lookup"])

ReadAuthDep = Annotated[AuthContext, Depends(require_read)]

# Dependency instance — shared across requests within a single process.
# AppLookupService is stateless (reads settings once at construction);
# constructing it at module level avoids per-request overhead.
_lookup_service = AppLookupService()

# A Grocy object id goes into an upstream URL path: digits only, so nothing else can reach it.
GrocyIdPath = Annotated[str, Path(pattern=r"^[0-9]{1,18}$", description="The numeric Grocy id")]

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    422: {"description": "The request names an integration this hub does not have."},
    502: {"description": "The integration failed or its upstream could not be reached."},
}


async def answered[T](call: Awaitable[T]) -> T:
    """Awaits a lookup; an unknown app is 422 and a failed lookup 502, like the batch print.

    The messages are fixed: the exception text can carry the integration's address or its
    upstream's answer (CWE-209). Not found (404) and not configured (503) have their own handlers.
    """
    try:
        return await call
    except UnknownAppError as exc:
        raise HTTPException(
            422,
            detail={
                "error_code": "integration_unknown_app",
                "error_message": "The requested integration is not available.",
            },
        ) from exc
    except LookupRefusedError as exc:  # before LookupFailedError: it is the subclass
        detail: dict[str, Any] = {"error_code": exc.code, "error_message": exc.message}
        if fields := exc.detail():
            detail["error_detail"] = fields
        raise HTTPException(exc.status, detail=detail) from exc
    except LookupFailedError as exc:
        raise HTTPException(
            502,
            detail={
                "error_code": "integration_lookup_failed",
                "error_message": "The integration failed or could not be reached.",
            },
        ) from exc


def _public_link(app: str, internal_url: str | None, request: Request) -> str | None:
    """The link a lookup answers: under the web address, ``None`` without one (ADR 0033).

    Every ``url`` a lookup route answers goes through here; the plugins build it from the
    internal base address (guard: ``tests/integration/api/test_lookup_links_guard.py``).
    """
    return web_link_for(app, internal_url, getattr(request.app.state, "settings_store", None))


# Shared type alias for the app path parameter; kept in step with LOOKUP_APPS by
# tests/unit/integrations/test_capabilities.py (a Literal cannot be built from a tuple).
AppLiteral = Literal["snipeit", "grocy", "spoolman", "kept"]


def _label_data_to_result(app: AppLiteral, entity_id: str, data: LabelData) -> LookupResult:
    """Project ``LabelData`` (internal) into ``LookupResult`` (API).

    ``url`` is the item's page under the integration's web address, ``None`` without one: the
    payload the plugin built carries the internal base address (#247, ADR 0033).
    """
    extra: dict[str, object] = {}
    if data.secondary:
        extra["secondary"] = list(data.secondary)
    if data.swatch is not None:
        # #346: the swatch label's data; the client sends it back as ``data.swatch``.
        extra["swatch"] = data.swatch.model_dump(mode="json")
    # ``kept`` is deliberately NOT answered: Kept prints through the server-side lookup (the print
    # request names ``item``/``lookup``, the server builds the facts), so a client never sends
    # facts back and a client-chosen value never reaches the label. Pinned by a test.
    if data.label_defaults is not None:
        # The print format the integration wants for this item (Kept): one rule on the server.
        extra["label_defaults"] = data.label_defaults.model_dump(mode="json")
    return LookupResult(
        app=app,
        id=entity_id,
        name=data.item_name or data.title,
        url=None,  # set by the route from the web address (``_public_link``)
        extra=extra,
    )


#: Deepest page the listing serves; with the largest page size that is a million items.
LOOKUP_PAGE_MAX = 10_000

#: Shortest text the search across integrations takes (the per-integration listing takes none).
AGGREGATE_QUERY_MIN = 2
#: Most hits per integration in the search across integrations.
AGGREGATE_LIMIT_MAX = 20


def _query_refused(code: str, message: str) -> HTTPException:
    """A 422 with a fixed text: the framework's own 422 would repeat the query."""
    return HTTPException(422, detail={"error_code": code, "error_message": message})


# Declared before ``/{app}``: the path ``/search`` must not be read as an app.
@router.get(
    "/search",
    response_model=AggregateSearch,
    responses={
        422: {
            "description": "The query is too short or too long, or ``apps`` names an unknown app."
        }
    },
    summary="Search across all integrations",
    description=(
        "Asks every configured integration with a search at once and answers one group each: "
        "its first ``limit`` hits, its ``total`` and a ``status`` (``ok``, ``unreachable``, "
        "``timeout`` or ``error``). A slow or failing integration is a group with a status, "
        "never an error of the request; the answer is 200 even when every group failed. "
        "``more`` marks a ``total`` that is a lower bound (Kept). "
        "When the text is an id of an integration (a tag, ``#12``, a label link) its item "
        "comes first in ``exact`` and is left out of its group; ``query_is_exact_id`` is true "
        "when the text is recognised as an id, whether or not the item exists. "
        "``apps`` is a comma list that limits the search to those integrations. "
        "``q`` takes 2 to 200 characters; it is never echoed or logged. Counts as one request."
    ),
)
async def search_all_integrations(
    request: Request,
    _auth: ReadAuthDep,
    q: Annotated[str | None, Query(description="Words or an id; 2 to 200 characters")] = None,
    limit: Annotated[int, Query(ge=1, le=AGGREGATE_LIMIT_MAX)] = 5,
    apps: Annotated[str | None, Query(description="Comma list of integrations")] = None,
) -> AggregateSearch:
    text = (q or "").strip()
    if len(text) < AGGREGATE_QUERY_MIN:
        raise _query_refused("query_too_short", "The search text needs at least 2 characters.")
    if len(text) > LOOKUP_QUERY_MAX:
        raise _query_refused("query_too_long", "The search text is too long.")
    wanted = frozenset(a.strip() for a in apps.split(",") if a.strip()) if apps else None
    found = await answered(search_all(text, limit, wanted))

    def moved[H: LookupHit](hit: H, app: str) -> H:
        return hit.model_copy(update={"url": _public_link(app, hit.url, request)})

    return found.model_copy(
        update={
            "exact": [moved(h, h.app) for h in found.exact],
            "groups": [
                g.model_copy(update={"hits": [moved(h, g.app) for h in g.hits]})
                for g in found.groups
            ],
        }
    )


@router.get(
    "/{app}",
    response_model=LookupPage,
    responses={
        **_ERROR_RESPONSES,
        404: {"description": "The integration cannot list or search its items."},
    },
    summary="List or search an integration's items",
    description=(
        "One page of the integration's items, newest first, for picking several to print "
        "(#242, #383).  A blank ``q`` lists them all.  Spoolman matches every word of ``q`` "
        "against the spool id (a number, ``#12`` for the id only, ``41-50`` for a range) and "
        "against vendor, filament name, material, location and lot number.  "
        "An integration that cannot list its items answers 404 "
        "``integration_search_unsupported``; errors otherwise map like the item lookup.  "
        "Each hit's ``url`` is the item's page under the integration's web address, ``null`` "
        "without one."
    ),
)
async def search(
    app: AppLiteral,
    request: Request,
    _auth: ReadAuthDep,
    q: Annotated[str, Query(max_length=LOOKUP_QUERY_MAX, description="Words to match")] = "",
    page: Annotated[int, Query(ge=1, le=LOOKUP_PAGE_MAX)] = 1,
    page_size: Annotated[int, Query(ge=1, le=LOOKUP_PAGE_SIZE_MAX)] = 50,
) -> LookupPage:
    try:
        found = await answered(
            _lookup_service.search(app, q, offset=(page - 1) * page_size, limit=page_size)
        )
    except SearchUnsupportedError as exc:
        raise HTTPException(
            404,
            detail={
                "error_code": "integration_search_unsupported",
                "error_message": "This integration cannot list or search its items.",
            },
        ) from exc
    return LookupPage(
        app=app,
        items=[h.model_copy(update={"url": _public_link(app, h.url, request)}) for h in found.hits],
        page=page,
        page_size=page_size,
        total=found.total,
        truncated=found.truncated,
    )


@router.get(
    "/{app}/{entity_id}",
    response_model=LookupResult,
    responses=_ERROR_RESPONSES,
    summary="Resolve an integration entity",
    description=(
        "Looks up an entity from the given integration app by its identifier.  "
        "``app`` must be one of ``snipeit``, ``grocy``, ``spoolman`` or ``kept`` — an "
        "unsupported value returns 422.  "
        "Returns 404 ProblemDetail when the entity does not exist in the "
        "integration's backend.  "
        "The ``url`` field is the deep-link to the entity under the integration's "
        "public web address (``integrations.<app>.web_url``); it is ``null`` while no web "
        "address is set."
    ),
)
async def lookup(
    app: AppLiteral,
    entity_id: Annotated[str, Path(max_length=LOOKUP_IDENTIFIER_MAX)],
    request: Request,
    _auth: ReadAuthDep,
) -> LookupResult:
    """Resolve ``entity_id`` via the integration named ``app``."""
    # AppLookupNotFoundError propagates to the global handler → 404 ProblemDetail.
    # ``#12`` is item 12 (``typed_id``): the answer carries the id the item really has.
    entity_id = typed_id(entity_id)
    data = await answered(_lookup_service.lookup(app, entity_id))
    result = _label_data_to_result(app, entity_id, data)
    url = _public_link(app, data.qr_payload, request)
    if url is None and app in WEB_ADDRESS_ONLY_APPS:
        # Task 20 explains it before the operator presses Print; the print itself answers 422.
        result.extra["label_blocked"] = "web_address_required"
        # Only the variants that draw the address are blocked: the bare code on 9 and 6 mm tape
        # and the text-only 3.5 mm print without one (ADR 0090). The dialog asks the variant of
        # the chosen printer's tape.
        result.extra["label_blocked_for"] = "address"
    defaults = result.extra.get("label_defaults")
    if isinstance(defaults, dict):
        # The QR row of the sources shows the address a print carries: the public one.
        for source in defaults.get("sources", ()):
            if source.get("line") == "qr":
                source["value"] = url
    return result.model_copy(update={"url": url})


@router.get(
    "/{app}/{entity_id}/details",
    response_model=ItemDetails,
    responses={
        **_ERROR_RESPONSES,
        404: {
            "description": "The item does not exist, or the integration has no item details "
            "(``integration_details_unsupported``)."
        },
    },
    summary="Read the details of an integration item",
    description=(
        "The facts the item page shows (#244): a fixed set of fields per integration, empty "
        "ones left out, money and dates as typed values for the client to format.  A field "
        "that names a person (for Snipe-IT: assigned to) has ``value: null`` and its key in "
        "``restricted`` unless an admin turned on the integration's "
        "``integrations.<app>.show_person_names`` (ADR 0080).  ``image`` says whether the image "
        "route has a picture.  404 when the item does not exist or the integration gives no "
        "details (``integration_details_unsupported``); 503 when it is not set up; 502 with a "
        "fixed text when it fails or does not answer in time.  Needs read scope."
    ),
)
async def item_details(
    app: AppLiteral,
    entity_id: Annotated[str, Path(max_length=LOOKUP_IDENTIFIER_MAX)],
    _auth: ReadAuthDep,
) -> ItemDetails:
    try:
        return await answered(_lookup_service.details(app, entity_id))
    except DetailsUnsupportedError as exc:
        raise HTTPException(
            404,
            detail={
                "error_code": "integration_details_unsupported",
                "error_message": "This integration has no item details.",
            },
        ) from exc


@router.get(
    "/snipeit/loc/{code_or_id}/assets",
    response_model=LocationAssetsPage,
    responses={
        **_ERROR_RESPONSES,
        404: {"description": "No Snipe-IT location has the code (``location_not_found``)."},
        409: {"description": "Several locations have the code (``app-lookup-ambiguous``)."},
        422: {
            "description": "The text is no location code (``location_code_invalid``), or the "
            "code matches too many locations (``app-lookup-too-broad``)."
        },
    },
    summary="List the assets at a Snipe-IT location",
    description=(
        "The location a scanned location label names (a code, or the numeric id), its child "
        "locations (named ``<code>-...``, at most 200, as ``loc:<id>`` links) and one page of "
        "its assets. ``include_sublocations`` adds the assets of the child locations, each "
        "showing the child code as its location. At most 1000 assets are read per request; "
        "``total`` counts what was read and ``truncated`` says a bound or a read limit cut "
        "the answer. Person fields of an asset are never read or returned (ADR 0080). "
        "404 ``location_not_found`` (fixed text), 409 ``app-lookup-ambiguous`` with the "
        "candidates (``error_detail``), 422 ``app-lookup-too-broad``, 503 when Snipe-IT is "
        "not set up, 502 with a fixed text when it fails. Needs read scope; one request, "
        "one lookup slot, one deadline."
    ),
)
async def snipeit_location_assets(
    code_or_id: Annotated[str, Path(max_length=LOOKUP_IDENTIFIER_MAX)],
    request: Request,
    _auth: ReadAuthDep,
    page: Annotated[int, Query(ge=1, le=LOOKUP_PAGE_MAX)] = 1,
    page_size: Annotated[int, Query(ge=1, le=LOOKUP_PAGE_SIZE_MAX)] = 50,
    include_sublocations: bool = False,
) -> LocationAssetsPage:
    try:
        found = await answered(
            _lookup_service.location_assets(
                "snipeit",
                code_or_id,
                offset=(page - 1) * page_size,
                limit=page_size,
                include_sublocations=include_sublocations,
            )
        )
    except AppLookupNotFoundError as exc:
        # A fixed text: the exception text names the code the caller sent.
        raise HTTPException(
            404,
            detail={
                "error_code": "location_not_found",
                "error_message": "No location with this code was found.",
            },
        ) from exc

    def moved(hit: LookupHit) -> LookupHit:
        return hit.model_copy(update={"url": _public_link("snipeit", hit.url, request)})

    return LocationAssetsPage(
        location=moved(found.location),
        sublocations=[moved(h) for h in found.sublocations],
        items=[moved(h) for h in found.hits],
        page=page,
        page_size=page_size,
        total=found.total,
        truncated=found.truncated,
    )


@router.get(
    "/grocy/batteries/{battery_id}",
    response_model=GrocyBatteryResult,
    responses=_ERROR_RESPONSES,
    summary="Read a Grocy battery",
    description=(
        "Name, description, last and next charging and the number of charge cycles of one Grocy "
        "battery, for the page a scanned battery code opens.  Same access and errors as the "
        "product lookup: 404 when Grocy has no such battery, 503 when Grocy is not set up, "
        "502 when it fails."
    ),
)
async def grocy_battery(
    battery_id: GrocyIdPath, request: Request, _auth: ReadAuthDep
) -> GrocyBatteryResult:
    found = await answered(_lookup_service.grocy_battery(battery_id))
    return found.model_copy(update={"url": _public_link("grocy", found.url, request)})


@router.get(
    "/grocy/chores/{chore_id}",
    response_model=GrocyChoreResult,
    responses=_ERROR_RESPONSES,
    summary="Read a Grocy chore",
    description=(
        "Name, description, last and next execution and the assigned user of one Grocy chore, "
        "for the page a scanned chore code opens.  Same access and errors as the product lookup: "
        "404 when Grocy has no such chore, 503 when Grocy is not set up, 502 when it fails."
    ),
)
async def grocy_chore(
    chore_id: GrocyIdPath, request: Request, _auth: ReadAuthDep
) -> GrocyChoreResult:
    found = await answered(_lookup_service.grocy_chore(chore_id))
    return found.model_copy(update={"url": _public_link("grocy", found.url, request)})
