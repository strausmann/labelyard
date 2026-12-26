# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The integration lifespan returns after the cleanup run at start (tests/helpers/startup.py)."""

from __future__ import annotations

import pytest
from app.main import create_app
from app.services.cleanup_task import CleanupTask

pytestmark = pytest.mark.asyncio


async def test_the_lifespan_returns_after_the_cleanup_run_at_start() -> None:
    app = create_app()._app
    async with app.router.lifespan_context(app):
        assert app.state.cleanup_task.first_run_done.is_set()


@pytest.mark.cleanup_at_start
async def test_a_test_about_the_cleanup_run_at_start_gets_the_plain_task() -> None:
    import app.main as main_module

    assert getattr(main_module, "CleanupTask") is CleanupTask  # noqa: B009 - not re-exported
