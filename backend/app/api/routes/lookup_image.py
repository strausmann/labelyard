# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The picture of an integration item, served by the hub (ADR 0078, spec 7).

Routes
------
GET    /api/v1/lookup/{app}/{entity_id}/image?size=thumb|detail — the picture (read scope)
DELETE /api/v1/lookup/{app}/image-cache — drop the integration's cached pictures (admin)

The route owns the mapping of image failures to fixed codes and texts: no address, path, token
or upstream answer reaches the response (ADR 0068, CWE-209). Work is bounded in the service
(one deadline and a ``lookup_gate()`` slot per upstream step); the caller pays one request.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel

from app.api.routes.lookup import AppLiteral
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_admin, require_read_picture
from app.images.errors import ImageBusy, ImageError
from app.images.service import ImageService
from app.schemas.print_request import LOOKUP_IDENTIFIER_MAX
from app.services.errors import IntegrationNotConfiguredError

router = APIRouter(prefix="/api/v1/lookup", tags=["lookup"])

PictureAuthDep = Annotated[AuthContext, Depends(require_read_picture)]
AdminAuthDep = Annotated[AuthContext, Depends(require_admin)]

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    404: {"description": "The item has no picture (`item_image_not_found`)."},
    503: {"description": "The integration is not set up (`integration_not_configured`)."},
    422: {"description": "Unknown integration or size."},
    429: {
        "description": (
            "Too many pictures are waiting to be decoded, or the key's picture limit, ten "
            "times its per-minute limit (`rate_limit_exceeded`), with Retry-After."
        )
    },
    502: {"description": "The picture was refused or could not be fetched."},
}

_HEADERS = {
    # The browser may keep the picture but asks before every use (a 304 while the ETag holds):
    # after a sign-out it does not show it from its cache.
    "Cache-Control": "private, no-cache",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'",
    "Content-Disposition": "inline",
}


class ImageCachePurge(BaseModel):
    removed: int
    failed: int


def _service(request: Request) -> ImageService:
    service: ImageService = request.app.state.image_service
    return service


@router.get(
    "/{app}/{entity_id}/image",
    responses={
        **_ERROR_RESPONSES,
        200: {"content": {"image/webp": {}, "image/png": {}}, "description": "The picture."},
        304: {"description": "The caller's `If-None-Match` is still current."},
    },
    response_class=Response,
    summary="The picture of an integration item",
    description=(
        "The item's picture as bytes the hub produced itself (WebP, or PNG when it has "
        "transparency or is drawn by the hub), 160 px (`thumb`) or 640 px (`detail`) on the "
        "long edge.  The app's address and token never reach the browser.  An item without "
        "a picture answers 404 `item_image_not_found` (the UI shows its placeholder); a "
        "picture the hub refuses to pass on answers 502 `image_refused`, an app that does not "
        "answer 502 `image_upstream_failed`; all with fixed texts.  Needs read scope."
    ),
)
async def item_image(
    app: AppLiteral,
    entity_id: Annotated[str, Path(max_length=LOOKUP_IDENTIFIER_MAX)],
    request: Request,
    _auth: PictureAuthDep,
    size: Annotated[Literal["thumb", "detail"], Query(description="Long edge: 160 or 640 px")] = (
        "thumb"
    ),
) -> Response:
    try:
        served = await _service(request).image(app, entity_id, size)
    except IntegrationNotConfiguredError:
        raise HTTPException(
            503,
            detail={
                "error_code": "integration_not_configured",
                "error_message": "The integration is not set up.",
            },
        ) from None
    except ImageBusy as exc:
        raise HTTPException(
            exc.status,
            detail={
                "error_code": exc.code,
                "error_message": exc.message,
                "retry_after_seconds": exc.retry_after_s,
            },
            headers={"Retry-After": str(exc.retry_after_s)},
        ) from None
    except ImageError as exc:
        raise HTTPException(
            exc.status, detail={"error_code": exc.code, "error_message": exc.message}
        ) from None
    headers = {**_HEADERS, "ETag": served.etag}
    if request.headers.get("if-none-match") == served.etag:
        return Response(status_code=304, headers=headers)
    return Response(content=served.data, media_type=served.content_type, headers=headers)


@router.delete(
    "/{app}/image-cache",
    response_model=ImageCachePurge,
    responses={
        422: {"description": "Unknown integration."},
        500: {"description": "Part of the cache could not be removed."},
    },
    summary="Drop an integration's cached pictures",
    description=(
        "Removes every cached picture of one integration (they are fetched again when "
        "needed).  Needs admin scope.  Changing the integration's address or token does "
        "this on its own; this is for an operator who wants the space or a fresh start."
    ),
)
async def purge_image_cache(
    app: AppLiteral, request: Request, _auth: AdminAuthDep
) -> ImageCachePurge:
    result = await _service(request).purge(app)
    if result.failed:
        raise HTTPException(
            500,
            detail={
                "error_code": "image_cache_purge_failed",
                "error_message": "Part of the image cache could not be removed.",
            },
        )
    return ImageCachePurge(removed=result.removed, failed=result.failed)
