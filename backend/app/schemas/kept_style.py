# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The two small Kept vocabularies the label schemas need (1.9.0 P5b, #551).

They live in ``app/schemas`` because ``label_data`` carries them in :class:`KeptFacts`, and
``app.integrations`` cannot be imported from a schema at module level: importing that package
runs plugin discovery, which imports the plugins, which import ``label_data``. The Kept
modules re-export both names, so their consumers are unchanged.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

KeptKind = Literal["container", "place", "thing"]
"""What a Kept item is: a box (holds things), a place, or a thing."""


class KeptStyle(StrEnum):
    """The six styles the print inbox and the settings offer, in the order they are listed.

    ``CLASSIC`` is the 1.9.0-rc.2 label, kept so labels already stuck on containers can be
    reprinted identically (spec M11)."""

    KEPT = "kept"
    NAME_FIRST = "name_first"
    HEADLINE = "headline"
    KIND_BAR = "kind_bar"
    TOWER = "tower"
    CLASSIC = "classic"
