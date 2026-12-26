# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Schemas for ``GET /api/v1/info`` and ``GET /api/v1/system/logs``."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class InfoAuth(BaseModel):
    model_config = ConfigDict(frozen=True)

    sso_configured: bool
    bootstrap_open: bool
    first_run: bool = Field(
        description=(
            "True while no enabled, unexpired admin key exists. Public: it tells any caller "
            "whether the hub has a usable admin key (unlike bootstrap_open, which needs a "
            "bootstrap key to be set)."
        )
    )
    """No enabled, unexpired admin key exists: the sign-in page shows how to create the first
    one (newcomer walkthrough of 1.8.0-rc.1). One boolean, no count and no names. It is public
    and does disclose something ``bootstrap_open`` never did: whether the hub currently has a
    usable admin key, so an anonymous caller can tell that, for example, the last admin key
    expired. That grants nothing, since acting on it takes shell access to the hub's container."""


class InfoIntegration(BaseModel):
    """Whether an integration is set up. Never carries a URL or a key."""

    model_config = ConfigDict(frozen=True)

    name: Literal["snipeit", "grocy", "spoolman", "kept", "paperless"]  # same names as CAPABILITIES
    configured: bool
    #: The integration lists and searches its items (``GET /api/v1/lookup/{app}``, #242).
    searchable: bool = False
    #: The capability flags of ``app.integrations.capabilities`` (ADR 0077).
    lookup: bool = False
    search: bool = False
    details: bool = False
    asn: bool = False
    #: The hub decides how this integration's items are printed (layout and copies); the web UI
    #: leaves both to it (``Capabilities.label_defaults``).
    label_defaults: bool = False
    #: The fact keys of this integration that name a person (``DetailsPlugin.person_fact_keys``),
    #: sorted; empty when it has none. The settings page offers the person-names switch (ADR 0080)
    #: only when this is not empty. Keys only, never a name.
    person_facts: list[str] = Field(default_factory=list)


class Info(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: str
    revision: str
    build_date: str
    license: str
    source_url: str
    default_language: Literal["en", "de"]
    display_name: str
    time_zone: str = Field(
        description=(
            "The hub's IANA time zone (setting ``general.time_zone``). Public display setting: "
            "the web app shows relative times such as 'Yesterday 14:02' in it."
        )
    )
    auth: InfoAuth
    features: dict[str, bool]
    integrations: list[InfoIntegration]


class LogEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    ts: datetime
    level: str
    logger: str
    message: str
