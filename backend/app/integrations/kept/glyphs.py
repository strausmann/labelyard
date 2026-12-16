# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The two glyphs of a printed place path, apart so ``lines`` and ``path`` both import them."""

from __future__ import annotations

from typing import Final

#: The separator of a place path as a person reads it (U+203A between spaces).
PATH_SEPARATOR: Final = " \u203a "
ELLIPSIS: Final = "\u2026"
