# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Build ``Settings`` for a test from the given fields only."""

from __future__ import annotations

from typing import Any

from app.config import Settings


def make_settings(**fields: Any) -> Settings:
    """``Settings(**fields)`` that ignores any ``.env`` file, so a local one cannot leak in.

    ``fields`` is ``Any`` on purpose: tests pass malformed values (a bare ``str`` for a
    ``SecretStr``, an unknown log level) to check that validation rejects them.
    """
    # pydantic-settings reads ``_env_file`` in ``__init__``, but the dataclass_transform
    # signature mypy sees lists only the model fields.
    return Settings(_env_file=None, **fields)  # type: ignore[call-arg]  # _env_file is read by pydantic-settings, not in the signature
