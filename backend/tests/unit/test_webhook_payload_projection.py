# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The allow-list projection of a recorded body and query (P3 Task 16a fix round 2, B50).

Only fields the route's request schema declares are stored; every other key is dropped and only
counted. Everything below is invented data.
"""

from __future__ import annotations

import json

import pytest
from app.api.webhook_call_log import PAYLOAD_CAP_BYTES, UNKEYED_PAYLOAD_CAP_BYTES, _stored_payload
from app.observability.payload_projection import project_payload, project_query
from app.schemas.grocy_label import GrocyLabelPayload
from app.schemas.inbox import InboxAddRequest

LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}
GROCY = {"product": "Oat milk", "grocycode": "grcy:p:12"}


@pytest.mark.parametrize("extra", [{"password": "S"}, {"jwt": "S"}, {"anything": {"a": "S"}}])
def test_an_undeclared_grocy_field_is_never_stored(extra: dict[str, object]) -> None:
    out = project_payload(GrocyLabelPayload, {**GROCY, "details": {"x": 1}, **extra})
    assert out is not None
    payload, dropped = out
    assert payload == GROCY
    assert dropped == 2
    assert "S" not in json.dumps(payload)


def test_an_undeclared_nested_pair_object_is_dropped() -> None:
    body = {
        "items": [
            {
                "layout": LAYOUT,
                "data": {"title": "Jar", "secondary": ["a"]},
                "copies": 2,
            }
        ]
    }
    out = project_payload(InboxAddRequest, body)
    assert out == (body, 0)


def test_open_layout_dict_keeps_only_its_two_keys() -> None:
    body = {"items": [{"layout": {**LAYOUT}, "lookup": {"app": "x", "identifier": "1"}}]}
    out = project_payload(InboxAddRequest, body)
    assert out is not None
    assert out[0]["items"][0]["layout"] == LAYOUT


def test_an_invalid_body_stores_nothing() -> None:
    # extra=forbid on the inbox schema: the invalid body is not stored, not even its valid part
    assert project_payload(InboxAddRequest, {"items": [], "password": "S"}) is None
    assert project_payload(InboxAddRequest, {"items": [{"layout": LAYOUT, "jwt": "S"}]}) is None
    assert project_payload(GrocyLabelPayload, {"product": "x", "grocycode": "nope"}) is None
    assert project_payload(GrocyLabelPayload, ["not", "an", "object"]) is None


def test_a_key_shaped_value_in_a_declared_field_is_still_hidden_by_the_walk() -> None:
    from app.observability.call_redaction import redact_payload

    payload, _ = project_payload(GrocyLabelPayload, {**GROCY, "product": "lh_pat_" + "q" * 43})  # type: ignore[misc]
    red, _paths = redact_payload(payload)
    assert "q" * 43 not in json.dumps(red)


def test_query_keeps_only_allow_listed_names_and_hides_the_token() -> None:
    assert project_query(b"token=X&jwt=Y", frozenset({"token"})) == ("token=[redacted]", 1)
    assert project_query(b"TOKEN=X&a=1", frozenset({"token"})) == ("", 2)
    assert project_query(b"token=X", frozenset()) == ("", 1)
    assert project_query(b"", frozenset({"token"})) == ("", 0)
    assert project_query(b"%74oken=X", frozenset({"token"})) == ("", 1)


def test_payload_caps_apply_to_the_projected_text() -> None:
    big = {"k": "v" * 70_000}
    keyed, truncated, _ = _stored_payload(big, keyed=True)
    assert truncated is True
    assert len(keyed) == PAYLOAD_CAP_BYTES
    anon, truncated, _ = _stored_payload(big, keyed=False)
    assert truncated is True
    assert len(anon) == UNKEYED_PAYLOAD_CAP_BYTES
    small, truncated, _ = _stored_payload({"a": 1}, keyed=False)
    assert (small, truncated) == ({"a": 1}, False)
