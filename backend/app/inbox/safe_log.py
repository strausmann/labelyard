# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Logging of failures inside error handlers, without any message text.

``logger.exception`` writes the traceback, and Python adds the chained error ("During handling of
the above exception ...") with its message. A handler that runs because a print or a payload
check failed would then log that original error's message, which can carry request values
(a validation error echoes the rejected input, a storage error echoes bound parameters). The
repo convention is to log type names only; this helper does that for the whole chain.
"""

from __future__ import annotations

import logging


def error_chain(exc: BaseException) -> str:
    """The type names of ``exc`` and everything chained to it, outermost first."""
    names: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        names.append(type(current).__name__)
        current = current.__cause__ or current.__context__
    return " <- ".join(names)


def log_failure(logger: logging.Logger, message: str, *args: object, exc: BaseException) -> None:
    """Log ``message`` at ERROR with the type names of ``exc``'s chain, never messages or frames."""
    logger.error("%s (%s)", message % args if args else message, error_chain(exc))
