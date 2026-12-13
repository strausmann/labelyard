# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The credentials Labelyard sends to a Spoolman behind a proxy (1.9.0 P2, #172, D59).

One place builds the headers: the plugin's lookups and search and the connection test both use
:func:`spoolman_auth_headers`, so no request can go out with a different or forgotten auth.
Nothing here logs or returns an error text that contains a value.
"""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING

from app.settings_store.registry import (
    SPOOLMAN_AUTH_MODE_KEY,
    SPOOLMAN_HEADER_VALUE_KEY,
    SPOOLMAN_PASSWORD_KEY,
    credential_problem,
    header_name_problem,
)

if TYPE_CHECKING:
    from app.settings_store import SettingsStore

_USERNAME_KEY = "integrations.spoolman.username"
_HEADER_NAME_KEY = "integrations.spoolman.header_name"


def _plain(*values: str, ascii_only: bool = True) -> bool:
    """Every value is set and fit for a header: no edge whitespace, no control characters.

    The settings store applies the same rules, but a value from the environment never passed
    it. The HTTP client refuses an illegal header value with a message that quotes it, so a
    bad value must not get that far. ``ascii_only=False`` lets a Basic username through: it
    is base64-encoded, so it never reaches a header as it is.
    """
    for v in values:
        if not v or v != v.strip() or any(ord(c) < 0x20 or ord(c) == 0x7F for c in v):
            return False
        if ascii_only and credential_problem(v):
            return False
    return True


def spoolman_auth_headers(
    mode: str, username: str, password: str, header_name: str, header_value: str
) -> dict[str, str]:
    """The headers of the chosen ``mode``; ``{}`` for ``none``, an unknown mode or a half-set one.

    Only the fields of the chosen mode are read. A username with a colon cannot be encoded
    unambiguously (RFC 7617), so it sends nothing rather than a wrong login.
    """
    if mode == "basic":
        if ":" in username or not _plain(username, ascii_only=False) or not _plain(password):
            return {}
        token = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
        return {"Authorization": f"Basic {token}"}
    if mode == "header":
        if header_name_problem(header_name) or not _plain(header_value):
            return {}
        return {header_name: header_value}
    return {}


def spoolman_auth_from_store(store: SettingsStore) -> dict[str, str]:
    """The headers for the settings as they are now (a secret only for the URL it is bound to)."""
    mode = str(store.get(SPOOLMAN_AUTH_MODE_KEY) or "none")
    # Read only the secret of the chosen mode, as the probe does.
    password = str(store.get(SPOOLMAN_PASSWORD_KEY) or "") if mode == "basic" else ""
    value = str(store.get(SPOOLMAN_HEADER_VALUE_KEY) or "") if mode == "header" else ""
    return spoolman_auth_headers(
        mode,
        str(store.get(_USERNAME_KEY) or ""),
        password,
        str(store.get(_HEADER_NAME_KEY) or ""),
        value,
    )
