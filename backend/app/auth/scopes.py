# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The scope levels, named once.

Kept free of imports on purpose: the container CLI needs the list for ``--scope`` choices, and
``--help`` and argument errors must work without the settings that ``app.auth.dependencies`` loads
(no ``LABELYARD_SECRET_KEY`` in ``docker run --rm``).
"""

from __future__ import annotations

# Scope levels, lowest first. ``Scope``, the hierarchy and the effective-scope lookup in
# ``app.auth.dependencies`` and the CLI's ``--scope`` choices are all derived from this tuple.
SCOPE_ORDER: tuple[str, ...] = ("inbox", "read", "print", "admin")
