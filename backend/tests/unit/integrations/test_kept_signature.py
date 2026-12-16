# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Signature verification of the Kept label webhook (1.9.0 P5a, #489, ADR 0085).

Every secret is an invented test value.
"""

from __future__ import annotations

import ast
import hashlib
import hmac
import json
from pathlib import Path

import pytest
from app.integrations.kept import signature as signature_module
from app.integrations.kept.signature import SignatureRefused, verify

from tests.helpers.kept_sender import delivery_body, sign

SECRET = b"invented-kept-secret-0123456789abcdef"
OTHER = b"another-invented-secret-0123456789ab"
NOW = 1_800_000_000
BODY = delivery_body()
HEX64 = "a" * 64


def header(body: bytes = BODY, secret: bytes = SECRET, t: int = NOW) -> str:
    return sign(body, secret.decode(), t=t)


def reason(
    hdr: str | None, body: bytes = BODY, secrets: list[bytes] | None = None, now: int = NOW
) -> str:
    with pytest.raises(SignatureRefused) as caught:
        verify(hdr, body, [SECRET] if secrets is None else secrets, now=now)
    return caught.value.reason


def test_valid_signature_verifies() -> None:
    got = verify(header(), BODY, [SECRET], now=NOW)
    assert got.timestamp == NOW
    assert got.digest == hashlib.sha256(f"{NOW}.".encode() + BODY).hexdigest()


def test_one_flipped_body_byte_refused() -> None:
    flipped = bytearray(BODY)
    flipped[10] ^= 0x01
    assert reason(header(), bytes(flipped)) == "signature_mismatch"


def test_resigned_whitespace_variant_refused() -> None:
    pretty = json.dumps(json.loads(BODY), indent=2).encode()
    assert reason(header(), pretty) == "signature_mismatch"
    assert verify(header(pretty), pretty, [SECRET], now=NOW).timestamp == NOW


def test_missing_header_reason_signature_missing() -> None:
    assert reason(None) == "signature_missing"
    assert reason("") == "signature_missing"


@pytest.mark.parametrize(
    "bad",
    [
        f"t={NOW}",
        "t=",
        f"t={NOW},v1=",
        f"t={NOW},v1={'A' * 64}",
        f"t={NOW},v1={'a' * 63}",
        f"t={NOW},v1={'a' * 65}",
        f"t=12ab,v1={HEX64}",
        f"v1={HEX64}",
        "x" * 513,
        f"t={NOW},v1={HEX64}," + "p=" + "z" * 450,
    ],
)
def test_malformed_table(bad: str) -> None:
    assert reason(bad) == "signature_malformed"


def test_empty_secret_candidate_is_secret_not_set() -> None:
    forged = sign(BODY, "", t=NOW)
    assert reason(forged, secrets=[b""]) == "secret_not_set"
    assert reason(forged, secrets=[SECRET, b""]) == "secret_not_set"


def test_parser_whitespace_empty_and_unicode_rows() -> None:
    good = header().split("v1=")[1]
    rows = [
        f"t={NOW}, v1={good}",
        f"t={NOW},v1={good},",
        f"t={NOW},,v1={good}",
        f"t=\u0661\u0668\u0660\u0660\u0660\u0660\u0660\u0660\u0660\u0660,v1={good}",
        f"t={NOW},V1={good}",
        f"t={'1' * 13},v1={good}",
    ]
    for row in rows:
        assert reason(row) == "signature_malformed", row


def test_512_byte_header_with_three_v1_verifies() -> None:
    good = header().split("v1=")[1]
    hdr = f"t={NOW},v1={HEX64},v1={'b' * 64},v1={good}"
    assert len(hdr.encode()) <= 512
    assert verify(hdr, BODY, [SECRET], now=NOW).timestamp == NOW
    padded = hdr + "," + "p=" + "z" * (512 - len(hdr) - 3)
    assert len(padded.encode()) == 512
    assert verify(padded, BODY, [SECRET], now=NOW).timestamp == NOW
    assert reason(padded + "z") == "signature_malformed"


def test_wrong_secret_reason_mismatch() -> None:
    assert reason(header(secret=OTHER)) == "signature_mismatch"


def test_no_secret_reason_secret_not_set() -> None:
    assert reason(header(), secrets=[]) == "secret_not_set"


@pytest.mark.parametrize("delta", [-300, 300])
def test_timestamp_window_edges_accepted(delta: int) -> None:
    assert verify(header(t=NOW + delta), BODY, [SECRET], now=NOW).timestamp == NOW + delta


@pytest.mark.parametrize("delta", [-301, 301])
def test_timestamp_window_outside_refused(delta: int) -> None:
    assert reason(header(t=NOW + delta)) == "timestamp_stale"


def test_second_v1_value_is_tried() -> None:
    good = header().split("v1=")[1]
    hdr = f"t={NOW},v1={HEX64},v1={good}"
    assert verify(hdr, BODY, [SECRET], now=NOW).digest


def test_header_parser_limits() -> None:
    good = header().split("v1=")[1]
    three = f"t={NOW},v1={HEX64},v1={HEX64},v1={good}"
    assert verify(three, BODY, [SECRET], now=NOW).timestamp == NOW
    assert reason(f"t={NOW},v1={HEX64},v1={HEX64},v1={HEX64},v1={good}") == "signature_malformed"
    assert reason(f"t={NOW},t={NOW},v1={good}") == "signature_malformed"
    assert reason(f"t=0{NOW},v1={good}") == "signature_malformed"
    assert reason(f"t=+{NOW},v1={good}") == "signature_malformed"
    assert reason(f"t=-{NOW},v1={good}") == "signature_malformed"
    eight = f"t={NOW},v1={good}," + ",".join(f"p{i}=x" for i in range(6))
    assert eight.count("=") == 8
    assert verify(eight, BODY, [SECRET], now=NOW).timestamp == NOW
    assert reason(eight + ",p9=x") == "signature_malformed"
    assert reason(f"t={NOW},v1={good},novalue") == "signature_malformed"
    assert verify(f"t={NOW},v1={good},future=thing", BODY, [SECRET], now=NOW).timestamp == NOW


def test_digest_covers_t_and_body_only() -> None:
    good = header().split("v1=")[1]
    base = verify(header(), BODY, [SECRET], now=NOW).digest
    bogus = f"t={NOW},v1={HEX64},v1={good}"
    reordered = f"v1={good},t={NOW}"
    extra = f"t={NOW},v1={good},unknown=1"
    for hdr in (bogus, reordered, extra):
        assert verify(hdr, BODY, [SECRET], now=NOW).digest == base
    other_body = delivery_body(copies=2)
    assert verify(header(other_body), other_body, [SECRET], now=NOW).digest != base
    assert verify(header(t=NOW + 1), BODY, [SECRET], now=NOW).digest != base


def test_previous_secret_candidate_verifies() -> None:
    got = verify(header(secret=OTHER), BODY, [SECRET, OTHER], now=NOW)
    assert got.timestamp == NOW


def test_stale_and_forged_reads_as_mismatch() -> None:
    # Authenticity is judged before freshness: staleness is reported only for a genuine message.
    assert reason(header(secret=OTHER, t=NOW - 1000)) == "signature_mismatch"


def test_stale_and_mismatch_have_different_reasons() -> None:
    assert reason(header(t=NOW - 1000)) == "timestamp_stale"
    assert reason(header(secret=OTHER)) == "signature_mismatch"


def test_every_candidate_is_computed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real = hmac.compare_digest

    def counting(a: bytes, b: bytes) -> bool:
        calls.append(1)
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", counting)
    good = header().split("v1=")[1]
    verify(f"t={NOW},v1={good},v1={HEX64}", BODY, [SECRET, OTHER], now=NOW)
    assert len(calls) == 4  # 2 candidates x 2 v1 values, the first match stops nothing


def test_compare_is_constant_time() -> None:
    # A source-text guard: it checks text, not behaviour. It sees only ``==``/``!=`` whose
    # operand names contain one of the listed words; renamed variables, attribute operands and
    # comparisons inside helpers are invisible to it. There is no behavioural timing test, and
    # ``test_every_candidate_is_computed`` is the behavioural complement.
    path = Path(signature_module.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    source = path.read_text(encoding="utf-8")
    assert "hmac.compare_digest" in source
    secretive = ("mac", "digest", "expected", "presented", "value", "secret")
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and any(
            isinstance(o, ast.Eq | ast.NotEq) for o in node.ops
        ):
            names = [n.id.lower() for n in ast.walk(node) if isinstance(n, ast.Name)]
            assert not any(w in n for n in names for w in secretive), (
                f"{path.name}:{node.lineno}: {ast.unparse(node)}"
            )
