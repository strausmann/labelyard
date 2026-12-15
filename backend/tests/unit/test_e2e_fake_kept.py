# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The fake Kept of the browser tests: read-only, token-guarded, one invented picture."""

from __future__ import annotations

import httpx
import pytest

from tests.e2e_app import E2E_KEPT_TOKEN, start_fake_kept
from tests.helpers.fake_kept import BOX, BOX_CODE


@pytest.fixture(scope="module")
def kept() -> tuple[str, object]:
    return start_fake_kept()


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {E2E_KEPT_TOKEN}"}


def test_serves_the_container_page_to_the_token(kept: tuple[str, object]) -> None:
    base, _ = kept
    response = httpx.get(f"{base}/api/v1/things/{BOX}", headers=_auth())
    assert response.status_code == 200
    assert response.json()["shortCode"] == BOX_CODE


def test_refuses_a_request_without_the_token(kept: tuple[str, object]) -> None:
    base, _ = kept
    assert httpx.get(f"{base}/api/v1/things/{BOX}").status_code == 401
    assert httpx.get(f"{base}/f/signed-box-thumb").status_code == 401


def test_serves_one_real_jpeg_for_every_picture(kept: tuple[str, object]) -> None:
    base, _ = kept
    response = httpx.get(f"{base}/f/signed-box-thumb", headers=_auth())
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content[:3] == b"\xff\xd8\xff"


def test_a_write_is_refused_and_recorded(kept: tuple[str, object]) -> None:
    base, fake = kept
    response = httpx.post(f"{base}/api/v1/things", headers=_auth(), json={})
    assert response.status_code == 405
    assert ("POST", "/api/v1/things") in fake.requests  # type: ignore[attr-defined]


def test_an_unknown_path_is_a_404(kept: tuple[str, object]) -> None:
    base, _ = kept
    assert httpx.get(f"{base}/api/v1/things/nope", headers=_auth()).status_code == 404
