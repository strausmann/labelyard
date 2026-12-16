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


#: In registry order (the order the web UI lists them).
CAPABILITIES: Mapping[str, Capabilities] = {
    "snipeit": Capabilities(lookup=True, search=False, details=False, asn=False),
    "grocy": Capabilities(lookup=True, search=False, details=False, asn=False),
    "spoolman": Capabilities(lookup=True, search=True, details=False, asn=False),
    "kept": Capabilities(lookup=True, search=True, details=True, asn=False),
    "paperless": Capabilities(lookup=False, search=False, details=False, asn=True),
}

#: The integrations that decide how their items are printed (``LabelData.label_defaults``): a line
#: added without layout or copies waits for their answer, the others never have a default.
LABEL_DEFAULTS_APPS: frozenset[str] = frozenset({"kept"})

#: The integrations that resolve identifiers (the ``app`` path values of the lookup routes).
LOOKUP_APPS: tuple[str, ...] = tuple(name for name, c in CAPABILITIES.items() if c.lookup)


def capabilities_of(name: str) -> Capabilities:
    """The capabilities of ``name``; ``KeyError`` for an integration the table does not list."""
    return CAPABILITIES[name]
