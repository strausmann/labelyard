# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The sign-in limit is process-wide: no test may start with what another one used up."""

import pytest
from app.api.routes.auth_session import _limiter_key
from app.services.rate_limiter import _sign_in_rate_limiter


@pytest.mark.parametrize("run", ["first", "second"])
def test_every_test_starts_with_a_full_sign_in_limit(run: str) -> None:
    key = _limiter_key(None)
    allowed, _ = _sign_in_rate_limiter.check_and_consume_with_retry_after(key, limit_per_minute=1)
    assert allowed, f"{run}: a test before this one used up the sign-in limit"
