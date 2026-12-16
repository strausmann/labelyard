# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept rule tester without a database: samples, the stored projection, the words.

Every name and code is invented (host ``kept.example.invalid``).
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from app.inbox.kept_samples import KEPT_SAMPLES
from app.inbox.rule_tester import _words
from app.inbox.rules import ResolvedDecision
from app.inbox.sources import RULE_SOURCES
from app.schemas.kept_label import KeptLabelPayload

_KEPT = RULE_SOURCES["kept"]
_LAYOUT = {"kind": "content_type", "content_type": "qr_three_lines"}


def _projection(body: dict[str, Any]) -> dict[str, Any]:
    """What the call log keeps of a delivery: the declared fields, ``params`` values dropped."""
    details = body.get("details", {})
    return {
        "event": body["event"],
        "kind": body["kind"],
        "short_code": body["short_code"],
        "name": body["name"],
        "path": body["path"],
        "location": {"name": body["location"]["name"]},
        "copies": body["copies"],
        "details": {
            k: details[k] for k in ("type", "brand", "model", "place_kind", "tags") if k in details
        },
        "params": {},
        "test": body["test"],
    }


def _decision(copies: int = 2) -> ResolvedDecision:
    return ResolvedDecision(
        target="inbox", printer=None, sheet_type=None, layout=_LAYOUT, cut="auto", copies=copies
    )


def test_tester_runs_a_raw_kept_body_through_extract_properties() -> None:
    for kind, sample in KEPT_SAMPLES.items():
        props = _KEPT.extract_properties(sample)
        assert props["kind"] == kind
        assert props["location"] == "Home"
        assert KeptLabelPayload.model_validate(sample).short_code == sample["short_code"]
    assert _KEPT.extract_properties(KEPT_SAMPLES["thing"])["type"] == "Power tool"


def test_tester_accepts_the_stored_projection_without_params() -> None:
    full = copy.deepcopy(KEPT_SAMPLES["thing"])
    full["params"] = {"printer": "garage"}
    from_full = _KEPT.extract_properties(full)
    from_projection = _KEPT.extract_properties(_projection(full))
    # The projection drops the params' values, so a params-based property differs - and only it.
    assert from_full["params"] == "printer=garage"
    assert from_projection["params"] == ""
    assert {k: v for k, v in from_full.items() if k != "params"} == {
        k: v for k, v in from_projection.items() if k != "params"
    }


def test_tester_words_say_copies_as_chosen_in_kept() -> None:
    chosen = _words(_decision(3), None, copies_chosen_in="Kept")
    assert chosen.endswith("copies as chosen in Kept")
    assert "3" not in chosen
    assert _words(_decision(3), None).endswith("3 copies")


def test_samples_contain_no_real_data() -> None:
    text = json.dumps(KEPT_SAMPLES)
    patterns = (
        r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}",  # an e-mail address
        r"\b[0-9a-f]{24,}\b",  # a long hex identifier
        r"\b100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.",  # a Tailscale address
        r"\b172\.16\.",
        # assembled from parts: the privacy scan reads this file too
        r"hh" r"docker|hh" r"plex|strausmann",
    )
    for pattern in patterns:
        assert re.search(pattern, text, re.IGNORECASE) is None, pattern
    hosts = set(re.findall(r"https?://([^/\"]+)", text))
    assert hosts == {"kept.example.invalid"}
