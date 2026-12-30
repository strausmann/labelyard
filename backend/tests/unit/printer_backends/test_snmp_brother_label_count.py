# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A PT-P900W keeps prtMarkerLifeCount at 0; its labels are counted in Brother's own record."""

from __future__ import annotations

import pytest
from app.printer_backends.snmp_helper import (
    BROTHER_MAINTENANCE_OID,
    parse_brother_label_count,
    query_preflight,
)
from pysnmp.proto import rfc1902, rfc1905

pytestmark = pytest.mark.anyio

# Read from a PT-P900W (firmware 2.01) before and after a batch of three labels.
BEFORE = bytes.fromhex(
    "d2010400000031d1010400000018000104000000326001040000009c1200040000000016000400000000ff"
)
AFTER = bytes.fromhex(
    "d2010400000034d101040000001b00010400000035600104000000a21200040000000016000400000000ff"
)


def test_the_label_count_rises_by_the_labels_printed() -> None:
    assert parse_brother_label_count(BEFORE) == 50
    assert parse_brother_label_count(AFTER) == 53


@pytest.mark.parametrize(
    "raw",
    [b"", b"\xff", b"\x00\x01\x04\x00", b"\x00\x01\x02\x00\x05\xff\xff\xff", BEFORE[:14] + b"\xff"],
    ids=["empty", "end-only", "cut-off", "other-length", "no-label-entry"],
)
def test_a_record_without_a_label_count_is_none(raw: bytes) -> None:
    assert parse_brother_label_count(raw) is None


def _fake(monkeypatch: pytest.MonkeyPatch, standard: int, answers: list[object]) -> list[str]:
    """The standard counter reads *standard*; each Brother request takes the next of *answers*
    (``None``: a timeout). Returns the Brother requests made."""
    asked: list[str] = []

    async def fake_get_cmd(*args, **_kwargs):
        if len(args) == 5:
            asked.append(BROTHER_MAINTENANCE_OID)
            answer = answers.pop(0)
            if answer is None:
                return ("timeout", 0, 0, [])
            return (None, 0, 0, [(args[4], answer)])
        return (
            None,
            0,
            0,
            [
                (args[4], rfc1902.Integer(3)),
                (args[5], rfc1902.OctetString(b"\x00")),
                (args[6], rfc1902.OctetString('12mm(0.47")')),
                (args[7], rfc1902.Counter32(standard)),
            ],
        )

    monkeypatch.setattr("app.printer_backends.snmp_helper.get_cmd", fake_get_cmd)
    return asked


@pytest.mark.parametrize(
    ("standard", "answers", "count", "requests"),
    [
        (0, [rfc1902.OctetString(AFTER)], 53, 1),
        (0, [None, rfc1902.OctetString(AFTER)], 53, 2),
        (0, [None, None], 0, 2),
        (0, [rfc1905.noSuchObject], 0, 1),
        (7, [], 7, 0),
    ],
    ids=["stuck-at-0", "one-timeout", "no-answer", "not-a-brother-record", "working-counter"],
)
async def test_preflight_uses_the_brother_count_only_for_a_standard_0(
    monkeypatch: pytest.MonkeyPatch,
    standard: int,
    answers: list[object],
    count: int,
    requests: int,
) -> None:
    asked = _fake(monkeypatch, standard, list(answers))
    status = await query_preflight("192.0.2.10")
    assert status.marker_count == count
    assert status.counter_refused is False
    assert len(asked) == requests
