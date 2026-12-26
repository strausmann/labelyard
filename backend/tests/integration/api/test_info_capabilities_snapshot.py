# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``/api/v1/info`` against the capability snapshot the web UI's unit tests read.

The snapshot lives in ``frontend/``, so this module reads outside ``backend/`` and carries the
``repo_guard`` marker (#510); the other ``/info`` tests stay in ``test_info.py``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.repo_guard

#: The capabilities the web UI's unit tests build their ``/info`` fixture from.
CAPABILITIES_SNAPSHOT = (
    Path(__file__).resolve().parents[4]
    / "frontend"
    / "src"
    / "test-fixtures"
    / "info-capabilities.json"
)


async def test_info_flags_reflect_what_the_api_serves(api_client_with_seed) -> None:
    """``details`` and ``label_defaults`` are true exactly for the apps the committed capability
    snapshot names (the one source the web UI's fixture is built from)."""
    body = (await api_client_with_seed.get("/api/v1/info")).json()
    by_name = {i["name"]: i for i in body["integrations"]}
    snapshot = json.loads(CAPABILITIES_SNAPSHOT.read_text(encoding="utf-8"))
    for flag in ("details", "label_defaults"):
        assert {n for n, i in by_name.items() if i[flag]} == {
            c["name"] for c in snapshot if c[flag]
        }, flag


async def test_info_capabilities_equal_the_frontend_snapshot(api_client_with_seed) -> None:
    """Drift in either direction goes red: a changed capability, a new field, a new integration.

    ``configured`` depends on the installation, so it is the one field left out of the comparison.
    """
    resp = await api_client_with_seed.get("/api/v1/info")
    live = [
        {key: value for key, value in entry.items() if key != "configured"}
        for entry in resp.json()["integrations"]
    ]
    assert live == json.loads(CAPABILITIES_SNAPSHOT.read_text(encoding="utf-8")), (
        "the /info capabilities changed: update frontend/src/test-fixtures/info-capabilities.json"
    )
