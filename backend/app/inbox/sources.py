# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Rule sources: what an integration exposes to the rule set (P3 spec 7.1, 7.4).

``extract_properties`` is the only place a payload becomes properties; the receiver and the rule
tester call the same function. Its input is untrusted: it reads strings and a number from known
fields, never evaluates them, and leaves a property out when it cannot be read.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from app.schemas.grocy_label import (
    grocy_label_type,
    grocy_name_field,
    is_grocycode,
)
from app.settings_store.registry import GROCY_LABEL_CONTENT_TYPES, GROCY_LABEL_TYPES

PropertyType = Literal["enum", "text", "number", "bool"]

MAX_PROPERTY_TEXT = 512
"""A name longer than this is cut before a rule sees it (the payload fields are bounded too)."""


@dataclass(frozen=True)
class PropertyDef:
    """One property a rule can test."""

    name: str
    type: PropertyType
    label: str
    choices: tuple[str, ...] = ()
    can_be_blank: bool = False
    """Whether the source can deliver the property as an empty text (a text property only).

    Only then can ``is_not_set`` match; a property the source leaves out when it is blank
    matches no operator when missing (spec 7.3, B35), so the editor must not offer it."""


@dataclass(frozen=True)
class RuleSource:
    """An integration registered with the rule set."""

    key: str
    display_name: str
    properties: tuple[PropertyDef, ...]
    content_types: tuple[str, ...]
    extract_properties: Callable[[Any], dict[str, Any]]
    presets: tuple[Any, ...] = ()

    def property(self, name: str) -> PropertyDef | None:
        return next((p for p in self.properties if p.name == name), None)


def _grocy_properties(document: Any) -> dict[str, Any]:
    """``label_type`` as ``_target_type`` decides it, ``name`` and ``entity_id`` when readable."""
    doc = document if isinstance(document, dict) else {}
    code = doc.get("grocycode")
    readable = isinstance(code, str) and is_grocycode(code)
    label_type = grocy_label_type(code) if readable and isinstance(code, str) else "product"
    props: dict[str, Any] = {"label_type": label_type}
    name = doc.get(grocy_name_field(label_type))
    if isinstance(name, str) and name.strip():
        props["name"] = name.strip()[:MAX_PROPERTY_TEXT]
    if readable and isinstance(code, str):
        props["entity_id"] = int(code.split(":")[2])
    return props


RULE_SOURCES: dict[str, RuleSource] = {
    "grocy": RuleSource(
        key="grocy",
        display_name="Grocy",
        properties=(
            PropertyDef("label_type", "enum", "Label type", GROCY_LABEL_TYPES),
            PropertyDef("name", "text", "Name"),
            PropertyDef("entity_id", "number", "Grocy ID"),
        ),
        content_types=GROCY_LABEL_CONTENT_TYPES,
        extract_properties=_grocy_properties,
    )
}
