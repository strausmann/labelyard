# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Allow-list projection of a recorded webhook body and query (P3 spec 9.3, builder's call B50).

"Anonymise by construction, not by filter": the stored payload of a call is the part of its body
that the route's request schema *declares*, walked recursively along the schema. Any other key is
dropped and only counted (a number, never a name), so a secret under a name nobody thought of
(``jwt``, ``client_assertion``, a header pair in an undeclared object) cannot be stored: it has
no place to go. A body that does not parse or does not validate against the schema stores no
payload at all.

An open ``dict`` field is declared only by an explicit key list (:data:`OPEN_DICT_KEYS`); the
inbox line's ``layout`` holds exactly ``kind`` and ``content_type``. Scalar values are kept as
sent; :mod:`app.observability.call_redaction` still runs over the result.

The query is projected the same way: only parameter names a route lists are stored, the token
parameter always as ``[redacted]``, everything else dropped and counted.
"""

from __future__ import annotations

import types
from collections.abc import Mapping
from typing import Any, Final, Union, get_args, get_origin
from urllib.parse import unquote

from pydantic import BaseModel

from app.observability.call_redaction import REDACTED, is_secret_name
from app.observability.redact_query import hide_key_shapes

OPEN_DICT_KEYS: Final[Mapping[str, frozenset[str]]] = {
    "layout": frozenset({"kind", "content_type"}),
}
_SEQUENCES: Final = (list, tuple, set, frozenset)
_SCALARS: Final = (str, int, float, bool, type(None))


class _Count:
    def __init__(self) -> None:
        self.dropped = 0


def _members(annotation: Any) -> list[Any]:
    """The non-None members of an optional or union annotation."""
    if get_origin(annotation) in (Union, types.UnionType):
        return [a for a in get_args(annotation) if a is not type(None)]
    return [annotation]


def _is_model(annotation: Any) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, BaseModel)


def _project(value: Any, annotation: Any, field: str, count: _Count) -> Any:
    members = _members(annotation)
    models = [m for m in members if _is_model(m)]
    if models:
        return _project_model(value, models, count)
    member = members[0] if members else Any
    origin = get_origin(member) or member
    if origin in _SEQUENCES:
        if not isinstance(value, list):
            count.dropped += 1
            return None
        args = get_args(member)
        inner = args[0] if args else Any
        return [_project(item, inner, field, count) for item in value]
    if origin is dict:
        return _project_open_dict(value, field, count)
    if isinstance(value, _SCALARS):
        return value
    count.dropped += 1  # a structure where the schema declares a scalar
    return None


def _project_open_dict(value: Any, field: str, count: _Count) -> Any:
    allowed = OPEN_DICT_KEYS.get(field, frozenset())
    if not isinstance(value, dict):
        count.dropped += 1
        return None
    out: dict[str, Any] = {}
    for name, child in value.items():
        if name in allowed and isinstance(child, _SCALARS):
            out[name] = child
        else:
            count.dropped += 1
    return out


def _project_model(value: Any, models: list[Any], count: _Count) -> Any:
    if not isinstance(value, dict):
        count.dropped += 1
        return None
    declared: dict[str, Any] = {}
    for model in models:
        for name, info in model.model_fields.items():
            declared.setdefault(name, info.annotation)
            if info.alias:
                declared.setdefault(info.alias, info.annotation)
    out: dict[str, Any] = {}
    for name, child in value.items():
        if name in declared:
            out[name] = _project(child, declared[name], name, count)
        else:
            count.dropped += 1
    return out


def project_payload(model: type[BaseModel], document: object) -> tuple[Any, int] | None:
    """``(projected body, number of dropped keys)``; ``None`` when the body is not valid."""
    try:
        model.model_validate(document)
    except Exception:  # a body the route would refuse stores nothing, whatever the reason
        return None
    count = _Count()
    return _project(document, model, "", count), count.dropped


def project_query(raw_query: bytes, allowed: frozenset[str]) -> tuple[str, int]:
    """``(stored query, dropped parameters)``; only literal allow-listed names are kept."""
    kept: list[str] = []
    dropped = 0
    for part in _split(raw_query):
        name, sep, value = part.partition(b"=")
        literal = name.decode("latin-1")
        if literal not in allowed:
            dropped += 1
            continue
        text = (
            REDACTED
            if is_secret_name(literal)
            else hide_key_shapes(unquote(value.decode("latin-1")))
        )
        kept.append(f"{literal}={text}" if sep else literal)
    return "&".join(kept), dropped


def _split(raw_query: bytes) -> list[bytes]:
    return [p for p in raw_query.replace(b";", b"&").split(b"&") if p]
