# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept's label webhook: ``POST /api/v1/webhook/kept/label`` (1.9.0 P5a, #489, spec section 6).

Kept sends one signed ``label.print`` per label. The signature is the only credential
(:func:`app.api.dependencies.kept_signature.require_kept_signature`, spec 6.1 steps 1 to 5). This
module carries the steps after it:

6. ``Kept-Delivery`` missing or not 1 to 128 printable ASCII characters: ``400
   delivery_id_invalid``;
7. a repeat of a delivery that is final answers ``200 duplicate`` from a read-only lookup of the
   signed-message digest (the delivery id is irrelevant; it is unsigned);
8. the body is read against :class:`KeptLabelPayload`: ``422 kept_label_invalid``, more than ten
   copies ``422 kept_copies_too_many``. ``label_url`` is never read;
9. a test delivery (``"test": true`` in the **signed body**; the ``Kept-Test`` header is never
   trusted) is remembered by its signed-message key and answers ``200 test``. It prints and
   parks nothing and leaves no delivery-id key.

10. every other delivery goes through the Kept rule set
    (:func:`app.inbox.kept_execute.process_delivery`): once-only, the cap, the ``prepare`` checks,
    parking and printing. ``202`` with what was decided and done, ``200 duplicate`` for a repeat.

No answer repeats the body, a header, the secret or a printer name.
"""

from __future__ import annotations

import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.kept_signature import (
    VerifiedDelivery,
    kept_error,
    require_kept_signature,
)
from app.api.print_errors import HUB_STOPPING_HEADERS
from app.api.webhook_call_log import record as record_call
from app.db.session import get_session
from app.inbox import kept_execute
from app.inbox.safe_log import log_failure
from app.integrations.kept import once
from app.schemas.kept_label import (
    KeptCopiesError,
    KeptLabelAccepted,
    KeptLabelPayload,
    copies_for_line,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/webhook", tags=["webhooks"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
SignedDep = Annotated[VerifiedDelivery, Depends(require_kept_signature)]

DELIVERY_HEADER = "kept-delivery"


def _delivery_id_of(request: Request) -> str:
    """The delivery id, or ``400 delivery_id_invalid`` (one header, 1 to 128 printable ASCII)."""
    values = request.headers.getlist(DELIVERY_HEADER)
    if len(values) == 1 and once.delivery_id_valid(values[0]):
        return values[0]
    record_call(request, outcome="rejected", reason="delivery_id_invalid")
    raise kept_error(
        status.HTTP_400_BAD_REQUEST,
        "delivery_id_invalid",
        "Kept-Delivery must be one header of 1 to 128 printable ASCII characters.",
    )


def _payload_of(request: Request, raw: bytes) -> KeptLabelPayload:
    """The validated payload, or ``422``; neither the body nor a validation message is echoed."""
    try:
        payload = KeptLabelPayload.model_validate(json.loads(raw))
    except (ValueError, RecursionError, ValidationError):  # ValidationError is a ValueError too
        record_call(request, outcome="rejected", reason="payload_invalid")
        raise kept_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "kept_label_invalid",
            "The label request could not be read.",
        ) from None
    try:
        copies_for_line(payload)
    except KeptCopiesError:
        record_call(request, outcome="rejected", reason="copies_too_many")
        raise kept_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "kept_copies_too_many",
            "A delivery prints at most 10 copies.",
        ) from None
    return payload


def _inlined(schema: dict[str, Any]) -> dict[str, Any]:
    """The payload schema with its ``$defs`` resolved in place (the body is read by hand, so the
    definitions would have no ``#/$defs`` to point at inside the OpenAPI document)."""
    defs: dict[str, Any] = schema.get("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                return resolve(defs[ref.removeprefix("#/$defs/")])
            return {key: resolve(value) for key, value in node.items() if key != "$defs"}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    resolved: dict[str, Any] = resolve(schema)
    return resolved


_OPENAPI_EXTRA: dict[str, Any] = {
    "parameters": [
        {
            "name": "Kept-Signature",
            "in": "header",
            "required": True,
            "description": (
                "``t=<unix seconds>,v1=<hex>``: the HMAC-SHA256 of ``<t>.`` and the raw body with "
                "the shared secret, at most 300 s old. The only credential"
            ),
            "schema": {"type": "string", "maxLength": 512},
        },
        {
            "name": "Kept-Delivery",
            "in": "header",
            "required": True,
            "description": "Kept's delivery id, 1 to 128 printable ASCII characters (not signed)",
            "schema": {"type": "string", "minLength": 1, "maxLength": 128},
        },
    ],
    "requestBody": {
        "required": True,
        "description": "The JSON object Kept sends for ``label.print``, at most 64 KiB",
        "content": {"application/json": {"schema": _inlined(KeptLabelPayload.model_json_schema())}},
    },
}

_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "description": (
            "``outcome: duplicate`` (a repeat of a delivery that was handled; the first ids) or "
            "``outcome: test`` (a valid test delivery; nothing printed or parked)."
        ),
        "model": KeptLabelAccepted,
    },
    400: {"description": "``delivery_id_invalid``: ``Kept-Delivery`` is missing or malformed."},
    401: {"description": "``invalid_signature``: one text for every cause."},
    409: {
        "description": (
            "``kept_delivery_incomplete``, ``kept_rules_changed`` or ``inbox_full``: print the "
            "label again from Kept. ``kept_delivery_incomplete`` also answers a failure after "
            "part of the label was printed or parked: the label may already be printing, so "
            "check the printer first. Kept's Try again sends the label again as a new print "
            "(set the copies to what is missing); only a repeat with the same Idempotency-Key "
            "is recognised and prints nothing twice."
        )
    },
    413: {"description": "``body_too_large``: the body is larger than 64 KiB."},
    415: {"description": "``json_required``: the body is not ``application/json``."},
    422: {
        "description": (
            "``kept_label_invalid``, ``kept_copies_too_many`` (more than 10 copies) or "
            "``web_address_required``."
        )
    },
    429: {
        "description": (
            "``rate_limit_exceeded``: over 120 deliveries a minute, or too many at once (a "
            "delivery waits at most 1.5 s for its turn); nothing was printed or stored, send it "
            "again after Retry-After."
        )
    },
    500: {
        "description": (
            "``kept_label_failed``: a storage error before any label was printed or parked, so "
            "nothing happened; Print again in Kept."
        )
    },
    503: {
        "description": (
            "``kept_label_disabled``, ``kept_label_printer_unavailable``, "
            "``kept_label_sheet_type_unavailable`` or ``hub_stopping`` (the hub was told to stop; "
            "nothing was stored or printed, with ``Retry-After``: press Try again in Kept after "
            "the restart)."
        ),
        "headers": HUB_STOPPING_HEADERS,
    },
}


@router.post(
    "/kept/label",
    response_model=KeptLabelAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Accept a label delivery of Kept's label webhook",
    description=(
        "Kept's label webhook (``label.print``). **Authentication:** the ``Kept-Signature`` "
        "header alone (an HMAC of the raw body with the shared secret set on the Kept settings "
        "page); there is no API key. Every refusal of the signature answers ``401 "
        "invalid_signature``; the cause is in the webhook call log. The route is off until the "
        "webhook is enabled. A repeat of a delivery answers ``200`` with ``outcome: duplicate``; "
        "Kept's **Test webhook** answers ``200`` with ``outcome: test`` and prints nothing."
    ),
    openapi_extra=_OPENAPI_EXTRA,
    responses=_RESPONSES,
)
async def kept_label_webhook(
    request: Request, response: Response, session: SessionDep, delivery: SignedDep
) -> KeptLabelAccepted:
    """Spec 6.1 steps 6 to 11."""
    delivery_id = _delivery_id_of(request)
    async with kept_execute.admission(request):
        return await _admitted(request, response, session, delivery, delivery_id)


async def _admitted(
    request: Request,
    response: Response,
    session: AsyncSession,
    delivery: VerifiedDelivery,
    delivery_id: str,
) -> KeptLabelAccepted:
    try:
        duplicate = await once.peek_duplicate(
            session, delivery_id=delivery_id, digest=delivery.digest
        )
    except Exception as exc:
        log_failure(logger, "a Kept delivery could not be looked up", exc=exc)
        record_call(request, outcome="rejected", reason="storage_failed")
        raise kept_error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "kept_label_failed",
            "The delivery could not be recorded.",
        ) from None
    if duplicate is not None:
        record_call(
            request,
            outcome="duplicate",
            inbox_item_ids=duplicate.item_ids,
            job_ids=duplicate.job_ids,
        )
        response.status_code = status.HTTP_200_OK
        return KeptLabelAccepted(
            outcome="duplicate", item_ids=duplicate.item_ids, job_ids=duplicate.job_ids
        )
    payload = _payload_of(request, delivery.raw)
    if payload.test:
        try:
            await once.record_test(session, digest=delivery.digest)
        except Exception as exc:
            log_failure(logger, "Kept test delivery could not be remembered", exc=exc)
            raise kept_error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "kept_label_failed",
                "The delivery could not be recorded.",
            ) from None
        record_call(request, outcome="test")
        response.status_code = status.HTTP_200_OK
        return KeptLabelAccepted(outcome="test", item_ids=[], job_ids=[])
    result = await kept_execute.process_delivery(
        request,
        session,
        delivery,
        payload,
        on_rule=lambda rule_id: record_call(request, integration="kept", rule_id=rule_id),
    )
    record_call(
        request, outcome=result.outcome, inbox_item_ids=result.item_ids, job_ids=result.job_ids
    )
    if result.outcome == "duplicate":
        response.status_code = status.HTTP_200_OK
    return KeptLabelAccepted(
        outcome=result.outcome, item_ids=result.item_ids, job_ids=result.job_ids
    )
