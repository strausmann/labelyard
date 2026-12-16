# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A place path cut to one line, from the front (1.9.0 P5b, #551, ADR 0091).

The last steps of a path say most about where a thing is (``Regal 2 > Fach 3``), so a path that
does not fit is cut at the front and shows ``…`` there. Pure: the caller passes the width
measure (pixels of the drawn font, or characters in a test).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from app.integrations.kept.lines import ELLIPSIS, PATH_SEPARATOR

_CUT: str = ELLIPSIS + PATH_SEPARATOR


def fit_path(
    steps: Sequence[str],
    measure: Callable[[str], int],
    max_width: int,
    *,
    last_steps: int | None = None,
) -> str:
    """The path of ``steps`` that measures at most ``max_width``, cut at the front.

    ``last_steps`` keeps only that many final steps first (a narrow label shows the last two);
    steps left off, by that or by the width, are replaced by a leading ``…``. A single step that
    is still too wide is cut inside: its end stays, ``…`` replaces its start. The result never
    measures more than ``max_width`` (an empty text when not even ``…`` fits).
    """
    names = [name for step in steps if (name := " ".join(step.split()))]
    if last_steps is not None:
        names = names[-last_steps:] if last_steps > 0 else []
        dropped_first = len(names) < len([s for s in steps if " ".join(s.split())])
    else:
        dropped_first = False
    if not names:
        return ELLIPSIS if dropped_first and measure(ELLIPSIS) <= max_width else ""
    for keep in range(len(names), 0, -1):
        cut = dropped_first or keep < len(names)
        text = (_CUT if cut else "") + PATH_SEPARATOR.join(names[-keep:])
        if measure(text) <= max_width:
            return text
    last = names[-1]
    for size in range(len(last) - 1, 0, -1):
        text = ELLIPSIS + last[-size:].lstrip()
        if measure(text) <= max_width:
            return text
    return ELLIPSIS if measure(ELLIPSIS) <= max_width else ""
