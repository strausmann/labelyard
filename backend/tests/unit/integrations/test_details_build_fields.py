# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The pure details field builder: empty values dropped, person rows masked by flag."""

from __future__ import annotations

from app.integrations.details import RawField, build_fields

_CANARY = "Zed Canary"


def _rows() -> list[RawField]:
    return [
        RawField(key="tag", label="Asset tag", value="A-1", kind="text"),
        RawField(key="assigned_to", label="Owner", value=_CANARY, kind="text", person=True),
        RawField(key="serial", label="Serial", value="SN-9", kind="text"),
    ]


def test_empty_values_are_dropped() -> None:
    rows = [
        RawField(key="a", label="A", value="x", kind="text"),
        RawField(key="b", label="B", value=None, kind="text"),
        RawField(key="c", label="C", value="", kind="text"),
        RawField(key="d", label="D", value="   ", kind="text"),
    ]
    facts, restricted = build_fields(rows, show_person=True)
    assert [f.key for f in facts] == ["a"]
    assert restricted == []


def test_person_row_masked_when_show_person_false() -> None:
    facts, restricted = build_fields(_rows(), show_person=False)
    by_key = {f.key: f for f in facts}
    assert by_key["assigned_to"].value is None
    assert by_key["assigned_to"].person is True
    assert restricted == ["assigned_to"]
    assert _CANARY not in repr(facts)


def test_person_row_kept_when_show_person_true() -> None:
    facts, restricted = build_fields(_rows(), show_person=True)
    by_key = {f.key: f for f in facts}
    assert by_key["assigned_to"].value == _CANARY
    assert restricted == []


def test_order_is_preserved() -> None:
    facts, _ = build_fields(_rows(), show_person=False)
    assert [f.key for f in facts] == ["tag", "assigned_to", "serial"]


def test_non_person_rows_never_masked() -> None:
    # A non-person row labelled like a person field must stay visible: the flag decides.
    rows = [RawField(key="assigned_to", label="Assigned to", value="Rack 4", kind="text")]
    facts, restricted = build_fields(rows, show_person=False)
    assert facts[0].value == "Rack 4"
    assert restricted == []


def test_empty_person_row_is_dropped_and_not_restricted() -> None:
    rows = [
        RawField(key="p1", label="Owner", value=None, kind="text", person=True),
        RawField(key="p2", label="Owner", value="  ", kind="text", person=True),
    ]
    facts, restricted = build_fields(rows, show_person=False)
    assert facts == []
    assert restricted == []


def test_masked_person_row_clears_currency() -> None:
    rows = [
        RawField(key="p", label="Owner", value="12.00", kind="money", currency="EUR", person=True)
    ]
    facts, _ = build_fields(rows, show_person=False)
    assert facts[0].value is None
    assert facts[0].currency is None


def test_two_person_rows_are_both_restricted_in_input_order() -> None:
    rows = [
        RawField(key="b", label="B", value="x", kind="text", person=True),
        RawField(key="n", label="N", value="y", kind="text"),
        RawField(key="a", label="A", value="z", kind="text", person=True),
    ]
    _, restricted = build_fields(rows, show_person=False)
    assert restricted == ["b", "a"]
