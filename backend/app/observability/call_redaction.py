# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Built-in redaction of the webhook call log (P3 spec 9.3, ADR 0059).

The redaction is part of building a stored record, not a filter applied afterwards: what the
functions here return is the only form of a request body, query or path that is ever written.

- A field is *secret-named* when its lower-cased name equals or ends with ``token``, ``key``,
  ``secret``, ``signature``, ``password``, ``authorization``, ``auth``, ``bearer`` or
  ``cookie``. Its value becomes ``"[redacted]"``, whatever it is (a string, a number or a
  whole sub-tree). The match is deliberately wide (``monkey`` matches): a call log that hides
  one field too many costs a line of debugging, one too few costs a credential.
- A string value in the shape of a hub API key becomes ``lh_pat_***``, with the helper the
  access log and uvicorn's log filter already use (:func:`hide_key_shapes`).
- The query string is stored without any parameter whose (twice percent-decoded) name is
  secret-named, which covers ``token=`` and its look-alikes (``TOKEN=``, ``%74oken=``).
"""

from __future__ import annotations

import re
from typing import Any, Final
from urllib.parse import unquote

from app.observability.redact_query import hide_key_shapes

REDACTED: Final = "[redacted]"
# A name is split into words (camelCase boundaries and any non-alphanumeric separator, so
# ``apiTokens``, ``X-Api-Key`` and ``client_secret`` all give their parts); a trailing plural
# ``s`` is ignored. A word is secret when it *is* one of the short words, or *ends with* one of
# the long compound words (``accesstoken``, ``APIKey``). ``keyboard`` and ``monkey`` are single
# words that are neither, so they stay readable.
_SECRET_WORDS: Final = frozenset(
    {
        "token",
        "secret",
        "password",
        "passwd",
        "pwd",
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
    }
)
_SECRET_SUFFIXES: Final = (
    "token",
    "secret",
    "password",
    "passwd",
    "credential",
    "signature",
    "cookie",
    "authorization",
    "apikey",
    "sessionid",
)
MAX_DEPTH: Final = 32
_TOO_DEEP: Final = "[too deep]"
_QUERY_SPLIT: Final = re.compile(rb"[&;]")
_CAMEL: Final = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_NOT_ALNUM: Final = re.compile(r"[^A-Za-z0-9]+")
_LABEL_FIELDS: Final = ("name", "key", "header")


def is_secret_name(name: str) -> bool:
    """True when a word of ``name`` is secret-named (see the module docstring)."""
    for word in _NOT_ALNUM.split(_CAMEL.sub(" ", name)):
        word = word.lower()
        if not word:
            continue
        forms = (word, word[:-1]) if word.endswith("s") and len(word) > 3 else (word,)
        for form in forms:
            if form in _SECRET_WORDS or form.endswith(_SECRET_SUFFIXES):
                return True
    return False


def redact_payload(obj: object) -> tuple[object, list[str]]:
    """The redacted copy of a parsed JSON value and the paths it replaced (``$.a.b[0]``)."""
    paths: list[str] = []
    return _walk(obj, "$", 0, paths), paths


def _walk(value: Any, path: str, depth: int, paths: list[str]) -> Any:
    if depth > MAX_DEPTH:
        paths.append(path)
        return _TOO_DEEP
    if isinstance(value, dict):
        # A name/value pair (``{"name": "Authorization", "value": "x"}``): the value is secret
        # when the label names a secret; the label itself stays readable.
        pair_label = next(
            (
                f
                for f in _LABEL_FIELDS
                if isinstance(value.get(f), str) and is_secret_name(value[f]) and "value" in value
            ),
            None,
        )
        out: dict[str, Any] = {}
        for name, child in value.items():
            shown = hide_key_shapes(name) if isinstance(name, str) else name
            child_path = f"{path}.{shown}"
            if pair_label is not None:
                secret = name == "value"
            else:
                secret = isinstance(name, str) and is_secret_name(name)
            if secret:
                paths.append(child_path)
                out[shown] = REDACTED
            else:
                if shown != name:
                    paths.append(child_path)
                out[shown] = _walk(child, child_path, depth + 1, paths)
        return out
    if isinstance(value, list):
        return [_walk(child, f"{path}[{i}]", depth + 1, paths) for i, child in enumerate(value)]
    if isinstance(value, str):
        hidden = hide_key_shapes(value)
        if hidden != value:
            paths.append(path)
        return hidden
    return value


def _decoded_name(raw: bytes) -> str:
    name = raw.decode("latin-1")
    for _ in range(2):  # once or twice percent-encoded
        name = unquote(name)
    return name


def redact_query(raw_query: bytes) -> str:
    """The query without its secret-named parameters, key shapes in the rest hidden."""
    kept: list[str] = []
    for part in _QUERY_SPLIT.split(raw_query):
        if not part:
            continue
        name, _sep, _value = part.partition(b"=")
        if is_secret_name(_decoded_name(name)):
            continue
        text = part.decode("latin-1")
        decoded = _decoded_name(part)  # the value may be percent-encoded too
        hidden = hide_key_shapes(decoded)
        kept.append(hidden if hidden != decoded else hide_key_shapes(text))
    return "&".join(kept)


def redact_target(raw_path: bytes, raw_query: bytes) -> str:
    """``path`` or ``path?query``: key shapes hidden in the path, secrets out of the query."""
    target = hide_key_shapes(raw_path.decode("latin-1"))
    query = redact_query(raw_query)
    return f"{target}?{query}" if query else target
