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
    KeptDefaults,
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
    facts = _facts(name="Drill\x00\n\t \x07 case" + chr(0x202E) + "x" * 200)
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
    defaults = KeptDefaults(KeptStyle.HEADLINE, LabelOrientation.ACROSS)
    chosen = {"kind": "kept_style", "style": "tower", "orientation": "across"}
    result = apply_kept_layout(facts, chosen, defaults)
    assert (result.style, result.orientation) == (KeptStyle.TOWER, LabelOrientation.ACROSS)
    # the rest of the facts is untouched
    assert result.model_copy(update={"style": facts.style, "orientation": facts.orientation}) == (
        facts
    )
    # no orientation in the layout keeps the kind's direction (the layouts the migration wrote for
    # rc.2 rules carry none), not the facts' own; only an explicit ``auto`` is automatic
    kinds = apply_kept_layout(facts, {"kind": "kept_style", "style": "kind_bar"}, defaults)
    assert (kinds.style, kinds.orientation) == (KeptStyle.KIND_BAR, defaults.orientation)
    auto = apply_kept_layout(
        facts, {"kind": "kept_style", "style": "kind_bar", "orientation": "auto"}, defaults
    )
    assert auto.orientation is None
    # no layout: the kind's defaults at print time
    fallback = apply_kept_layout(facts, None, defaults)
    assert (fallback.style, fallback.orientation) == (defaults.style, defaults.orientation)
    # an unknown layout kind (a parked legacy line) leaves the facts alone
    legacy = {"kind": "content_type", "content_type": "qr_two_lines"}
    assert apply_kept_layout(facts, legacy, defaults) == facts
    # so does a kept_style layout with a style this version does not know
    assert apply_kept_layout(facts, {"kind": "kept_style", "style": "rainbow"}, defaults) == facts


# -- the text standard of the repo (sheets.text, #204) ------------------------------------

#: One character of each class the repo's text cleaner drops, by code point.
_INVISIBLE_AND_BIDI = {
    name: chr(code)
    for name, code in {
        "ALM": 0x061C,
        "LRM": 0x200E,
        "RLM": 0x200F,
        "LRE": 0x202A,
        "RLE": 0x202B,
        "PDF": 0x202C,
        "LRO": 0x202D,
        "RLO": 0x202E,
        "LRI": 0x2066,
        "RLI": 0x2067,
        "FSI": 0x2068,
        "PDI": 0x2069,
        "ZWSP": 0x200B,
        "WJ": 0x2060,
        "BOM": 0xFEFF,
        "TAG": 0xE0041,
        "TAG_CANCEL": 0xE007F,
    }.items()
}


@pytest.mark.parametrize("char", list(_INVISIBLE_AND_BIDI.values()), ids=list(_INVISIBLE_AND_BIDI))
def test_invisible_and_bidi_characters_never_reach_the_facts(char: str) -> None:
    facts = _facts(
        name=f"Dr{char}ill",
        place_path=[f"U{char}G", f"B{char}üro"],
        kind="container",
        brand="Ac" + char + "me",
        model="X" + char,
    )
    assert facts.name == "Drill"
    assert facts.brand_model == "Acme X"
    # a container carries no path; check the path on a thing as well
    thing = _facts(place_path=[f"U{char}G", f"B{char}üro"])
    assert thing.place_path == ("UG", "Büro")
    assert char not in thing.name + "".join(thing.place_path)


def test_the_cleaner_is_nfc_normalised_after_every_removal_and_idempotent() -> None:
    from app.integrations.kept.lines import clean_line

    rlm, alm, rlo, wj = chr(0x200F), chr(0x061C), chr(0x202E), chr(0x2060)
    tag = chr(0xE0041)
    acute = chr(0x0301)
    # a tag character between a letter and its combining mark must not keep them apart
    assert clean_line("e" + tag + acute) == chr(0xE9)
    assert clean_line("e" + acute) == chr(0xE9)
    # a zero-width joiner holds an emoji sequence together and stays
    family = chr(0x1F468) + chr(0x200D) + chr(0x1F469) + chr(0x200D) + chr(0x1F467)
    assert clean_line(family) == family
    # control characters and a line separator are spaces, never glued words
    assert clean_line("a" + chr(0) + "b" + chr(0x2028) + "c\td") == "a b c d"
    samples = [
        "x" + rlm + " y" + alm + rlo + "z",
        ("e" + tag + acute) * 40,
        "  a" + chr(7) + "  b " + wj + "w" * 100,
        family * 30,
        "",
    ]
    for sample in samples:
        once = clean_line(sample)
        assert clean_line(once) == once
        assert len(once) <= LINE_MAX
    assert clean_line(None) == ""


# -- the two branches that build no (or special) facts -------------------------------------


async def test_a_thing_with_a_pending_short_id_has_lines_and_no_facts(kept: FakeKept) -> None:
    """No short ID yet means nothing to put in the facts; the label is still built from lines."""
    from tests.helpers.fake_kept import PENDING

    plugin = KeptPlugin()
    plugin.bind(SettingsStore(SecretBox(KEY)))
    label = await plugin.lookup(PENDING)
    assert label.kept is None
    assert label.primary_id == "Fresh Thing"
    assert label.title  # the place path line is still there
    assert label.qr_payload == f"{BASE}/t/{PENDING}"


async def test_the_lookup_says_whether_the_item_has_facts_for_every_kind(kept: FakeKept) -> None:
    """``label_defaults.has_facts`` is the hub's own statement (not a client guess from line 3):
    true for a box, a place and a thing with its short ID, false for a thing whose ID is pending."""
    from tests.helpers.fake_kept import PENDING

    plugin = KeptPlugin()
    plugin.bind(SettingsStore(SecretBox(KEY)))
    answers = {
        "container": await plugin.lookup(BOX_CODE),
        "place": await plugin.lookup(SHELF_CODE),
        "thing": await plugin.lookup(DRILL_CODE),
        "pending thing": await plugin.lookup(PENDING),
    }
    assert {
        name: a.label_defaults.has_facts for name, a in answers.items() if a.label_defaults
    } == {
        "container": True,
        "place": True,
        "thing": True,
        "pending thing": False,
    }
    for name, answer in answers.items():
        assert answer.label_defaults is not None
        assert (answer.kept is not None) is answer.label_defaults.has_facts, name


async def test_an_unplaced_thing_has_equal_facts_from_the_lookup_and_the_webhook(
    kept: FakeKept,
) -> None:
    """Kept's API flags the Unplaced area, the webhook names it by its literal step."""
    from tests.helpers.fake_kept import DRILL

    kept.things[DRILL]["path"] = [
        {"id": "0199b0a2-0000-7000-8000-0000000000aa", "name": "Unplaced", "isUnplaced": True}
    ]
    plugin = KeptPlugin()
    plugin.bind(SettingsStore(SecretBox(KEY)))
    looked_up = await plugin.lookup(DRILL_CODE)
    raw, _lines = label_from_payload(
        KeptLabelPayload.model_validate(
            body(
                short_code=DRILL_CODE,
                kind="thing",
                name="Cordless Drill",
                path=["Home", "Unplaced"],
                details={"brand": "Acme", "model": "DR-18"},
            )
        ),
        store=None,
    )
    assert looked_up.kept is not None and raw.kept is not None
    assert looked_up.kept.place_path == ()
    assert looked_up.kept == raw.kept


async def test_the_lookup_answer_does_not_carry_the_facts(
    kept: FakeKept, plugin: KeptPlugin
) -> None:
    """Pinned: Kept prints through the server-side lookup, so a client never sends facts back.

    The facts are in ``LabelData`` (the server builds them again at print time); the lookup
    route's ``extra`` does not answer them. Task 13 or 16 changes this only on purpose.
    """
    from app.api.routes.lookup import _label_data_to_result

    label = await plugin.lookup(DRILL_CODE)
    assert label.kept is not None
    result = _label_data_to_result("kept", DRILL_CODE, label)
    assert "kept" not in result.extra
    assert "kept" not in result.model_dump(mode="json")
