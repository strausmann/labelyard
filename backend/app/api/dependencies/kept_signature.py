# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Authentication of Kept's label webhook: the ``Kept-Signature`` alone (1.9.0 P5a, #489, ADR 0085).

Spec 6.1 steps 1 to 5, in this order, and nothing is written before the call is authenticated
except the budgeted call log row:

1. the switch is off: ``503 kept_label_disabled``;
2. the body is not JSON: ``415 json_required`` (before the signature, so a form post costs no HMAC);
3. the bounded read, at most 64 KiB: ``413 body_too_large``;
4. the signature: every refusal is the same ``401 invalid_signature`` (one text, no header that
   tells the causes apart); the finer reason goes to the call log only;
5. ``publish_auth``: only now the call log counts the call as authenticated.

No header other than ``Kept-Signature`` is consulted for authentication: an ``Authorization``
header, whatever an operator saved as Kept's header name, is ignored. No answer, log line or
exception text carries the secret, the signature, the delivery id or any part of the body.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from fastapi import HTTPException, Request, status

from app.api.bounded_body import read_bounded
from app.api.webhook_call_log import publish_auth
from app.api.webhook_call_log import record as record_call
from app.integrations.kept import signature
from app.integrations.kept.webhook_secret import KeptWebhookSecrets

MAX_BODY_BYTES = 64 * 1024
SIGNATURE_HEADER = "kept-signature"
AUTH_SOURCE = "kept-webhook"


@dataclass(frozen=True)
class VerifiedDelivery:
    """What the dependency hands on: the raw bytes as read and the digest the HMAC covered."""

    raw: bytes
    digest: str


def kept_error(http_status: int, code: str, message: str) -> HTTPException:
    """The fixed-text error of the Kept route (ADR 0068): a code and a sentence, nothing else."""
    return HTTPException(
        status_code=http_status, detail={"error_code": code, "error_message": message}
    )


def _too_large() -> HTTPException:
    return kept_error(
        status.HTTP_413_CONTENT_TOO_LARGE,
        "body_too_large",
        "The request body is larger than 64 KiB.",
    )


def _invalid_signature() -> HTTPException:
    return kept_error(
        status.HTTP_401_UNAUTHORIZED,
        "invalid_signature",
        "The signature is missing or not valid.",
    )


def _is_json(content_type: str) -> bool:
    """``application/json``, with or without parameters; nothing that only looks like it."""
    return content_type.split(";", 1)[0].strip().lower() == "application/json"


def _secrets_of(request: Request) -> KeptWebhookSecrets:
    secrets: KeptWebhookSecrets = request.app.state.kept_webhook_secrets
    return secrets


async def require_kept_signature(request: Request) -> VerifiedDelivery:
    """Spec 6.1 steps 1 to 5; returns the raw body and the signed-message digest."""
    secrets = _secrets_of(request)
    if not secrets.enabled():
        raise kept_error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "kept_label_disabled",
            "The Kept label webhook is switched off.",
        )
    if not _is_json(request.headers.get("content-type", "")):
        raise kept_error(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "json_required", "Send the label as JSON."
        )
    raw = await read_bounded(request, MAX_BODY_BYTES, _too_large)
    headers = request.headers.getlist(SIGNATURE_HEADER)
    try:
        if len(headers) > 1:  # two signature headers are one malformed request, not a choice
            raise signature.SignatureRefused("signature_malformed")
        verified = signature.verify(
            headers[0] if headers else None, raw, secrets.candidates(), now=int(time.time())
        )
    except signature.SignatureRefused as refused:
        record_call(request, outcome="rejected", reason=refused.reason)
        raise _invalid_signature() from None
    publish_auth(request, AUTH_SOURCE, None)
    return VerifiedDelivery(raw=raw, digest=verified.digest)
