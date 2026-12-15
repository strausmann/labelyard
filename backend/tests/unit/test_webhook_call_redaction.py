# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Built-in redaction of the webhook call log (P3 Task 16a, spec 9.3).

Every value below is invented; the key-shaped value is built at runtime from a fake pattern.
"""

from __future__ import annotations

import json
from typing import Any

from app.observability.call_redaction import redact_payload


def _redact(obj: object) -> tuple[Any, list[str]]:
    """``redact_payload`` with the redacted JSON tree typed ``Any``, so the tests can index it."""
    return redact_payload(obj)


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
    red, paths = _redact(body)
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
    red, paths = _redact({"note": f"sent with {FAKE_KEY} today", "n": 5, "ok": None})
    assert FAKE_KEY not in json.dumps(red)
    assert "lh_pat_***" in red["note"]
    assert red["n"] == 5
    assert paths == ["$.note"]


def test_a_top_level_list_and_a_scalar_pass_through() -> None:
    red, paths = _redact([{"token": "t"}, "plain"])
    assert red == [{"token": "[redacted]"}, "plain"]
    assert paths == ["$[0].token"]
    assert redact_payload("x") == ("x", [])


def test_a_pathologically_deep_value_is_cut_not_followed() -> None:
    deep: object = "leaf"
    for _ in range(200):
        deep = {"a": deep}
    red, _paths = _redact(deep)
    assert "leaf" not in json.dumps(red)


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
    red, paths = _redact({name: "value-1", "plain": "ok"})
    assert red[name] == "[redacted]", name
    assert red["plain"] == "ok"
    assert paths == [f"$.{name}"]


@pytest.mark.parametrize(
    "name", ["keyboard", "monkey", "title", "author", "product", "keyword", "passenger", "pinned"]
)
def test_ordinary_names_are_left_alone(name: str) -> None:
    red, paths = _redact({name: "value-1"})
    assert red == {name: "value-1"}
    assert paths == []


@pytest.mark.parametrize("label", ["name", "key", "header"])
def test_a_name_value_pair_with_a_secret_name_redacts_the_value(label: str) -> None:
    red, paths = _redact({"headers": [{label: "Authorization", "value": "Bearer x"}]})
    assert red["headers"][0]["value"] == "[redacted]"
    # the label stays readable unless the name rule itself hides it (a field called "key")
    assert red["headers"][0][label] in ("Authorization", "[redacted]")
    assert "$.headers[0].value" in paths


def test_a_name_value_pair_with_a_harmless_name_keeps_its_value() -> None:
    red, _ = _redact({"name": "Content-Type", "value": "json"})
    assert red == {"name": "Content-Type", "value": "json"}


def test_a_key_shaped_field_name_is_hidden_in_payload_and_paths() -> None:
    red, paths = _redact({FAKE_KEY: "x"})
    assert FAKE_KEY not in json.dumps(red)
    assert FAKE_KEY not in json.dumps(paths)
    assert red == {"lh_pat_***": "x"}


@pytest.mark.parametrize(
    "name",
    [
        "jwt",
        "id_jwt",
        "otp",
        "totp",
        "totp_code",
        "passphrase",
        "passcode",
        "pass",
        "pw",
        "client_assertion",
        "clientAssertion",
        "mykey",
        "apikey",
        "x-auth",
        "xbearer",
        "bearerauth",
        "stripekey",
        "githubtoken",
        "dbpass",
        "dbpassword",
        "AUTH",
    ],
)
def test_the_wide_suffix_fallback_and_the_added_words_redact(name: str) -> None:
    red, paths = _redact({name: "value-1"})
    assert red == {name: "[redacted]"}, name
    assert paths == [f"$.{name}"]


@pytest.mark.parametrize(
    "name",
    [
        "keyboard",
        "monkey",
        "turkey",
        "hockey",
        "donkey",
        "author",
        "passenger",
        "bypass",
        "compass",
    ],
)
def test_the_false_positive_allow_list_stays_readable(name: str) -> None:
    red, paths = _redact({name: "value-1"})
    assert red == {name: "value-1"}
    assert paths == []


@pytest.mark.parametrize(
    "pair",
    [
        {"field": "Authorization", "val": "x"},
        {"id": "api_key", "v": "x"},
        {"k": "token", "content": "x"},
        {"Name": "Cookie", "Value": "x"},
        {"header": "X-Api-Key", "value": "x"},
    ],
)
def test_pair_objects_with_other_labels_and_value_fields_redact_the_value(
    pair: dict[str, str],
) -> None:
    red, _ = _redact({"entry": pair})
    value_field = next(k for k in pair if k.lower() in {"val", "v", "content", "value"})
    assert red["entry"][value_field] == "[redacted]"


def test_array_pairs_redact_the_second_element() -> None:
    red, paths = _redact({"headers": [["Authorization", "x"], ["Accept", "json"]]})
    assert red["headers"] == [["Authorization", "[redacted]"], ["Accept", "json"]]
    assert paths == ["$.headers[0][1]"]


def test_pair_mode_never_weakens_name_redaction() -> None:
    red, _ = _redact(
        {"name": "Accept", "value": "json", "password": "S", "apikey": "S", "jwt": "S"}
    )
    assert red["password"] == red["apikey"] == red["jwt"] == "[redacted]"
    assert red["value"] == "json"  # a harmless pair keeps its value
    red, _ = _redact({"name": "Authorization", "value": "x", "password": "S", "jwt": "S"})
    assert red["value"] == red["password"] == red["jwt"] == "[redacted]"
