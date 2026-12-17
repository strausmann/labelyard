# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The shared Kept label builder: one implementation for the lookup and the webhook (P5a, #489).

All hosts, names and codes are invented.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
import respx
from app.config import get_settings
from app.integrations.kept.label import (
    build_kept_facts,
    build_kept_label,
    kept_lines,
    label_defaults_for,
    label_from_payload,
    place_path_of,
    properties_of,
)
from app.integrations.kept.lines import fit_content_type, line_map
from app.integrations.kept.plugin import KeptPlugin
from app.schemas.kept_label import KeptLabelPayload
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import name_and_other
from app.schemas.print_request import RawLabelData
from app.security.secret_box import SecretBox
from app.settings_store import SettingsStore

from tests.helpers.fake_kept import (
    BASE,
    BOX,
    BOX_CODE,
    DRILL,
    DRILL_CODE,
    SHELF_CODE,
    TOKEN,
    FakeKept,
)
from tests.unit.integrations.test_kept_label_payload import body

WEB = "https://kept-public.example.invalid"
KEY = b"test-secret-key-0123456789abcdef"


class _Settings:
    def __init__(self, values: dict[str, Any]) -> None:
        self._values = values

    def get(self, key: str) -> Any:
        return self._values.get(key, "")


BOX_NAME = "Box Cables (14 \N{MULTIPLICATION SIGN} 18 \N{MULTIPLICATION SIGN} 10 cm)"
WEB_SETTINGS = _Settings({"integrations.kept.web_url": WEB})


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
def store() -> SettingsStore:
    return SettingsStore(SecretBox(KEY))


def plugin(store: SettingsStore) -> KeptPlugin:
    p = KeptPlugin()
    p.bind(store)
    return p


def payload_of(**changes: Any) -> KeptLabelPayload:
    return KeptLabelPayload.model_validate(body(**changes))


# -- the QR address -----------------------------------------------------------------------


def test_the_qr_is_the_web_address_link_whatever_label_url_says() -> None:
    hostile = payload_of(label_url="https://evil.example.invalid/l/K7D2QX")
    raw, _lines = label_from_payload(hostile, store=WEB_SETTINGS)
    assert raw.qr_payload == f"{WEB}/l/K7D2QX"
    assert "evil" not in json.dumps(raw.model_dump())


def test_without_a_web_address_the_qr_is_none() -> None:
    raw, _lines = label_from_payload(payload_of(), store=_Settings({}))
    assert raw.qr_payload is None
    assert label_from_payload(payload_of(), store=None)[0].qr_payload is None


# -- the same lines as the plugin ---------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "changes"),
    [
        (
            BOX_CODE,
            {
                "kind": "container",
                "name": BOX_NAME,
                "path": ["Home", "Garage", "Shelf 2"],
                "details": {"brand": "Acme", "model": "Stackbox 14"},
            },
        ),
        (
            SHELF_CODE,
            {"kind": "place", "name": "Shelf 2", "path": ["Home", "Garage"], "details": {}},
        ),
        (
            DRILL_CODE,
            {
                "kind": "thing",
                "name": "Cordless Drill",
                "path": ["Home", "Garage", "Shelf 2"],
                "details": {"brand": "Acme", "model": "DR-18"},
            },
        ),
    ],
    ids=["container", "place", "thing"],
)
async def test_container_place_thing_labels_equal_the_plugin_label(
    kept: FakeKept, store: SettingsStore, code: str, changes: dict[str, Any]
) -> None:
    looked_up = await plugin(store).lookup(code)
    raw, _lines = label_from_payload(payload_of(short_code=code, **changes), store=store)
    for field in ("title", "primary_id", "secondary"):
        assert getattr(raw, field) == getattr(looked_up, field)
    # by design: the lookup carries the internal link, the webhook the web-address code or none
    assert looked_up.qr_payload is not None and looked_up.qr_payload.startswith(BASE)
    assert raw.qr_payload is None


async def test_lookup_conversion_carries_item_name_and_label_defaults(
    kept: FakeKept, store: SettingsStore
) -> None:
    label = await plugin(store).lookup(BOX_CODE)
    assert label.item_name == BOX_NAME
    assert label.label_defaults is not None
    assert label.label_defaults.kind == "container"
    assert label.label_defaults.copies == 2
    assert label.label_defaults.note == "place_left_off"


async def test_lookup_conversion_keeps_every_dumped_field(
    kept: FakeKept, store: SettingsStore
) -> None:
    label = await plugin(store).lookup(DRILL_CODE)
    lines = kept_lines(
        "thing",
        name="Cordless Drill",
        brand="Acme",
        model="DR-18",
        place_path=["Garage", "Shelf 2"],
        code=DRILL_CODE,
    )
    facts = build_kept_facts(
        "thing",
        name="Cordless Drill",
        brand="Acme",
        model="DR-18",
        place_path=["Garage", "Shelf 2"],
        code=DRILL_CODE,
        style=KeptStyle.KEPT,
        orientation=None,
    )
    raw = build_kept_label("thing", lines, qr_payload=label.qr_payload, kept=facts)
    assert label.model_dump() == {"source_app": "kept", **raw.model_dump()}
    assert set(label.model_dump()) >= {"title", "primary_id", "secondary", "qr_payload", "items"}


# -- paths and lines ----------------------------------------------------------------------


def test_place_path_drops_the_location_name() -> None:
    assert place_path_of(["Home", "Garage", "Shelf 2"]) == ["Garage", "Shelf 2"]
    assert place_path_of(["Home"]) == []
    assert place_path_of([]) == []


def test_thing_label_shows_the_full_place_path() -> None:
    raw, lines = label_from_payload(payload_of(), store=WEB_SETTINGS)
    assert lines[1] == "Garage \u203a Shelf 2"
    assert raw.title == "Garage \u203a Shelf 2"
    assert raw.primary_id == "Cordless drill"
    assert raw.secondary == ("Kept K7D-2QX",)
    assert "ExampleBrand" not in json.dumps(raw.model_dump())
    assert "X200" not in json.dumps(raw.model_dump())


def test_build_kept_label_is_the_line_map_plus_the_qr() -> None:
    lines = ("Name", "Second", "Kept 3FH-T9Z")
    raw = build_kept_label("thing", lines, qr_payload="https://x.example.invalid/l/3FHT9Z")
    assert isinstance(raw, RawLabelData)
    assert raw.model_dump(exclude={"qr_payload"}) == {
        **RawLabelData().model_dump(exclude={"qr_payload"}),
        **line_map("thing").apply(lines),
    }
    assert raw.qr_payload == "https://x.example.invalid/l/3FHT9Z"


# -- content types and defaults -----------------------------------------------------------


@pytest.mark.parametrize(
    ("wanted", "lines", "expected"),
    [
        ("qr_three_lines", ("Box", "", "Kept 7KQ-4MZ"), "qr_two_lines"),  # no brand and model
        ("qr_three_lines", ("Drill", "", "Kept 3FH-T9Z"), "qr_two_lines"),  # outside any place
        ("qr_three_lines", ("a", "b", "c"), "qr_three_lines"),
        ("qr_one_line", ("a", "b", "c"), "qr_one_line"),  # a wanted type with fewer lines stays
        ("qr_two_lines", ("a", "b", "c"), "qr_two_lines"),
        ("qr_three_lines", ("a", "", ""), "qr_one_line"),
        ("qr_only", ("a", "b", "c"), "qr_only"),
    ],
)
def test_fit_content_type_table(wanted: str, lines: tuple[str, str, str], expected: str) -> None:
    assert fit_content_type(wanted, lines) == expected


def test_the_plugin_label_defaults_are_unchanged_after_the_extraction(
    store: SettingsStore,
) -> None:
    lines = ("Box", "Acme Stackbox", "Kept 7KQ-4MZ")
    defaults = label_defaults_for(store, "container", lines, has_facts=True)
    assert (defaults.classic_content_type, defaults.copies, defaults.kind) == (
        "qr_three_lines",
        2,
        "container",
    )
    assert defaults.note == "place_left_off"
    assert [(s.line, s.source) for s in defaults.sources] == [
        ("qr", "address"),
        ("line_1", "name"),
        ("line_2", "brand_model"),
        ("line_3", "code"),
    ]
    assert (
        label_defaults_for(None, "thing", ("a", "", "c"), has_facts=True).classic_content_type
        == "qr_two_lines"
    )
    assert label_defaults_for(store, "place", lines, has_facts=True).note is None


# -- the inbox snapshot -------------------------------------------------------------------


def test_snapshot_name_is_primary_id_and_the_inbox_reads_it_through_name_and_other() -> None:
    raw, _lines = label_from_payload(payload_of(), store=WEB_SETTINGS)
    assert raw.primary_id == "Cordless drill"
    assert name_and_other("kept", raw.title, raw.primary_id) == (
        "Cordless drill",
        "Garage \u203a Shelf 2",
    )


def test_snapshot_never_holds_serial_condition_lifecycle_or_purchase() -> None:
    raw, lines = label_from_payload(payload_of(), store=WEB_SETTINGS)
    text = json.dumps([raw.model_dump(), lines, properties_of(payload_of())])
    for value in ("SN-0000-EXAMPLE", "in_use", "good", "2026-01-15", "G-03", "kept.example"):
        assert value not in text


# -- rule properties ----------------------------------------------------------------------


def test_properties_table() -> None:
    props = properties_of(payload_of())
    assert props == {
        "kind": "thing",
        "type": "Power tool",
        "tags": "tools",
        "copies": 1,
        "location": "Home",
        "params": "",
    }
    assert "place_kind" not in props


def test_params_and_tags_are_empty_text_when_there_are_none() -> None:
    bare = properties_of(payload_of(params={}, details={}))
    assert bare["params"] == ""  # spec 8.1: is_not_set matches, contains does not
    assert bare["tags"] == ""
    full = properties_of(payload_of(params={"printer": "garage", "size": "s"}))
    assert full["params"] == "printer=garage; size=s"


def test_empty_type_place_kind_and_location_are_not_properties() -> None:
    props = properties_of(
        payload_of(details={"type": "", "place_kind": " "}, location={"name": ""})
    )
    for name in ("type", "place_kind", "location"):
        assert name not in props


def test_properties_with_place_kind_and_tags() -> None:
    props = properties_of(
        payload_of(kind="place", copies=3, details={"place_kind": "shelf", "tags": ["a", "b"]})
    )
    assert props["tags"] == "a, b"
    assert props["place_kind"] == "shelf"
    assert props["copies"] == 3
    assert "type" not in props


# -- a thing outside any place ------------------------------------------------------------


@pytest.mark.parametrize("kind", ["thing", "container"])
def test_a_loose_item_prints_with_two_lines(kind: str) -> None:
    """Kept sends ``["Home", "Unplaced"]`` for an item in no place (payload.test.ts:212)."""
    payload = payload_of(kind=kind, path=["Home", "Unplaced"], details={})
    assert place_path_of(payload.path, payload.kind) == []
    _raw, lines = label_from_payload(payload, store=WEB_SETTINGS)
    assert lines[1] == "" and "Unplaced" not in " ".join(lines)
    defaults = label_defaults_for(None, payload.kind, lines, has_facts=True)
    assert defaults.classic_content_type == "qr_two_lines"


def test_only_a_final_unplaced_step_of_a_thing_goes() -> None:
    assert place_path_of(["Home", "Unplaced", "Box"], "thing") == ["Unplaced", "Box"]
    assert place_path_of(["Home", "Unplaced"], "place") == ["Unplaced"]
    assert place_path_of(["Home", "Unplaced"]) == ["Unplaced"]


# -- a long QR address --------------------------------------------------------------------


def test_a_qr_payload_over_the_limit_is_dropped() -> None:
    lines = ("Name", "Second", "Kept 3FH-T9Z")
    assert build_kept_label("thing", lines, qr_payload="https://x/" + "a" * 600).qr_payload is None
    assert build_kept_label("thing", lines, qr_payload="https://x/" + "a" * 100).qr_payload


async def test_a_long_kept_address_does_not_make_the_lookup_raise(
    kept: FakeKept, store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.integrations.kept.plugin._link", lambda *_a, **_k: "https://x/" + "a" * 600
    )
    label = await plugin(store).lookup(DRILL_CODE)
    assert label.qr_payload is None
    assert label.primary_id == "Cordless Drill"


# -- lookup and webhook print the same label for a loose item -----------------------------

UNPLACED_STEP = {
    "id": "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a99",
    "name": "Unplaced",
    "kind": "place",
    "isUnplaced": True,
    "shortCode": None,
}


@pytest.mark.parametrize(
    ("thing_id", "code", "kind", "name", "details", "content_type"),
    [
        (
            DRILL,
            DRILL_CODE,
            "thing",
            "Cordless Drill",
            {"brand": "Acme", "model": "DR-18"},
            "qr_two_lines",
        ),
        (
            BOX,
            BOX_CODE,
            "container",
            BOX_NAME,
            {"brand": "Acme", "model": "Stackbox 14"},
            "qr_three_lines",  # a box label never shows its place
        ),
    ],
    ids=["thing", "container"],
)
async def test_a_loose_item_looks_up_and_prints_the_same_as_the_webhook(
    kept: FakeKept,
    store: SettingsStore,
    thing_id: str,
    code: str,
    kind: str,
    name: str,
    details: dict[str, str],
    content_type: str,
) -> None:
    """Kept's thing page ends the path of a loose item in the Unplaced area (``isUnplaced``)."""
    kept.things[thing_id]["path"] = [UNPLACED_STEP]
    looked_up = await plugin(store).lookup(code)
    payload = payload_of(
        kind=kind, short_code=code, name=name, path=["Home", "Unplaced"], details=details
    )
    raw, lines = label_from_payload(payload, store=store)
    for field in ("title", "primary_id", "secondary"):
        assert getattr(raw, field) == getattr(looked_up, field)
    assert looked_up.label_defaults is not None
    assert looked_up.label_defaults.classic_content_type == content_type
    assert (
        label_defaults_for(store, payload.kind, lines, has_facts=True).classic_content_type
        == content_type
    )
    assert "Unplaced" not in repr(looked_up)


async def test_the_unplaced_area_is_dropped_by_its_flag_not_its_name(
    kept: FakeKept, store: SettingsStore
) -> None:
    kept.things[DRILL]["path"] = [{**UNPLACED_STEP, "name": "Nicht zugeordnet"}]
    label = await plugin(store).lookup(DRILL_CODE)
    assert label.title == f"Kept {DRILL_CODE[:3]}-{DRILL_CODE[3:]}"  # no "In ..." line
    assert label.secondary == ()
    assert "Nicht" not in repr(label)
