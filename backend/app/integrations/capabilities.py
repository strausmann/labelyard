# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one table of what each integration can do (ADR 0077).

Every list of integration names the hub keeps (the lookup route's ``app`` type, the ``/info``
entries, the settings store, the inbox rule sources) is checked against this table by
``tests/unit/integrations/test_capabilities.py``. The ``Literal`` types stay static; the
guard test is what keeps them in step.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Capabilities:
    """What one integration offers."""

    #: Resolves an identifier to a label (``GET /api/v1/lookup/{app}/{id}``).
    lookup: bool
    #: Lists and searches its items (`SearchablePlugin`).
    search: bool
    #: Gives facts and a picture for one item (`DetailsPlugin`).
    details: bool
    #: Numbers labels with archive serial numbers.
    asn: bool
    #: Decides how its items are printed (``LabelData.label_defaults``): a line added without
    #: layout or copies waits for its answer, and the web UI leaves both to the hub.
    label_defaults: bool = False


#: In registry order (the order the web UI lists them).
CAPABILITIES: Mapping[str, Capabilities] = {
    "snipeit": Capabilities(lookup=True, search=False, details=False, asn=False),
    "grocy": Capabilities(lookup=True, search=False, details=False, asn=False),
    "spoolman": Capabilities(lookup=True, search=True, details=False, asn=False),
    # ``details`` follows the route, not the plugin: KeptPlugin has ``details()`` already, but
    # ``GET /lookup/{app}/{id}/details`` arrives with P4 Task 8b, which flips this to True.
    "kept": Capabilities(lookup=True, search=True, details=False, asn=False, label_defaults=True),
    "paperless": Capabilities(lookup=False, search=False, details=False, asn=True),
}

#: The integrations that decide how their items are printed (see ``Capabilities.label_defaults``).
LABEL_DEFAULTS_APPS: frozenset[str] = frozenset(
    name for name, c in CAPABILITIES.items() if c.label_defaults
)

#: The integrations that resolve identifiers (the ``app`` path values of the lookup routes).
LOOKUP_APPS: tuple[str, ...] = tuple(name for name, c in CAPABILITIES.items() if c.lookup)


def capabilities_of(name: str) -> Capabilities:
    """The capabilities of ``name``; ``KeyError`` for an integration the table does not list."""
    return CAPABILITIES[name]
