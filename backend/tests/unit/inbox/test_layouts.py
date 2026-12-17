# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tagged layout references and the cut value of an inbox line (P3 spec 7.1)."""

from __future__ import annotations

import pytest
from app.inbox.layouts import (
    CUT_VALUES,
    LAYOUT_KINDS,
    CutNotSupportedError,
    InvalidLayoutError,
    LayoutKindNotSupportedError,
    validate_cut,
    validate_layout,
)
from app.schemas.content_type import ContentType


def test_content_type_kind_is_registered_and_accepted() -> None:
    assert set(LAYOUT_KINDS) == {"content_type", "kept_style"}
    assert LAYOUT_KINDS["content_type"].content_type is ContentType
    out = validate_layout({"kind": "content_type", "content_type": "qr_two_lines"})
    assert out == {"kind": "content_type", "content_type": "qr_two_lines"}


def test_unregistered_kind_is_refused() -> None:
    with pytest.raises(LayoutKindNotSupportedError) as exc:
        validate_layout({"kind": "catalogue", "layout_id": "x", "layout_version": 1})
    assert exc.value.status == 422
    assert exc.value.error_code == "layout_kind_not_supported"
    with pytest.raises(LayoutKindNotSupportedError):
        validate_layout({"content_type": "qr_only"})  # untagged


def test_content_type_value_must_be_a_content_type() -> None:
    for bad in ({"kind": "content_type", "content_type": "nope"}, {"kind": "content_type"}):
        with pytest.raises(InvalidLayoutError):
            validate_layout(bad)
    with pytest.raises(InvalidLayoutError):  # no stray keys are stored
        validate_layout({"kind": "content_type", "content_type": "qr_only", "x": 1})


def test_non_printer_default_cut_is_refused() -> None:
    assert CUT_VALUES == ("printer_default",)
    assert validate_cut("printer_default") == "printer_default"
    for bad in ("full", "half", ""):
        with pytest.raises(CutNotSupportedError) as exc:
            validate_cut(bad)
        assert (exc.value.status, exc.value.error_code) == (422, "cut_not_supported")


def test_the_kept_label_is_reachable_only_through_a_kept_style_layout() -> None:
    """A ``content_type`` layout of ``kept_label`` would print the facts untouched: no kind
    defaults, no layout rule, no address check (whole-branch review M2). Kept or any other
    source: refused."""
    from app.inbox.rules import Decision

    layout = {"kind": "content_type", "content_type": "kept_label"}
    with pytest.raises(InvalidLayoutError):
        validate_layout(layout)
    with pytest.raises(InvalidLayoutError):
        Decision(target="inbox", layout=layout)
    assert validate_layout({"kind": "kept_style", "style": "kept"}) == {
        "kind": "kept_style",
        "style": "kept",
    }
