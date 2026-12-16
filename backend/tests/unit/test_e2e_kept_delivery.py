# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The e2e control route signs a Kept delivery the way the hub verifies it (1.9.0 P5a, #489)."""

from __future__ import annotations

import json

import pytest
from app.integrations.kept.signature import SignatureRefused, verify
from app.schemas.kept_label import KeptLabelPayload
from pydantic import ValidationError

from tests.e2e_app import _KeptDelivery, _signed_kept_delivery

SECRET = b"a" * 64
NOW = 1_765_800_000


def test_a_signed_delivery_passes_the_hubs_own_verification() -> None:
    raw, headers = _signed_kept_delivery(SECRET, _KeptDelivery(), NOW)
    verified = verify(headers["Kept-Signature"], raw, [SECRET], now=NOW)
    assert verified.timestamp == NOW
    payload = KeptLabelPayload.model_validate(json.loads(raw))
    assert (payload.kind, payload.name, payload.copies, payload.test) == (
        "thing",
        "Cordless drill",
        1,
        False,
    )
    assert 1 <= len(headers["Kept-Delivery"]) <= 128


def test_the_signature_belongs_to_the_secret_and_the_moment() -> None:
    raw, headers = _signed_kept_delivery(SECRET, _KeptDelivery(), NOW)
    with pytest.raises(SignatureRefused) as wrong:
        verify(headers["Kept-Signature"], raw, [b"b" * 64], now=NOW)
    assert wrong.value.reason == "signature_mismatch"
    with pytest.raises(SignatureRefused) as stale:
        verify(headers["Kept-Signature"], raw, [SECRET], now=NOW + 301)
    assert stale.value.reason == "timestamp_stale"
    with pytest.raises(SignatureRefused):
        verify(headers["Kept-Signature"], raw + b" ", [SECRET], now=NOW)


def test_a_test_delivery_carries_the_flag_in_the_signed_body() -> None:
    raw, _ = _signed_kept_delivery(SECRET, _KeptDelivery(test=True, copies=2), NOW)
    assert json.loads(raw)["test"] is True
    assert json.loads(raw)["copies"] == 2


def test_the_body_refuses_unknown_fields_and_bad_values() -> None:
    for bad in (
        {"secret": "x"},
        {"kind": "room"},
        {"short_code": "abc"},
        {"copies": 11},
        {"name": ""},
    ):
        with pytest.raises(ValidationError):
            _KeptDelivery.model_validate(bad)
