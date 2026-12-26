# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The settings a unit test needs to build the app, for as long as it builds it."""

from __future__ import annotations

import base64
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager

import pytest


@contextmanager
def app_settings_env() -> Iterator[None]:
    """Set what ``app.main`` reads, where the runner does not set it; taken back afterwards."""
    defaults = {
        "LABELYARD_SECRET_KEY": base64.urlsafe_b64encode(bytes(32)).decode(),
        "LABELYARD_PUBLIC_URL": "http://localhost:8000",
        "LABELYARD_WEB_DIST_DIR": tempfile.gettempdir(),
        "LABELYARD_DATABASE_URL": "sqlite+aiosqlite:///:memory:",
    }
    with pytest.MonkeyPatch.context() as env:
        for name, value in defaults.items():
            if name not in os.environ:
                env.setenv(name, value)
        yield
