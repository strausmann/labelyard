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


import pytest  # noqa: E402


@pytest.mark.parametrize(
    "name",
    [
        "apiTokens",
        "X-Api-Key",
        "client-secret",
        "client_secret",
        "PASSWD",
        "Passwords",
        "user.pwd",
        "pin",
        "APIKey",
        "accessToken",
        "access_token",
        "credentials",
        "private-key",
        "x-signature",
        "SIG",
        "oauth",
        "Authorization",
        "session_id",
        "Cookie",
        "bearer token",
    ],
)
def test_secret_name_variants_are_redacted(name: str) -> None:
    red, paths = redact_payload({name: "value-1", "plain": "ok"})
    assert red[name] == "[redacted]", name
    assert red["plain"] == "ok"
    assert paths == [f"$.{name}"]


@pytest.mark.parametrize(
    "name", ["keyboard", "monkey", "title", "author", "product", "keyword", "passenger", "pinned"]
)
def test_ordinary_names_are_left_alone(name: str) -> None:
    red, paths = redact_payload({name: "value-1"})
    assert red == {name: "value-1"}
    assert paths == []


@pytest.mark.parametrize("label", ["name", "key", "header"])
def test_a_name_value_pair_with_a_secret_name_redacts_the_value(label: str) -> None:
    red, paths = redact_payload({"headers": [{label: "Authorization", "value": "Bearer x"}]})
    assert red["headers"][0] == {label: "Authorization", "value": "[redacted]"}
    assert paths == ["$.headers[0].value"]


def test_a_name_value_pair_with_a_harmless_name_keeps_its_value() -> None:
    red, _ = redact_payload({"name": "Content-Type", "value": "json"})
    assert red == {"name": "Content-Type", "value": "json"}


def test_a_key_shaped_field_name_is_hidden_in_payload_and_paths() -> None:
    red, paths = redact_payload({FAKE_KEY: "x"})
    assert FAKE_KEY not in json.dumps(red)
    assert FAKE_KEY not in json.dumps(paths)
    assert red == {"lh_pat_***": "x"}


@pytest.mark.parametrize(
    "query",
    [
        b"apiTokens=a&x=1",
        b"X-Api-Key=a&x=1",
        b"client-secret=a&x=1",
        b"PASSWD=a&x=1",
        b"%70in=a&x=1",
    ],
)
def test_query_uses_the_same_name_rules(query: bytes) -> None:
    assert redact_query(query) == "x=1"


def test_query_keeps_ordinary_names_and_hides_an_encoded_key_shape() -> None:
    assert redact_query(b"keyboard=us&monkey=1") == "keyboard=us&monkey=1"
    assert "lh_pat_zzz" not in redact_query(b"x=lh%5Fpat%5Fzzzzzzzzzzzz")
