# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The hub's answer for every style, direction and medium, as a fixture the web UI's direction
control is tested against (``keptDirections.table.test.tsx``).

The committed file must equal what the hub answers today. Regenerate it with
``KEPT_FIXTURE_WRITE=1 pytest tests/unit/integrations/test_kept_direction_fixture.py``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from app.integrations.kept.answer import variant_answer
from app.integrations.kept.styles import KeptStyle, Medium, medium_for_tape
from app.schemas.label_data import KeptFacts
from app.schemas.label_layout import LabelOrientation

pytestmark = pytest.mark.repo_guard

FIXTURE = (
    Path(__file__).resolve().parents[4] / "frontend/src/features/lookup/keptDirections.fixture.json"
)


def _media() -> dict[str, Medium]:
    tapes = {f"tape_{mm}": medium_for_tape(mm) for mm in (62, 29, 102, 24, 18, 12, 9, 6, 4)}
    cells = {
        f"cell_{w}x{h}": Medium("cell", cell_w_hmm=w * 100, cell_h_hmm=h * 100)
        for w, h in ((64, 89), (70, 36), (38, 21), (25, 9))
    }
    return tapes | cells


def _answers() -> list[dict[str, Any]]:
    rows = []
    for name, medium in _media().items():
        for style in KeptStyle:
            for stored in ("auto", "across", "along"):
                facts = KeptFacts(
                    kind="thing",
                    code="7KQ4MZ",
                    name="Drill",
                    style=style,
                    orientation=None if stored == "auto" else LabelOrientation(stored),
                )
                variant, directions = variant_answer(facts, medium)
                rows.append(
                    {
                        "medium": name,
                        "style": style.value,
                        "stored": stored,
                        "drawn": None
                        if variant is None
                        else {"style": variant.style, "direction": variant.direction},
                        "directions": directions.model_dump(mode="json"),
                    }
                )
    return rows


def _text() -> str:
    lines = ",\n".join(json.dumps(row, separators=(",", ":")) for row in _answers())
    return f"[\n{lines}\n]\n"


def test_the_committed_direction_fixture_is_what_the_hub_answers() -> None:
    if os.environ.get("KEPT_FIXTURE_WRITE") == "1":
        FIXTURE.write_text(_text(), encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == _answers()
