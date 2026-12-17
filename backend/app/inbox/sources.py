# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Rule sources: what an integration exposes to the rule set (P3 spec 7.1, 7.4).

``extract_properties`` is the only place a payload becomes properties; the receiver and the rule
tester call the same function. Its input is untrusted: it reads strings and a number from known
fields, never evaluates them, and leaves a property out when it cannot be read.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

from app.schemas.grocy_label import (
    grocy_label_type,
    grocy_name_field,
    is_grocycode,
)
from app.schemas.kept_style import KeptStyle
from app.schemas.print_request import RawLabelData
from app.settings_store.registry import (
    GROCY_LABEL_CONTENT_TYPES,
    GROCY_LABEL_TYPES,
)

if TYPE_CHECKING:
    from app.inbox.rules import ResolvedDecision
    from app.integrations.links import SettingsLike

PropertyType = Literal["enum", "text", "number", "bool"]

MAX_PROPERTY_TEXT = 512
"""A name longer than this is cut before a rule sees it (the payload fields are bounded too)."""

MAX_JOINED_TEXT = 8192
"""The bound of a property that joins a list (Kept's ``tags`` and ``params``). A valid delivery
(20 tags of at most 100 characters, 20 params of at most 200) joins to far less, so a valid
delivery is never cut: a rule that tests the 20th tag sees it, live and in the tester (spec 8.1)."""


@dataclass(frozen=True)
class PropertyDef:
    """One property a rule can test."""

    name: str
    type: PropertyType
    label: str
    choices: tuple[str, ...] = ()
    max_text: int = MAX_PROPERTY_TEXT
    """The longest text of this property a rule sees; longer text is cut, the same for the
    receiver and the rule tester (:func:`declared_properties`)."""
    can_be_blank: bool = False
    """Whether the source can deliver the property as an empty text (a text property only).

    Only then can ``is_not_set`` match; a property the source leaves out when it is blank
    matches no operator when missing (spec 7.3, B35), so the editor must not offer it."""


@dataclass(frozen=True)
class PreviewResult:
    """What a source's ``preview`` hook answers for one sample (the rule tester, 1.9.0 P5a).

    ``label`` is the label the decision would print, ``lines`` its three lines and
    ``content_type`` the type it is drawn with (fitted to the lines); ``blocked`` is the code of
    the refusal a real delivery would get (``web_address_required``), else ``None``.
    """

    label: RawLabelData | None
    lines: tuple[str, str, str] | None
    content_type: str | None
    blocked: str | None


class PreviewHook(Protocol):
    """A source's preview: the sample, the winning decision, the settings and the tape (mm) of the
    printer the decision prints on (``None``: not known)."""

    def __call__(
        self,
        document: Any,
        decision: ResolvedDecision | None,
        store: SettingsLike | None,
        tape_mm: int | None = None,
    ) -> PreviewResult: ...


@dataclass(frozen=True)
class RuleSource:
    """An integration registered with the rule set."""

    key: str
    display_name: str
    properties: tuple[PropertyDef, ...]
    content_types: tuple[str, ...]
    """The generic content types the source's rules may name (a source of layout kind
    ``content_type``); none for a source whose layout is a style."""
    extract_properties: Callable[[Any], dict[str, Any]]
    presets: tuple[Any, ...] = ()
    copies_from_source: bool = False
    """The sender chooses the copies (Kept's print dialog); a decision's ``copies`` is ignored."""
    layout_kind: str = "content_type"
    """The kind of layout the source offers: ``content_type`` (one of ``content_types``) or, for
    Kept, ``kept_style`` (one of ``styles`` and a direction; 1.9.0 P5b, spec 9.4)."""
    styles: tuple[str, ...] = ()
    """The styles of a ``kept_style`` source, in the order the select lists them."""
    preview: PreviewHook | None = None
    """The label a sample would print under the winning decision on the tape of the printer it
    prints on (``None``: not known); ``None`` for a source without."""

    def property(self, name: str) -> PropertyDef | None:
        return next((p for p in self.properties if p.name == name), None)


def declared_properties(source: RuleSource, sample: dict[str, Any]) -> dict[str, Any]:
    """The declared properties of ``sample`` that are a bounded scalar; nothing else survives.

    The one normalisation of rule properties: the receiver and the rule tester both pass what
    ``source.extract_properties`` gave through it, so a rule matches the same way in both.
    """
    kept: dict[str, Any] = {}
    for prop in source.properties:
        value = sample.get(prop.name)
        if isinstance(value, str):
            kept[prop.name] = value[: prop.max_text]
        elif isinstance(value, bool | int) or (isinstance(value, float) and math.isfinite(value)):
            kept[prop.name] = value
    return kept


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


_KEPT_KINDS = ("thing", "container", "place")


def _kept_properties(document: Any) -> dict[str, Any]:
    """The Kept rule properties of a payload (a parsed one, or a dict of an unknown shape).

    Tolerant: a document that is not a valid delivery still gives whatever readable properties it
    has, so the rule tester and the call log never fail on a sample. Nothing is evaluated.
    """
    from pydantic import ValidationError

    from app.integrations.kept.label import properties_of
    from app.schemas.kept_label import KeptLabelPayload

    if isinstance(document, KeptLabelPayload):
        return properties_of(document)
    doc = document if isinstance(document, dict) else {}
    try:
        return properties_of(KeptLabelPayload.model_validate(doc))
    except (ValidationError, ValueError):
        pass
    raw_details = doc.get("details")
    raw_location = doc.get("location")
    details: dict[str, Any] = raw_details if isinstance(raw_details, dict) else {}
    location: dict[str, Any] = raw_location if isinstance(raw_location, dict) else {}
    found: dict[str, Any] = {}
    if doc.get("kind") in _KEPT_KINDS:
        found["kind"] = doc["kind"]
    for name, value in (
        ("type", details.get("type")),
        ("place_kind", details.get("place_kind")),
        ("location", location.get("name")),
    ):
        if isinstance(value, str) and value.strip():
            found[name] = value.strip()[:MAX_PROPERTY_TEXT]
    tags = details.get("tags")
    found["tags"] = (
        ", ".join(t for t in tags if isinstance(t, str))[:MAX_JOINED_TEXT]
        if isinstance(tags, list)
        else ""
    )
    copies = doc.get("copies")
    if isinstance(copies, int) and not isinstance(copies, bool):
        found["copies"] = copies
    params = doc.get("params")
    found["params"] = (
        "; ".join(f"{n}={v}" for n, v in params.items() if isinstance(v, str))[:MAX_JOINED_TEXT]
        if isinstance(params, dict)
        else ""
    )
    return found


def _kept_preview(
    document: Any,
    decision: ResolvedDecision | None,
    store: SettingsLike | None,
    tape_mm: int | None = None,
) -> PreviewResult:
    """The label a Kept payload would print under ``decision``; ``blocked`` when it cannot.

    ``tape_mm`` is the tape of the printer the decision prints on: the variant that prints there
    decides whether the web address is needed (ADR 0090); not known, any tape counts."""
    from pydantic import ValidationError

    from app.integrations.kept.label import (
        apply_kept_layout,
        decision_content_type,
        kept_defaults_of,
        label_defaults_for,
        label_from_payload,
        needs_web_address,
    )
    from app.schemas.content_type import ContentType
    from app.schemas.kept_label import KeptLabelPayload

    try:
        payload = (
            document
            if isinstance(document, KeptLabelPayload)
            else KeptLabelPayload.model_validate(document)
        )
    except (ValidationError, ValueError):
        return PreviewResult(None, None, None, None)
    label, lines = label_from_payload(payload, store=store)
    layout = decision.layout if decision else None
    content_type = decision_content_type(
        layout,
        lines,
        label_defaults_for(store, payload.kind, lines, has_facts=label.kept is not None),
        label.kept,
    )
    facts = (
        apply_kept_layout(label.kept, layout, kept_defaults_of(store, payload.kind))
        if label.kept is not None
        else None
    )
    # Only a print now needs the code: a parked line stores none and builds it when it prints.
    blocked = (
        "web_address_required"
        if decision is not None
        and decision.target == "print_now"
        and needs_web_address(ContentType(content_type), facts, tape_mm)
        and label.qr_payload is None
        else None
    )
    return PreviewResult(label, lines, content_type, blocked)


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
    ),
    "kept": RuleSource(
        key="kept",
        display_name="Kept",
        properties=(
            PropertyDef("kind", "enum", "Kind", _KEPT_KINDS),
            PropertyDef("type", "text", "Type"),
            PropertyDef("place_kind", "text", "Place kind"),
            PropertyDef("location", "text", "Location"),
            PropertyDef("tags", "text", "Tags", can_be_blank=True, max_text=MAX_JOINED_TEXT),
            PropertyDef("copies", "number", "Copies"),
            PropertyDef("params", "text", "Params", can_be_blank=True, max_text=MAX_JOINED_TEXT),
        ),
        content_types=(),
        layout_kind="kept_style",
        styles=tuple(style.value for style in KeptStyle),
        extract_properties=_kept_properties,
        copies_from_source=True,
        preview=_kept_preview,
    ),
}
