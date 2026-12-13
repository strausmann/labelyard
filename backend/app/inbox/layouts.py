# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tagged layout references of inbox lines and the cut value (P3 spec 7.1, D21).

A layout is stored as ``{"kind": "content_type", "content_type": "qr_two_lines"}`` so that
P6's catalogue kind fits without a migration. P3 registers ``content_type`` only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.schemas.content_type import ContentType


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
    """One registered layout kind; ``content_type`` is the enum its value must come from."""

    name: str
    content_type: type[StrEnum]


LAYOUT_KINDS: dict[str, LayoutKind] = {
    "content_type": LayoutKind("content_type", ContentType),
}

CUT_VALUES: tuple[str, ...] = ("printer_default",)


def validate_layout(layout: Mapping[str, Any]) -> dict[str, Any]:
    """Return the normalised tagged layout or raise; nothing of the input is echoed."""
    kind = layout.get("kind")
    if not isinstance(kind, str) or kind not in LAYOUT_KINDS:
        raise LayoutKindNotSupportedError
    if set(layout) != {"kind", "content_type"}:
        raise InvalidLayoutError
    value = layout["content_type"]
    try:
        member = LAYOUT_KINDS[kind].content_type(value)
    except ValueError:
        raise InvalidLayoutError from None
    return {"kind": kind, "content_type": member.value}


def validate_cut(value: str) -> str:
    if value not in CUT_VALUES:
        raise CutNotSupportedError
    return value
