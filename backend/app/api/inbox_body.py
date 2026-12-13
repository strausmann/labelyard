# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A bounded JSON body for the inbox routes (P3 Task 6, F26).

``capped_json(Model)`` reads the body through :func:`read_bounded` (never more than the limit in
memory), parses it and validates it against ``Model``. A pydantic failure becomes a
``RequestValidationError`` carrying field paths only: the hub's validation handler answers the
envelope for ``/api/v1/inbox`` and repeats no input, so label text and keys are not echoed.

FastAPI would parse a body model before any dependency runs and so could not bound the read; the
route documents its body with :func:`body_openapi_extra` instead.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from pydantic.json_schema import models_json_schema

from app.api.bounded_body import read_bounded

INBOX_BODY_LIMIT = 262_144
"""256 KiB: the largest request of 50 items with bounded labels is far smaller."""

_BODY_MODELS: list[type[BaseModel]] = []


def _too_large(limit: int) -> Callable[[], HTTPException]:
    def make() -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail={
                "error_code": "body_too_large",
                "error_message": f"The request body is larger than {limit // 1024} KiB.",
            },
        )

    return make


def _invalid(*loc: str | int, kind: str, message: str) -> dict[str, Any]:
    return {"type": kind, "loc": ("body", *loc), "msg": message, "input": None}


def capped_json[M: BaseModel](
    model: type[M], limit: int = INBOX_BODY_LIMIT
) -> Callable[[Request], Awaitable[M]]:
    """A dependency that returns the request body as ``model``, read with a byte limit."""

    async def dependency(request: Request) -> M:
        raw = await read_bounded(request, limit, _too_large(limit))
        try:
            document = json.loads(raw)
        except (ValueError, RecursionError):
            raise RequestValidationError(
                [_invalid(kind="json_invalid", message="The body is not valid JSON.")]
            ) from None
        try:
            return model.model_validate(document)
        except ValidationError as exc:
            # Type, location and message only: ``input`` and ``ctx`` can hold caller text.
            raise RequestValidationError(
                [
                    _invalid(*err["loc"], kind=err["type"], message=err["msg"])
                    for err in exc.errors(include_input=False, include_url=False)
                ]
            ) from None

    return dependency


def body_openapi_extra(model: type[BaseModel]) -> dict[str, Any]:
    """The OpenAPI request body of a route that reads it with :func:`capped_json`."""
    if model not in _BODY_MODELS:
        _BODY_MODELS.append(model)
    return {
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": {"$ref": f"#/components/schemas/{model.__name__}"}}
            },
        }
    }


def declare_body_schemas(schema: dict[str, Any]) -> None:
    """Add the models of every ``body_openapi_extra`` route to the document's components."""
    if not _BODY_MODELS:
        return
    _, defs = models_json_schema(
        [(m, "validation") for m in _BODY_MODELS],
        ref_template="#/components/schemas/{model}",
    )
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    for name, definition in defs.get("$defs", {}).items():
        components.setdefault(name, definition)
