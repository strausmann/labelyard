# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept rule source: its seven properties, tolerant extraction and the preview hook
(1.9.0 P5a, #489, spec 8.5). Every name and code is invented."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import pytest
from app.inbox.execute import choose
from app.inbox.kept_execute import binding_of
from app.inbox.rules import (
    Condition,
    Decision,
    PrintOutcome,
    ResolvedDecision,
    Rule,
    RuleSet,
    preset_default,
)
from app.inbox.sources import RULE_SOURCES, PreviewResult
from app.integrations.kept import once
from app.schemas.kept_label import KeptLabelPayload

from tests.helpers.kept_sender import delivery_body

_KEPT = RULE_SOURCES["kept"]
WEB = "https://kept.example.invalid"


class _Store:
    def __init__(self, **values: Any) -> None:
        self._values = values

    def get(self, key: str) -> Any:
        from app.settings_store.registry import SETTINGS

        return self._values.get(key, SETTINGS[key].default if key in SETTINGS else None)


def _delivery(kind: str = "thing", **over: Any) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(delivery_body(kind, test=False))
    document.update(over)
    return document


def test_properties_of_each_kind() -> None:
    thing = _KEPT.extract_properties(_delivery("thing"))
    assert thing == {
        "kind": "thing",
        "type": "Power tool",
        "location": "Home",
        "tags": "tools",
        "copies": 1,
        "params": "",
    }
    place = _KEPT.extract_properties(
        _delivery("place", details={"place_kind": "shelf"}, params={"printer": "garage"}, copies=4)
    )
    assert place == {
        "kind": "place",
        "place_kind": "shelf",
        "location": "Home",
        "tags": "",
        "copies": 4,
        "params": "printer=garage",
    }
    box = _KEPT.extract_properties(
        _delivery("container", details={"type": "Box", "tags": ["a", "b"]})
    )
    assert box["kind"] == "container" and box["type"] == "Box" and box["tags"] == "a, b"


def test_a_parsed_payload_gives_the_same_properties_as_its_dict() -> None:
    document = _delivery("thing")
    assert _KEPT.extract_properties(KeptLabelPayload.model_validate(document)) == (
        _KEPT.extract_properties(document)
    )


def test_extraction_is_tolerant_of_a_document_that_is_no_delivery() -> None:
    assert _KEPT.extract_properties("not a mapping") == {"tags": "", "params": ""}
    partial = _KEPT.extract_properties(
        {"kind": "place", "name": 5, "details": {"type": " Shelf "}, "copies": True, "params": []}
    )
    assert partial == {"kind": "place", "type": "Shelf", "tags": "", "params": ""}


def _rule(*conditions: Condition) -> RuleSet:
    rule = Rule(
        id=uuid4(),
        position=0,
        conditions=list(conditions),
        outcome=PrintOutcome(decisions=[Decision(target="inbox")]),
    )
    return RuleSet("kept", 0, preset_default(_KEPT), [rule])


def test_missing_property_never_matches() -> None:
    # a place has no ``type``: no operator on it matches, not even a negation
    place = _KEPT.extract_properties(_delivery("place", details={"place_kind": "shelf"}))
    for op, value in (("is", "Power tool"), ("is_not", "Power tool"), ("is_not_set", None)):
        assert choose(_rule(Condition(property="type", op=op, value=value)), place) is None
    # ``tags`` and ``params`` are always there, as "" when empty: ``is_not_set`` matches them
    assert choose(_rule(Condition(property="tags", op="is_not_set")), place) is not None
    assert choose(_rule(Condition(property="params", op="contains", value="x")), place) is None


def test_kept_source_offers_styles_not_content_types_and_no_presets() -> None:
    """P5b: the Kept rules name a style and a direction, the generic types are gone."""
    assert _KEPT.content_types == ()
    assert _KEPT.layout_kind == "kept_style"
    assert _KEPT.styles == ("kept", "name_first", "headline", "kind_bar", "tower", "classic")
    assert _KEPT.presets == ()
    assert preset_default(_KEPT).layout is None  # the kind's own style and direction
    assert [p.name for p in _KEPT.properties] == [
        "kind",
        "type",
        "place_kind",
        "location",
        "tags",
        "copies",
        "params",
    ]
    assert _KEPT.copies_from_source is True
    assert RULE_SOURCES["grocy"].copies_from_source is False


def _decision(content_type: str) -> ResolvedDecision:
    return ResolvedDecision(
        target="print_now",
        printer="tape-1",
        sheet_type=None,
        layout={"kind": "content_type", "content_type": content_type},
        cut="printer_default",
        copies=1,
    )


def test_the_preview_builds_the_label_and_fits_the_content_type() -> None:
    assert _KEPT.preview is not None
    document = _delivery("container", details={"tags": []}, name="Plain box")
    result = _KEPT.preview(
        document, _decision("qr_three_lines"), _Store(**{"integrations.kept.web_url": WEB})
    )
    assert isinstance(result, PreviewResult)
    assert result.content_type == "qr_two_lines"  # the container has two lines
    assert result.label is not None and result.label.qr_payload == f"{WEB}/l/K7D2QX"
    assert result.lines is not None and result.lines[0] == "Plain box"
    assert result.blocked is None


def test_the_preview_is_blocked_without_a_web_address_when_the_layout_draws_a_code() -> None:
    assert _KEPT.preview is not None
    document = _delivery("thing")
    blocked = _KEPT.preview(document, _decision("qr_three_lines"), _Store())
    assert blocked.blocked == "web_address_required"
    assert blocked.label is not None and blocked.label.qr_payload is None


def test_the_preview_of_something_that_is_no_delivery_is_empty() -> None:
    assert _KEPT.preview is not None
    assert _KEPT.preview("nonsense", None, _Store()) == PreviewResult(None, None, None, None)


def test_the_binding_follows_location_kind_and_target_not_the_name() -> None:
    def binding(**over: Any) -> str:
        raw = json.dumps(_delivery(**over)).encode()
        return binding_of(raw, KeptLabelPayload.model_validate(json.loads(raw)))

    base = binding()
    assert binding(name="Renamed drill") == base  # a rename keeps the delivery
    assert binding(id="0190f3a2-5b7c-7d10-9e21-000000000099") != base  # another target
    assert binding(kind="container") != base  # another kind
    assert binding(location={"id": "0190f3a2-0000-7000-8000-000000000002", "name": "Home"}) != base
    expected = once.delivery_binding(
        "0190f3a2-0000-7000-8000-000000000001", "thing", "0190f3a2-5b7c-7d10-9e21-3c4d5e6f7a8b"
    )
    assert base == expected


def test_a_body_without_ids_binds_to_the_short_code() -> None:
    document = _delivery()
    del document["id"]
    del document["location"]
    raw = json.dumps(document).encode()
    payload = KeptLabelPayload.model_validate(document)
    assert binding_of(raw, payload) == once.delivery_binding("", "thing", "K7D2QX")
    assert binding_of(b"not json", payload) == once.delivery_binding("", "thing", "K7D2QX")


def test_expected_units_round_trip() -> None:
    expected = once.ExpectedUnits(park=True, print_copies=(3, 1), fingerprint="0123456789abcdef")
    version, decoded = once.ExpectedUnits.decode(expected.encode("12"))
    assert (version, decoded) == ("12", expected)
    assert decoded.units() == ["park", "print:0:0", "print:0:1", "print:0:2", "print:1:0"]


def test_the_preview_follows_the_kinds_own_style_without_a_decision_layout() -> None:
    assert _KEPT.preview is not None
    store = _Store(
        **{
            "integrations.kept.web_url": WEB,
            "integrations.kept.label.thing.classic_content_type": "qr_two_lines",
        }
    )
    decision = ResolvedDecision("print_now", "tape-1", None, None, "printer_default", 1)
    result = _KEPT.preview(_delivery("thing"), decision, store)
    # A delivery has facts: the kind's own style draws the Kept label (P5b), as the executor does.
    assert result.content_type == "kept_label"


def test_a_parked_decision_is_never_blocked_by_a_missing_web_address() -> None:
    assert _KEPT.preview is not None
    parked = ResolvedDecision(
        "inbox", None, None, {"kind": "content_type", "content_type": "qr_three_lines"}, "x", 1
    )
    assert _KEPT.preview(_delivery("thing"), parked, _Store()).blocked is None


def test_the_preview_and_the_tester_block_by_the_printers_tape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Kept label asks the variant of the printer's tape (ADR 0090): 9 and 6 mm tape carry the
    bare code and are not blocked without a web address, 12 mm and wider are; no tape known means
    any tape, which blocks."""
    assert _KEPT.preview is not None
    monkeypatch.setattr(
        "app.integrations.kept.label.decision_content_type", lambda *_a: "kept_label"
    )
    decision = ResolvedDecision("print_now", "tape-1", None, None, "printer_default", 1)
    blocked = {
        tape: _KEPT.preview(_delivery("thing"), decision, _Store(), tape).blocked
        for tape in (4, 6, 9, 12, 24, 62, None)
    }
    assert blocked == {
        4: None,
        6: None,
        9: None,
        12: "web_address_required",
        24: "web_address_required",
        62: "web_address_required",
        None: "web_address_required",
    }
    with_web = _KEPT.preview(
        _delivery("thing"), decision, _Store(**{"integrations.kept.web_url": WEB}), 24
    )
    assert with_web.blocked is None
