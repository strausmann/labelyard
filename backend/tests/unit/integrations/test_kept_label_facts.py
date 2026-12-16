# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The facts of a Kept label, built one way for the lookup and the webhook (1.9.0 P5b, #551).

All hosts, names and codes are invented.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import respx
from app.config import get_settings
from app.integrations.kept.label import (
    apply_kept_layout,
    build_kept_facts,
    build_kept_label,
    kept_lines,
    label_from_payload,
)
from app.integrations.kept.lines import LINE_MAX, PATH_MAX, TEXT_MAX
from app.integrations.kept.plugin import KeptPlugin
from app.schemas.kept_label import KeptLabelPayload
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import KeptFacts, LabelData
from app.schemas.label_layout import LabelOrientation
from app.security.secret_box import SecretBox
from app.settings_store import SettingsStore
from app.sheets.cell_label import CELL_LABEL_MAX_BYTES, cell_label_record, label_bytes
from pydantic import ValidationError

from tests.helpers.fake_kept import BASE, BOX_CODE, DRILL_CODE, SHELF_CODE, TOKEN, FakeKept
from tests.unit.integrations.test_kept_label_payload import body

KEY = b"test-secret-key-0123456789abcdef"
BOX_NAME = "Box Cables (14 \N{MULTIPLICATION SIGN} 18 \N{MULTIPLICATION SIGN} 10 cm)"


def _facts(**changes: Any) -> KeptFacts:
    fields: dict[str, Any] = {
        "kind": "thing",
        "name": "Cordless drill",
        "brand": "Acme",
        "model": "DR-18",
        "place_path": ["Garage", "Shelf 2"],
        "code": DRILL_CODE,
        "style": KeptStyle.KEPT,
        "orientation": None,
    }
    fields.update(changes)
    return build_kept_facts(**fields)


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LABELYARD_KEPT_URL", BASE)
    monkeypatch.setenv("LABELYARD_KEPT_TOKEN", TOKEN)
    monkeypatch.setenv("LABELYARD_KEPT_TIMEOUT", "5.0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def kept() -> Iterator[FakeKept]:
    with respx.mock(assert_all_called=False) as router:
        yield FakeKept(router)


@pytest.fixture
def plugin() -> KeptPlugin:
    p = KeptPlugin()
    p.bind(SettingsStore(SecretBox(KEY)))
    return p


@pytest.mark.parametrize(
    ("code", "changes", "expected"),
    [
        (
            BOX_CODE,
            {
                "kind": "container",
                "name": BOX_NAME,
                "path": ["Home", "Garage", "Shelf 2"],
                "details": {"brand": "Acme", "model": "Stackbox 14"},
            },
            {"kind": "container", "brand_model": "Acme Stackbox 14", "place_path": ()},
        ),
        (
            SHELF_CODE,
            {"kind": "place", "name": "Shelf 2", "path": ["Home", "Garage"], "details": {}},
            {"kind": "place", "brand_model": None, "place_path": ("Garage",)},
        ),
        (
            DRILL_CODE,
            {
                "kind": "thing",
                "name": "Cordless Drill",
                "path": ["Home", "Garage", "Shelf 2"],
                "details": {"brand": "Acme", "model": "DR-18"},
            },
            {"kind": "thing", "brand_model": None, "place_path": ("Garage", "Shelf 2")},
        ),
    ],
    ids=["container", "place", "thing"],
)
async def test_facts_of_the_three_kinds_equal_the_lookup_and_the_webhook(
    kept: FakeKept, plugin: KeptPlugin, code: str, changes: dict[str, Any], expected: dict[str, Any]
) -> None:
    looked_up = await plugin.lookup(code)
    raw, _lines = label_from_payload(
        KeptLabelPayload.model_validate(body(short_code=code, **changes)), store=None
    )
    assert looked_up.kept is not None and raw.kept is not None
    assert looked_up.kept == raw.kept
    assert looked_up.kept.code == code
    for field, value in expected.items():
        assert getattr(looked_up.kept, field) == value
    assert looked_up.kept.style is KeptStyle.KEPT
    assert looked_up.kept.orientation is None


def test_container_facts_clean_the_brand_and_model_like_p4() -> None:
    facts = _facts(
        kind="container",
        name="Box Cables (14 x 18 cm)",
        brand="Acme",
        model="Box Stackbox 14 (30 x 20 x 10 cm)",
        place_path=["Garage"],
    )
    assert facts.brand_model == "Acme Stackbox 14"
    # the place is left off a container on purpose, in the facts as on the label
    assert facts.place_path == ()
    # a thing prints no brand and model (ADR 0091): the facts do not carry them either
    assert _facts().brand_model is None


def test_facts_refuse_a_bad_code_and_unknown_fields() -> None:
    good = _facts().model_dump()
    for bad in ("", "12345", "7KQ4MZZ", "not a code!", "UUUUUU"):
        with pytest.raises(ValidationError):
            KeptFacts.model_validate({**good, "code": bad})
    with pytest.raises(ValidationError):
        KeptFacts.model_validate({**good, "owner": "Zed Canary"})
    # a printed or linked spelling folds to the six characters
    assert KeptFacts.model_validate({**good, "code": "3fh-t9z"}).code == DRILL_CODE
    assert KeptFacts.model_validate({**good, "code": "https://k.example/l/3FHT9Z"}).code == (
        DRILL_CODE
    )
    with pytest.raises(ValidationError):
        KeptFacts.model_validate({**good, "kind": "shelf"})
    with pytest.raises(ValidationError):
        KeptFacts.model_validate({**good, "style": "rainbow"})
    with pytest.raises(ValidationError):  # frozen
        _facts().name = "other"


def test_a_name_is_bounded_and_stripped_of_control_characters() -> None:
    facts = _facts(name="Drill\x00\n\t \x07 case‮" + "x" * 200)
    assert len(facts.name) <= LINE_MAX
    assert facts.name.endswith("…")
    assert not any(ord(c) < 32 or ord(c) == 127 for c in facts.name)
    assert facts.name.startswith("Drill case")
    assert "\u202e" not in facts.name  # a bidi override would turn the printed text around
    assert _facts(name="  A   B ").name == "A B"


def test_the_path_is_bounded_per_step_by_count_and_in_total() -> None:
    steps = [f"Step {n} " + "w" * 100 for n in range(30)]
    facts = _facts(place_path=steps)
    assert len(facts.place_path) <= PATH_MAX
    assert all(len(step) <= LINE_MAX for step in facts.place_path)
    assert len(" \u203a ".join(facts.place_path)) <= TEXT_MAX
    # the last steps say most about where a thing is: they stay, the front is cut with an ellipsis
    assert facts.place_path[-1] == _facts(place_path=[steps[-1]]).place_path[-1]
    assert facts.place_path[0] == "…"
    # a model-validated payload (a stored row) is cut the same way, never refused
    cut = KeptFacts.model_validate({**_facts().model_dump(), "place_path": steps})
    assert cut.place_path == facts.place_path
    # blank steps are left out; a short path is untouched
    assert _facts(place_path=["UG", " ", "", "Büro"]).place_path == ("UG", "Büro")


@pytest.mark.parametrize("kind", ["container", "thing"])
@pytest.mark.parametrize("char", ["ü", "日", "\U0001f600"], ids=["2byte", "3byte", "4byte"])
def test_the_worst_case_facts_fit_the_cell_label_cap(kind: str, char: str) -> None:
    name = char * 60
    facts = build_kept_facts(
        kind,  # type: ignore[arg-type]
        name=name * 3,
        brand=char * 80,
        model=char * 80,
        place_path=[char * 60] * 12,
        code=DRILL_CODE,
        style=KeptStyle.TOWER,
        orientation=LabelOrientation.ACROSS,
    )
    lines = kept_lines(
        kind,  # type: ignore[arg-type]
        name=name * 3,
        brand=char * 80,
        model=char * 80,
        place_path=[char * 60] * 12,
        code=DRILL_CODE,
    )
    raw = build_kept_label(
        kind,  # type: ignore[arg-type]
        lines,
        qr_payload="https://kept.example.invalid/l/" + DRILL_CODE,
        kept=facts,
    )
    label = LabelData(source_app="kept", **raw.model_dump())
    record = cell_label_record(
        source="kept",
        purpose=lines[0],
        ref=DRILL_CODE,
        content_type="kept_label",
        label_data=label.model_dump(mode="json"),
        allow_qr=True,
    )
    assert label_bytes(record) <= CELL_LABEL_MAX_BYTES
    assert len(facts.name) <= LINE_MAX  # cut, not refused


def test_apply_kept_layout_wins_over_the_facts() -> None:
    facts = _facts(style=KeptStyle.KEPT, orientation=LabelOrientation.ALONG)
    defaults = (KeptStyle.HEADLINE, LabelOrientation.ACROSS)
    chosen = {"kind": "kept_style", "style": "tower", "orientation": "across"}
    result = apply_kept_layout(facts, chosen, defaults)
    assert (result.style, result.orientation) == (KeptStyle.TOWER, LabelOrientation.ACROSS)
    # the rest of the facts is untouched
    assert result.model_copy(update={"style": facts.style, "orientation": facts.orientation}) == (
        facts
    )
    # no orientation (or auto) in the layout means automatic, not the facts' or the default
    auto = apply_kept_layout(facts, {"kind": "kept_style", "style": "kind_bar"}, defaults)
    assert (auto.style, auto.orientation) == (KeptStyle.KIND_BAR, None)
    auto = apply_kept_layout(
        facts, {"kind": "kept_style", "style": "kind_bar", "orientation": "auto"}, defaults
    )
    assert auto.orientation is None
    # no layout: the kind's defaults at print time
    fallback = apply_kept_layout(facts, None, defaults)
    assert (fallback.style, fallback.orientation) == defaults
    # an unknown layout kind (a parked legacy line) leaves the facts alone
    legacy = {"kind": "content_type", "content_type": "qr_two_lines"}
    assert apply_kept_layout(facts, legacy, defaults) == facts
    # so does a kept_style layout with a style this version does not know
    assert apply_kept_layout(facts, {"kind": "kept_style", "style": "rainbow"}, defaults) == facts
