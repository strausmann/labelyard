# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Defence-in-depth redaction of the webhook call log (P3 spec 9.3, ADR 0059, B50).

The first line of defence is the allow-list projection (:mod:`app.observability
.payload_projection`): only fields a route's request schema declares are ever stored. What is
left is walked here as a second line, so a secret that sits in a *declared* field's name or
value is still hidden:

- A field name is *secret-named* (:func:`is_secret_name`) when one of its words (split on
  camelCase and any separator; a trailing plural ``s`` ignored) is a secret word (``key``,
  ``pin``, ``jwt``, ``otp`` ...), or when the whole normalised name ends with a secret suffix
  (``mykey``, ``stripekey``, ``dbpass``, ``xbearer``). A short explicit list of ordinary words
  that merely end like one (``monkey``, ``bypass``) is exempt. Its value becomes
  ``"[redacted]"``, whatever it is.
- A name/value pair (``{"name": "Authorization", "value": "x"}``, ``{"k": ..., "val": ...}`` or
  ``["Authorization", "x"]``) hides its value when the label is secret-named. Pair mode only
  *adds* redaction; it never replaces the name rule.
- A string value, and a field name, in the shape of a hub API key becomes ``lh_pat_***``
  (:func:`hide_key_shapes`).
"""

from __future__ import annotations

import re
from typing import Any, Final

from app.observability.redact_query import hide_key_shapes

REDACTED: Final = "[redacted]"
_SECRET_WORDS: Final = frozenset(
    {
        "token",
        "secret",
        "password",
        "passwd",
        "passphrase",
        "passcode",
        "pass",
        "pwd",
        "pw",
        "pin",
        "key",
        "apikey",
        "credential",
        "private",
        "sig",
        "signature",
        "auth",
        "oauth",
        "authorization",
        "bearer",
        "session",
        "sessionid",
        "cookie",
        "jwt",
        "otp",
        "totp",
        "assertion",
    }
)
# A normalised name that *ends with* one of these is secret-named (``mykey``, ``dbpass``).
# Short, ambiguous words (``pin``, ``pw``, ``sig``, ``private``, ``session``) are words only.
_SECRET_SUFFIXES: Final = (
    "token",
    "secret",
    "password",
    "passwd",
    "passphrase",
    "passcode",
    "pass",
    "pwd",
    "key",
    "credential",
    "signature",
    "auth",
    "bearer",
    "cookie",
    "authorization",
    "jwt",
    "otp",
    "assertion",
    "sessionid",
)
# Ordinary words that end like a secret suffix (normalised: lower case, no separators, no
# trailing ``s``). Exact matches only.
_NOT_SECRET: Final = frozenset(
    {
        "monkey",
        "turkey",
        "hockey",
        "jockey",
        "donkey",
        "whiskey",
        "keyboard",
        "author",
        "passenger",
        "bypass",
        "compass",
        "trespass",
        "surpass",
        "encompass",
        "overpass",
        "underpass",
        "hotp",
    }
)
_LABEL_FIELDS: Final = frozenset({"name", "key", "header", "field", "id", "k"})
_VALUE_FIELDS: Final = frozenset({"value", "val", "v", "content"})
MAX_DEPTH: Final = 32
_TOO_DEEP: Final = "[too deep]"
_CAMEL: Final = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_NOT_ALNUM: Final = re.compile(r"[^A-Za-z0-9]+")


def _singular(word: str) -> str:
    return word[:-1] if word.endswith("s") and not word.endswith("ss") and len(word) > 3 else word


def is_secret_name(name: str) -> bool:
    """True when ``name`` looks like the name of a secret field (see the module docstring)."""
    words = [w.lower() for w in _NOT_ALNUM.split(_CAMEL.sub(" ", name)) if w]
    joined = _singular("".join(words))
    if joined in _NOT_SECRET:
        return False
    if any(w in _SECRET_WORDS or _singular(w) in _SECRET_WORDS for w in words):
        return True
    return joined.endswith(_SECRET_SUFFIXES)


def redact_payload(obj: object) -> tuple[object, list[str]]:
    """The redacted copy of a parsed JSON value and the paths it replaced (``$.a.b[0]``)."""
    paths: list[str] = []
    return _walk(obj, "$", 0, paths), paths


def _pair_secret(value: dict[Any, Any]) -> bool:
    """A name/value pair whose label (any label field) is secret-named."""
    return any(
        isinstance(name, str)
        and name.lower() in _LABEL_FIELDS
        and isinstance(child, str)
        and is_secret_name(child)
        for name, child in value.items()
    )


def _walk(value: Any, path: str, depth: int, paths: list[str]) -> Any:
    if depth > MAX_DEPTH:
        paths.append(path)
        return _TOO_DEEP
    if isinstance(value, dict):
        in_secret_pair = _pair_secret(value)
        out: dict[str, Any] = {}
        for name, child in value.items():
            shown = hide_key_shapes(name) if isinstance(name, str) else name
            child_path = f"{path}.{shown}"
            is_name = isinstance(name, str) and is_secret_name(name)
            is_pair_value = (
                in_secret_pair and isinstance(name, str) and name.lower() in _VALUE_FIELDS
            )
            if is_name or is_pair_value:
                paths.append(child_path)
                out[shown] = REDACTED
            else:
                if shown != name:
                    paths.append(child_path)
                out[shown] = _walk(child, child_path, depth + 1, paths)
        return out
    if isinstance(value, list):
        out_list = [_walk(child, f"{path}[{i}]", depth + 1, paths) for i, child in enumerate(value)]
        # an array pair: ["Authorization", "x"]
        if (
            len(value) == 2
            and isinstance(value[0], str)
            and isinstance(value[1], str)
            and is_secret_name(value[0])
        ):
            paths.append(f"{path}[1]")
            out_list[1] = REDACTED
        return out_list
    if isinstance(value, str):
        hidden = hide_key_shapes(value)
        if hidden != value:
            paths.append(path)
        return hidden
    return value
