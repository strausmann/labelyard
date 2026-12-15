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
