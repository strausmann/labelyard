# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The audit line of a Paperless connection or ASN series write (1.9.0 P4, #151).

One INFO line on the logger ``app.asn.audit`` per write: what happened, which connection and
series, who did it and which fields it touched (the field **names**, never a value). A token, an
address or a name is never in it. The actor and the identifiers are cleaned to one line first
(``log_value``), so none of them can forge a second entry.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Final

from app.sheets.text import log_value

AUDIT_LOGGER = "app.asn.audit"
_log = logging.getLogger(AUDIT_LOGGER)

#: The fields a write may touch, each with the word that is logged for it. Only these constants
#: reach the line: a name that is not in the table (and so anything a caller could have chosen) is
#: not logged at all, and no value ever is.
_FIELD_WORDS: Final[dict[str, str]] = {
    "name": "name",
    "url": "url",
    "token": "token",
    "timeout": "timeout",
    "prefix": "prefix",
    "stale_days": "stale_days",
    "marker": "marker",
    "range_from": "range_from",
    "range_to": "range_to",
    "padding": "padding",
}


def audit(
    action: str,
    *,
    actor: str,
    connection: str,
    series: object | None = None,
    number: int | None = None,
    fields: Iterable[str] = (),
) -> None:
    """Record one write; ``action`` is a fixed word (``connection created``, ``series deleted``).

    ``number`` is the ASN of a number action (``number marked lost``, ``number released``)."""
    parts = [f"ASN admin: {action}", f"connection={log_value(connection)}"]
    if series is not None:
        parts.append(f"series={log_value(series)}")
    if number is not None:
        parts.append(f"number={log_value(number)}")
    names = ",".join(sorted({_FIELD_WORDS[name] for name in fields if name in _FIELD_WORDS}))
    if names:
        parts.append(f"fields={names}")
    parts.append(f"by={log_value(actor)}")
    _log.info(" ".join(parts))
