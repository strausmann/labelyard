# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A test sender that signs a Kept label delivery the way Kept does (1.9.0 P5a, #489).

``Kept-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">``. All values the
callers pass are invented test values.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "kept_label_test_delivery.json"


def sign(body: bytes, secret: str, *, t: int) -> str:
    """The ``Kept-Signature`` header value for ``body`` signed with ``secret`` at time ``t``."""
    mac = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={t},v1={mac}"


def kept_headers(
    body: bytes, secret: str, *, t: int, delivery: str, test: bool = False
) -> dict[str, str]:
    """The headers of one delivery; ``Kept-Test`` only when ``test`` is set."""
    headers = {
        "Content-Type": "application/json",
        "Kept-Event": "label.print",
        "Kept-Delivery": delivery,
        "Kept-Signature": sign(body, secret, t=t),
    }
    if test:
        headers["Kept-Test"] = "true"
    return headers


def delivery_body(kind: str = "thing", **overrides: Any) -> bytes:
    """The compact JSON bytes of the recorded test delivery with ``kind`` and overrides applied."""
    payload: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["kind"] = kind
    payload.update(overrides)
    return json.dumps(payload, separators=(",", ":")).encode()
