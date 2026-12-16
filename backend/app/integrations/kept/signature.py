# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Signature verification of the Kept label webhook (1.9.0 P5a, #489, ADR 0085).

``Kept-Signature`` is the webhook's only authentication: ``t=<unix seconds>,v1=<hex>`` where the
value is ``HMAC-SHA256(secret, b"<t>." + raw body)``. The HMAC is computed for every candidate
secret and every ``v1`` value, never stopping at a match, and compared with
``hmac.compare_digest`` on bytes, so neither the secret nor the position of a match shows in the
time taken. The header text is never used as a key: the digest returned covers only the verified
``t`` and the raw body, so a bogus extra ``v1``, another parameter order or an unknown parameter
cannot mint a second key for the same signed message.

A refusal carries a reason for the call log; callers answer every one of them the same way.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

Reason = Literal[
    "signature_missing",
    "signature_malformed",
    "signature_mismatch",
    "timestamp_stale",
    "secret_not_set",
]

MAX_HEADER_BYTES = 512
MAX_PARAMETERS = 8
MAX_V1_VALUES = 3
WINDOW_SECONDS = 300

_TIMESTAMP = re.compile(r"(?:0|[1-9][0-9]{0,11})")
_V1 = re.compile(r"[0-9a-f]{64}")
_NAME = re.compile(r"[A-Za-z0-9_-]+")


class SignatureRefused(Exception):  # noqa: N818 - name fixed by the plan
    """The request is not authenticated. ``reason`` goes to the call log, never into the answer."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


@dataclass(frozen=True)
class VerifiedSignature:
    """``digest`` is the SHA-256 hex of ``b"<t>." + raw_body``, exactly what the HMAC covers."""

    timestamp: int
    digest: str


def _parse(header: str) -> tuple[str, list[str]]:
    """The canonical ``t`` string and the ``v1`` values, or ``SignatureRefused``."""
    try:
        encoded = header.encode("ascii")
    except UnicodeEncodeError:
        raise SignatureRefused("signature_malformed") from None
    if len(encoded) > MAX_HEADER_BYTES:
        raise SignatureRefused("signature_malformed")
    parts = header.split(",")
    if len(parts) > MAX_PARAMETERS:
        raise SignatureRefused("signature_malformed")
    stamps: list[str] = []
    macs: list[str] = []
    for part in parts:
        name, sep, value = part.partition("=")
        if not sep or not _NAME.fullmatch(name):
            raise SignatureRefused("signature_malformed")
        if name == "t":
            stamps.append(value)
        elif name == "v1":
            macs.append(value)
    if len(stamps) != 1 or not _TIMESTAMP.fullmatch(stamps[0]):
        raise SignatureRefused("signature_malformed")
    if not 1 <= len(macs) <= MAX_V1_VALUES or not all(_V1.fullmatch(m) for m in macs):
        raise SignatureRefused("signature_malformed")
    return stamps[0], macs


def verify(
    header: str | None, raw_body: bytes, secrets: Sequence[bytes], *, now: int
) -> VerifiedSignature:
    """Authenticate one delivery or raise ``SignatureRefused``.

    An empty secret anywhere in ``secrets`` counts as no secret: an empty key would authenticate
    anyone. Reasons are decided in this order: ``secret_not_set``, ``signature_missing``,
    ``signature_malformed``, ``signature_mismatch``, ``timestamp_stale``; freshness is judged
    only for an authentic message.
    """
    if not secrets or not all(secrets):
        raise SignatureRefused("secret_not_set")
    if not header:
        raise SignatureRefused("signature_missing")
    stamp, presented = _parse(header)
    signed = f"{stamp}.".encode() + raw_body
    matched = False
    for secret in secrets:
        expected = hmac.new(secret, signed, hashlib.sha256).digest()
        for value in presented:
            # Every pair is compared, whatever matched before: no early exit.
            if hmac.compare_digest(expected, bytes.fromhex(value)):
                matched = True
    if not matched:
        raise SignatureRefused("signature_mismatch")
    timestamp = int(stamp)
    if abs(now - timestamp) > WINDOW_SECONDS:
        raise SignatureRefused("timestamp_stale")
    return VerifiedSignature(timestamp=timestamp, digest=hashlib.sha256(signed).hexdigest())
