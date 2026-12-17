# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tagged layout references of inbox lines and the cut value (P3 spec 7.1, D21).

A layout is stored as ``{"kind": "content_type", "content_type": "qr_two_lines"}`` so that
P6's catalogue kind fits without a migration. P3 registers ``content_type``; 1.9.0 P5b adds the
Kept kind ``kept_style`` (:data:`KEPT_STYLE_KIND`): a style and a direction, validated by its own
function, registered like any other kind.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.settings_store.registry import KEPT_LABEL_CONTENT_TYPES, KEPT_LABEL_PRESETS


class InboxApiError(Exception):
    """A domain error with an HTTP status and a stable error code."""

    status: int = 400
    error_code: str = "inbox_error"
    message: str = "Inbox request failed."

    def __init__(self, message: str | None = None) -> None:
        self.message = message if message is not None else type(self).message
        self.detail: dict[str, Any] | None = None
        """Machine-readable context for the answer's ``error_detail``; never caller input."""
        super().__init__(self.message)


class LayoutKindNotSupportedError(InboxApiError):
    status = 422
    error_code = "layout_kind_not_supported"
    message = "This layout kind is not supported."


class InvalidLayoutError(InboxApiError):
    status = 422
    error_code = "invalid_request"
    message = "The layout is not valid."


class CutNotSupportedError(InboxApiError):
    status = 422
    error_code = "cut_not_supported"
    message = "Only the printer default cut is supported."


@dataclass(frozen=True)
class LayoutKind:
    """One registered layout kind: its name and the function that normalises its value."""

    name: str
    validate: Callable[[Mapping[str, Any]], dict[str, Any]]
    content_type: type[StrEnum] | None = None
    """The enum a ``content_type`` layout's value must come from (that kind only)."""


KEPT_STYLE_KIND = "kept_style"
"""The layout of a Kept item: a style and a direction (1.9.0 P5b, spec 9.4)."""
_KEPT_ORIENTATIONS: tuple[str, ...] = ("auto", "across", "along")

CUT_VALUES: tuple[str, ...] = ("printer_default",)


def _validate_kept_style(layout: Mapping[str, Any]) -> dict[str, Any]:
    """``{style, orientation?, classic?: {content_type, layout_preset?}}``; ``classic`` only with
    the Classic style, an unknown key or value is refused."""
    if not set(layout) <= {"kind", "style", "orientation", "classic"}:
        raise InvalidLayoutError
    try:
        style = KeptStyle(str(layout.get("style")))
    except ValueError:
        raise InvalidLayoutError from None
    out: dict[str, Any] = {"kind": KEPT_STYLE_KIND, "style": style.value}
    if "orientation" in layout:
        if layout["orientation"] not in _KEPT_ORIENTATIONS:
            raise InvalidLayoutError
        out["orientation"] = layout["orientation"]
    if "classic" in layout:
        block = layout["classic"]
        if style is not KeptStyle.CLASSIC or not isinstance(block, Mapping):
            raise InvalidLayoutError
        if not set(block) <= {"content_type", "layout_preset"}:
            raise InvalidLayoutError
        if block.get("content_type") not in KEPT_LABEL_CONTENT_TYPES:
            raise InvalidLayoutError
        classic: dict[str, Any] = {"content_type": block["content_type"]}
        if block.get("layout_preset") is not None:
            if block["layout_preset"] not in KEPT_LABEL_PRESETS:
                raise InvalidLayoutError
            classic["layout_preset"] = block["layout_preset"]
        out["classic"] = classic
    return out


def _validate_content_type(layout: Mapping[str, Any]) -> dict[str, Any]:
    if set(layout) != {"kind", "content_type"}:
        raise InvalidLayoutError
    try:
        member = ContentType(layout["content_type"])
    except ValueError:
        raise InvalidLayoutError from None
    return {"kind": "content_type", "content_type": member.value}


LAYOUT_KINDS: dict[str, LayoutKind] = {
    "content_type": LayoutKind("content_type", _validate_content_type, ContentType),
    KEPT_STYLE_KIND: LayoutKind(KEPT_STYLE_KIND, _validate_kept_style),
}


def classic_content_type_of(layout: Mapping[str, Any] | None) -> str | None:
    """The content type a stored layout prints with on the generic path: a ``content_type``
    layout's own, the Classic content type of a ``kept_style`` layout; ``None`` for anything else
    (another style has none, a missing layout has none)."""
    if not layout:
        return None
    if layout.get("kind") == KEPT_STYLE_KIND:
        classic = layout.get("classic")
        value = classic.get("content_type") if isinstance(classic, Mapping) else None
    else:
        value = layout.get("content_type")
    return value if isinstance(value, str) else None


def generic_content_type_of(layout: Mapping[str, Any]) -> ContentType:
    """The content type of a stored line or decision layout on the generic path.

    A ``kept_style`` layout of style Classic prints through its Classic content type, as rc.2
    did; one without it (or of another style, which the generic path cannot draw until the Kept
    renderer takes over) uses the rc.2 default, ``qr_three_lines``.
    """
    return ContentType(classic_content_type_of(layout) or ContentType.QR_THREE_LINES)


def validate_layout(layout: Mapping[str, Any]) -> dict[str, Any]:
    """Return the normalised tagged layout or raise; nothing of the input is echoed."""
    kind = layout.get("kind")
    if not isinstance(kind, str) or kind not in LAYOUT_KINDS:
        raise LayoutKindNotSupportedError
    return LAYOUT_KINDS[kind].validate(layout)


def validate_cut(value: str) -> str:
    if value not in CUT_VALUES:
        raise CutNotSupportedError
    return value
