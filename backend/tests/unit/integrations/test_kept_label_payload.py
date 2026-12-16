# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label payload: what the receiver reads and how it is bounded (1.9.0 P5a, #489).

Every host, name and code is invented.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from app.schemas.kept_label import KeptCopiesError, KeptLabelPayload, copies_for_line
from pydantic import ValidationError

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "kept_label_test_delivery.json"


def body(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data.update(changes)
    return data


def test_real_test_delivery_validates() -> None:
    payload = KeptLabelPayload.model_validate(body())
    assert payload.kind == "thing"
    assert payload.test is True
    assert payload.short_code == "K7D2QX"
    assert payload.name == "Cordless drill"
    assert payload.path == ["Home", "Garage", "Shelf 2"]
    assert payload.location is not None and payload.location.name == "Home"
    assert payload.details.brand == "ExampleBrand"
    assert payload.details.tags == ["tools"]
    # details.container is not read: kind alone decides
    assert "container" not in payload.details.model_dump()


def test_unknown_fields_ignored_and_not_kept() -> None:
    payload = KeptLabelPayload.model_validate(body())
    dumped = json.dumps(payload.model_dump())
    for field in ("label_url", "own_codes", "serial", "lifecycle", "condition", "purchase"):
        assert field not in payload.model_dump()
        assert field not in payload.details.model_dump()
    for value in ("SN-0000-EXAMPLE", "G-03", "kept.example.invalid", "2026-01-15", "in_use"):
        assert value not in dumped
    assert not hasattr(payload, "label_url")
    assert not hasattr(payload, "url")


def test_event_other_than_label_print_refused() -> None:
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(event="label.created"))


def test_kind_unknown_refused() -> None:
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(kind="shelf"))


def test_copies_bounds() -> None:
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(copies=0))
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(copies=100))
    for ok in (1, 10):
        assert copies_for_line(KeptLabelPayload.model_validate(body(copies=ok))) == ok
    for too_many in (11, 99):
        payload = KeptLabelPayload.model_validate(body(copies=too_many))
        with pytest.raises(KeptCopiesError):
            copies_for_line(payload)


def test_name_control_characters_removed_and_bounded() -> None:
    payload = KeptLabelPayload.model_validate(body(name="Cord\x00less\u202e dri\x07ll\n"))
    assert payload.name == "Cordless drill"
    for bad in ("\x00\x07 \n", "", "x" * 513):
        with pytest.raises(ValidationError):
            KeptLabelPayload.model_validate(body(name=bad))
    assert len(KeptLabelPayload.model_validate(body(name="x" * 512)).name) == 512


def test_path_and_details_bounds() -> None:
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(path=["a"] * 21))
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(path=["a" * 201]))
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(location={"name": "a" * 201}))
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(details={"brand": "a" * 201}))
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(details={"tags": ["t"] * 21}))
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(details={"tags": ["t" * 101]}))
    ok = KeptLabelPayload.model_validate(body(path=["a"] * 20, details={"model": None}))
    assert len(ok.path) == 20 and ok.details.model is None


def test_params_bounds_and_names() -> None:
    ok = KeptLabelPayload.model_validate(body(params={"printer": "garage", "a.b-c_1": "x"}))
    assert ok.params == {"printer": "garage", "a.b-c_1": "x"}
    assert (
        len(KeptLabelPayload.model_validate(body(params={f"p{i}": "v" for i in range(20)})).params)
        == 20
    )
    for bad in (
        {f"p{i}": "v" for i in range(21)},
        {"bad name": "v"},
        {"ünï": "v"},
        {"": "v"},
        {"printer": "v" * 201},
    ):
        with pytest.raises(ValidationError):
            KeptLabelPayload.model_validate(body(params=bad))


@pytest.mark.parametrize(
    ("given", "folded"),
    [("K7D2QX", "K7D2QX"), ("k7d-2qx", "K7D2QX"), (" k7d 2qx ", "K7D2QX"), ("K7D2QO", "K7D2Q0")],
)
def test_short_code_folds_hyphen_and_case_or_refuses(given: str, folded: str) -> None:
    assert KeptLabelPayload.model_validate(body(short_code=given)).short_code == folded


@pytest.mark.parametrize(
    "bad", ["", "K7D2Q", "K7D2QXX", "K7D2QU", "0190f3a2-5b7c-7d10-9e21-3c4d5e6f7a8b"]
)
def test_short_code_that_does_not_fold_is_refused(bad: str) -> None:
    with pytest.raises(ValidationError):
        KeptLabelPayload.model_validate(body(short_code=bad))


def test_test_and_copies_are_strict_types() -> None:
    bad_flags: tuple[object, ...] = ("yes", 1, "true", None)
    for bad in bad_flags:
        with pytest.raises(ValidationError):
            KeptLabelPayload.model_validate(body(test=bad))
    bad_copies: tuple[object, ...] = (True, 1.0, "1")
    for bad in bad_copies:
        with pytest.raises(ValidationError):
            KeptLabelPayload.model_validate(body(copies=bad))
    assert KeptLabelPayload.model_validate(body(test=False)).test is False


def test_importing_the_schema_first_keeps_the_kept_plugin_registered() -> None:
    """A fresh interpreter imports the schema first; the Kept plugin must still load."""
    code = (
        "import app.schemas.kept_label;"
        "from app.integrations import registry;"
        "print('kept' in registry.IntegrationRegistry.names())"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        text=True,
        check=False,
        cwd=Path(__file__).resolve().parents[3],
        timeout=60,
    )
    assert "Failed to load entry-point" not in result.stderr + result.stdout
    assert result.stdout.strip().splitlines()[-1] == "True", result.stderr
