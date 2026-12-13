# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Built-in redaction of the webhook call log (P3 Task 16a, spec 9.3).

Every value below is invented; the key-shaped value is built at runtime from a fake pattern.
"""

from __future__ import annotations

import json

from app.observability.call_redaction import redact_payload, redact_query, redact_target

FAKE_KEY = "lh_pat_" + "q" * 43


def test_secret_named_fields_become_redacted_at_any_depth() -> None:
    body = {
        "token": "t1",
        "Key": "k1",
        "nested": {"api_secret": "s1", "list": [{"signature": "s2"}, {"fine": "ok"}]},
        "user_password": "p1",
        "Authorization": "Bearer abc",
        "cookie": "a=b",
        "oauth": "x",
        "bearer": "y",
        "title": "Oat milk",
    }
    red, paths = redact_payload(body)
    assert red["token"] == red["Key"] == red["user_password"] == "[redacted]"
    assert red["nested"]["api_secret"] == "[redacted]"
    assert red["nested"]["list"][0]["signature"] == "[redacted]"
    assert red["Authorization"] == red["cookie"] == red["oauth"] == red["bearer"] == "[redacted]"
    assert red["nested"]["list"][1] == {"fine": "ok"}
    assert red["title"] == "Oat milk"
    assert "$.token" in paths
    assert "$.nested.list[0].signature" in paths
    assert "$.title" not in paths
    assert "t1" not in json.dumps(red)


def test_key_shaped_values_in_free_text_are_hidden() -> None:
    red, paths = redact_payload({"note": f"sent with {FAKE_KEY} today", "n": 5, "ok": None})
    assert FAKE_KEY not in json.dumps(red)
    assert "lh_pat_***" in red["note"]
    assert red["n"] == 5
    assert paths == ["$.note"]


def test_a_top_level_list_and_a_scalar_pass_through() -> None:
    red, paths = redact_payload([{"token": "t"}, "plain"])
    assert red == [{"token": "[redacted]"}, "plain"]
    assert paths == ["$[0].token"]
    assert redact_payload("x") == ("x", [])


def test_a_pathologically_deep_value_is_cut_not_followed() -> None:
    deep: object = "leaf"
    for _ in range(200):
        deep = {"a": deep}
    red, _paths = redact_payload(deep)
    assert "leaf" not in json.dumps(red)


def test_query_is_stored_without_token_and_key_look_alikes() -> None:
    out = redact_query(b"token=abc&x=1&TOKEN=def&%74oken=ghi&api_key=zzz&y=2")
    assert out == "x=1&y=2"
    assert redact_query(b"") == ""
    assert FAKE_KEY not in redact_query(f"note={FAKE_KEY}".encode())


def test_path_and_query_are_redacted_together() -> None:
    out = redact_target(f"/api/v1/webhook/{FAKE_KEY}/x".encode(), b"token=abc&a=1")
    assert FAKE_KEY not in out
    assert "abc" not in out
    assert out.endswith("?a=1")
