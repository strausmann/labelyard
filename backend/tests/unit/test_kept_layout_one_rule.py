# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""One rule for the shape of a ``kept_style`` layout, whichever door it comes through.

The print/preview request validates it with ``KeptLayout``, a stored inbox line or a decision with
``validate_layout``. The two must accept and refuse the same layouts, and a layout both accept
must come out the same. An explicit ``null`` for ``orientation`` or ``classic`` is refused by both
(absent is the kind's direction; ``null`` is not a documented value).
"""

from __future__ import annotations

from typing import Any

import pytest
from app.inbox.layouts import InvalidLayoutError, validate_layout
from app.schemas.label_data import KeptLayout
from pydantic import ValidationError

CLASSIC = {"content_type": "qr_two_lines", "layout_preset": "standard"}

ACCEPTED: list[dict[str, Any]] = [
    {"kind": "kept_style", "style": "kept"},
    {"kind": "kept_style", "style": "tower", "orientation": "auto"},
    {"kind": "kept_style", "style": "name_first", "orientation": "along"},
    {"kind": "kept_style", "style": "headline", "orientation": "across"},
    {"kind": "kept_style", "style": "classic", "classic": {"content_type": "qr_only"}},
    {"kind": "kept_style", "style": "classic", "orientation": "along", "classic": CLASSIC},
    {
        "kind": "kept_style",
        "style": "classic",
        "classic": {"content_type": "qr_one_line", "layout_preset": None},
    },
]
REFUSED: list[dict[str, Any]] = [
    {"kind": "kept_style", "style": "sparkle"},
    {"kind": "kept_style"},
    {"kind": "kept_style", "style": "kept", "orientation": "sideways"},
    {"kind": "kept_style", "style": "kept", "orientation": None},
    {"kind": "kept_style", "style": "classic", "classic": None},
    {"kind": "kept_style", "style": "kept", "classic": CLASSIC},
    {"kind": "kept_style", "style": "classic", "classic": {"content_type": "text_one_line"}},
    {"kind": "kept_style", "style": "classic", "classic": {"layout_preset": "compact"}},
    {
        "kind": "kept_style",
        "style": "classic",
        "classic": {"content_type": "qr_only", "layout_preset": "huge"},
    },
    {"kind": "kept_style", "style": "classic", "classic": {"content_type": "qr_only", "extra": 1}},
    {"kind": "kept_style", "style": "kept", "unknown": 1},
]


@pytest.mark.parametrize("layout", ACCEPTED)
def test_both_doors_accept_it_and_agree_on_the_normal_form(layout: dict[str, Any]) -> None:
    from_request = KeptLayout.model_validate(layout).as_layout()
    stored = validate_layout(layout)
    assert stored == from_request


@pytest.mark.parametrize("layout", REFUSED)
def test_both_doors_refuse_it(layout: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        KeptLayout.model_validate(layout)
    with pytest.raises(InvalidLayoutError):
        validate_layout(layout)
