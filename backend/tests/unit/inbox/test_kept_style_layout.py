# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ``kept_style`` layout kind and the one label of a Kept item (1.9.0 P5b, #551, Task 13).

The layout of a line or a decision replaces the style and the direction of the facts on every
print path; the rule source offers styles instead of generic layouts; a Kept item without facts
prints its generic label; the lookup, the webhook, the rule tester and the cart build one label.
Every name, code and host is invented.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
import respx  # noqa: F401  (the lookup fixtures below mock Kept)
from app.inbox.claims import ClaimedLine
from app.inbox.layouts import (
    LAYOUT_KINDS,
    InvalidLayoutError,
    validate_layout,
)
from app.inbox.resolve import ResolvedLine
from app.inbox.rules import Decision, ResolvedDecision, preset_default
from app.inbox.sheet_plan import expand_lines
from app.inbox.snapshot import to_snapshot
from app.inbox.sources import RULE_SOURCES, _kept_preview
from app.integrations.kept.label import (
    KeptDefaults,
    apply_kept_layout,
    decision_content_type,
    kept_defaults_of,
    label_defaults_for,
    label_from_payload,
    park_layout,
    print_form,
)
from app.schemas.content_type import ContentType
from app.schemas.kept_label import KeptLabelPayload
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import ClassicLayout, LabelData
from app.schemas.label_layout import LabelOrientation
from app.schemas.print_request import RawLabelData
from app.services.layout_engine import LayoutEngine

from tests.helpers.fake_kept import BOX_CODE
from tests.unit.integrations.test_kept_label_facts import (  # noqa: F401
    BOX_NAME,
    _env,
    kept,
    plugin,
)
from tests.unit.integrations.test_kept_label_payload import body
from tests.unit.services.kept_label.conftest import ADDRESS, facts

ACROSS = LabelOrientation.ACROSS
ALONG = LabelOrientation.ALONG
SIX = ["kept", "name_first", "headline", "kind_bar", "tower", "classic"]
DEFAULTS = KeptDefaults(
    KeptStyle.KEPT, None, ClassicLayout(content_type="qr_three_lines", layout_preset="compact")
)
WEB = "https://kept.example.invalid"


class _Store:
    """The settings the Kept builders read: a dict with the registry defaults behind it."""

    def __init__(self, **values: Any) -> None:
        self._values = {f"integrations.kept.{k.replace('__', '.')}": v for k, v in values.items()}
        self._values.setdefault("integrations.kept.web_url", WEB)

    def get(self, key: str) -> Any:
        from app.settings_store.registry import SETTINGS

        return self._values.get(key, SETTINGS[key].default if key in SETTINGS else None)


def _label(**changes: Any) -> RawLabelData:
    return RawLabelData(
        primary_id="Cordless drill",
        title="Basement, Workshop",
        secondary=("Kept K7D-2QX",),
        qr_payload=ADDRESS,
        kept=facts(**changes),
    )


# -- the registered kind and its validation --------------------------------------------------


def test_the_kept_style_kind_is_registered_beside_the_content_type_kind() -> None:
    assert set(LAYOUT_KINDS) == {"content_type", "kept_style"}
    assert validate_layout({"kind": "kept_style", "style": "tower", "orientation": "across"}) == {
        "kind": "kept_style",
        "style": "tower",
        "orientation": "across",
    }


@pytest.mark.parametrize(
    "layout",
    [
        {"kind": "kept_style", "style": "gone"},
        {"kind": "kept_style"},
        {"kind": "kept_style", "style": "kept", "orientation": "diagonal"},
        {"kind": "kept_style", "style": "kept", "content_type": "qr_only"},
        {"kind": "kept_style", "style": "classic", "classic": {"content_type": "nope"}},
        {
            "kind": "kept_style",
            "style": "classic",
            "classic": {"content_type": "qr_only", "layout_preset": "huge"},
        },
    ],
)
def test_kept_style_unknown_value_is_422(layout: dict[str, Any]) -> None:
    with pytest.raises(InvalidLayoutError) as refused:
        validate_layout(layout)
    assert (refused.value.status, refused.value.error_code) == (422, "invalid_request")


def test_a_classic_block_with_another_style_is_422() -> None:
    with pytest.raises(InvalidLayoutError):
        validate_layout(
            {"kind": "kept_style", "style": "tower", "classic": {"content_type": "qr_only"}}
        )


# -- the layout over the facts ---------------------------------------------------------------


def test_a_classic_layout_carries_its_content_type_and_preset_and_wins_over_the_defaults() -> None:
    layout = {
        "kind": "kept_style",
        "style": "classic",
        "orientation": "along",
        "classic": {"content_type": "qr_two_lines", "layout_preset": "small_qr"},
    }
    applied = apply_kept_layout(facts(), layout, DEFAULTS)
    assert applied.style is KeptStyle.CLASSIC and applied.orientation is ALONG
    assert applied.classic == ClassicLayout(content_type="qr_two_lines", layout_preset="small_qr")


def test_a_classic_layout_without_a_classic_block_takes_the_kinds_classic_defaults() -> None:
    kind_defaults = KeptDefaults(
        KeptStyle.KEPT, None, ClassicLayout(content_type="qr_one_line", layout_preset="standard")
    )
    applied = apply_kept_layout(facts(), {"kind": "kept_style", "style": "classic"}, kind_defaults)
    assert applied.classic == ClassicLayout(content_type="qr_one_line", layout_preset="standard")


def test_a_non_classic_style_drops_classic() -> None:
    carrying = facts(
        style=KeptStyle.CLASSIC,
        classic=ClassicLayout(content_type="qr_two_lines", layout_preset="compact"),
    )
    applied = apply_kept_layout(carrying, {"kind": "kept_style", "style": "tower"}, DEFAULTS)
    assert applied.style is KeptStyle.TOWER and applied.classic is None


def test_a_decision_without_a_layout_uses_the_kinds_style_and_direction() -> None:
    store = _Store(label__thing__style="tower", label__thing__orientation="along")
    form, label = print_form(None, _label(), store)
    assert form is ContentType.KEPT_LABEL
    assert label.kept is not None
    assert (label.kept.style, label.kept.orientation) == (KeptStyle.TOWER, ALONG)


def test_the_layout_of_a_line_wins_over_the_kinds_style_and_the_facts() -> None:
    store = _Store(label__thing__style="tower")
    layout = {"kind": "kept_style", "style": "name_first", "orientation": "across"}
    form, label = print_form(layout, _label(style=KeptStyle.HEADLINE), store)
    assert form is ContentType.KEPT_LABEL and label.kept is not None
    assert (label.kept.style, label.kept.orientation) == (KeptStyle.NAME_FIRST, ACROSS)


# -- what a line prints with ----------------------------------------------------------------


def test_an_item_without_facts_prints_its_generic_label() -> None:
    """A thing whose short ID is pending, a legacy line: lines only, never a 422."""
    layout = {"kind": "kept_style", "style": "kept"}
    three = RawLabelData(primary_id="Drill", title="Garage", secondary=("Kept K7D-2QX",))
    two = RawLabelData(primary_id="Drill", title="Garage")
    assert print_form(layout, three, None)[0] is ContentType.QR_THREE_LINES
    assert print_form(layout, two, None)[0] is ContentType.QR_TWO_LINES
    assert print_form(None, three, None)[0] is ContentType.QR_THREE_LINES
    # A Classic layout that names its content type keeps a shorter one, and fits a longer one to
    # the lines the item has.
    shorter = {
        "kind": "kept_style",
        "style": "classic",
        "classic": {"content_type": "qr_one_line"},
    }
    longer = {**shorter, "classic": {"content_type": "qr_three_lines"}}
    assert print_form(shorter, three, None)[0] is ContentType.QR_ONE_LINE
    assert print_form(longer, two, None)[0] is ContentType.QR_TWO_LINES


def test_a_line_with_a_stored_generic_layout_still_prints_as_stored() -> None:
    stored = {"kind": "content_type", "content_type": "qr_two_lines"}
    label = _label()
    form, printed = print_form(stored, label, _Store())
    assert form is ContentType.QR_TWO_LINES
    assert printed == label  # the facts are not touched: the generic path ignores them


def test_the_decisions_content_type_follows_the_layout_and_the_facts() -> None:
    defaults = label_defaults_for(
        None, "thing", ("Drill", "Garage", "Kept K7D-2QX"), has_facts=True
    )
    lines = ("Drill", "Garage", "Kept K7D-2QX")
    stored = {"kind": "content_type", "content_type": "qr_two_lines"}
    assert decision_content_type(stored, lines, defaults, facts()) == "qr_two_lines"
    assert decision_content_type(None, lines, defaults, facts()) == "kept_label"
    style = {"kind": "kept_style", "style": "tower"}
    assert decision_content_type(style, lines, defaults, facts()) == "kept_label"
    assert decision_content_type(style, lines, defaults, None) == "qr_three_lines"


def test_a_parked_line_stores_the_kept_style_layout_and_the_facts() -> None:
    store = _Store(label__thing__style="headline", label__thing__orientation="across")
    kind_defaults = kept_defaults_of(store, "thing")
    assert park_layout(None, facts(), kind_defaults) == {
        "kind": "kept_style",
        "style": "headline",
        "orientation": "across",
    }
    chosen = {"kind": "kept_style", "style": "classic", "classic": {"content_type": "qr_only"}}
    assert park_layout(chosen, facts(), kind_defaults) == {
        "kind": "kept_style",
        "style": "classic",
        "orientation": "across",  # the kind's direction, frozen
        "classic": {"content_type": "qr_only", "layout_preset": "compact"},
    }
    stored = {"kind": "content_type", "content_type": "qr_two_lines"}
    assert park_layout(stored, facts(), kind_defaults) == stored
    assert park_layout(None, None, kind_defaults) is None  # no facts: the generic layout is used


# -- the rule source ------------------------------------------------------------------------


def test_the_rule_source_kept_offers_only_styles_and_the_rules_read_says_so() -> None:
    source = RULE_SOURCES["kept"]
    assert source.layout_kind == "kept_style"
    assert list(source.styles) == SIX
    assert source.content_types == ()
    default = preset_default(source)
    assert default.layout is None  # the kind's own style and direction


def test_another_source_still_offers_its_generic_layouts() -> None:
    grocy = RULE_SOURCES["grocy"]
    assert grocy.layout_kind == "content_type"
    assert grocy.styles == ()
    assert grocy.content_types
    assert preset_default(grocy).layout == {
        "kind": "content_type",
        "content_type": grocy.content_types[0],
    }


def test_the_tester_offers_a_style_to_kept_only() -> None:
    from app.inbox.rule_tester import _layout_offered

    style = {"kind": "kept_style", "style": "tower"}
    generic = {"kind": "content_type", "content_type": "qr_three_lines"}
    assert _layout_offered(RULE_SOURCES["kept"], style)
    assert _layout_offered(RULE_SOURCES["kept"], None)  # the kind's own style
    assert not _layout_offered(RULE_SOURCES["grocy"], None)
    assert not _layout_offered(RULE_SOURCES["kept"], generic)
    assert not _layout_offered(RULE_SOURCES["grocy"], style)
    assert _layout_offered(RULE_SOURCES["grocy"], generic | {"content_type": "qr_only"})


# -- the cart plans a sheet -----------------------------------------------------------------


def _cart_line(layout: dict[str, Any], label: RawLabelData) -> ResolvedLine:
    line = ClaimedLine(
        id=uuid4(),
        version=1,
        kind="label",
        source_app="kept",
        item_ref="K7D2QX",
        layout=layout,
        copies=2,
        snapshot=label.model_dump(mode="json"),
        refreshable=False,
        snapshot_complete=True,
        image_id=None,
        medium_key=None,
    )
    data = LabelData(source_app="kept", **label.model_dump())
    return ResolvedLine(line, data, "stored")


def test_a_kept_style_line_plans_a_sheet() -> None:
    layout = {"kind": "kept_style", "style": "headline", "orientation": "across"}
    items = expand_lines([_cart_line(layout, _label())])
    assert [i.content_type for i in items] == [ContentType.KEPT_LABEL] * 2
    assert items[0].data is not None and items[0].data.kept is not None
    assert items[0].data.kept.style is KeptStyle.HEADLINE
    assert items[0].data.kept.orientation is ACROSS


def test_a_kept_style_line_without_facts_plans_a_sheet_with_its_generic_label() -> None:
    bare = RawLabelData(primary_id="Drill", title="Garage", secondary=("Kept K7D-2QX",))
    items = expand_lines([_cart_line({"kind": "kept_style", "style": "tower"}, bare)])
    assert [i.content_type for i in items] == [ContentType.QR_THREE_LINES] * 2


# -- one label for the lookup, the webhook, the tester and the cart -------------------------


def _drawn(content_type: ContentType, label: RawLabelData | LabelData) -> bytes:
    fields = {**label.model_dump(), "source_app": "kept", "qr_payload": ADDRESS}
    # the address is the web address everywhere (ADR 0033): one value for every entry point
    return LayoutEngine().render(62, content_type, LabelData(**fields)).tobytes()


async def test_lookup_webhook_tester_and_cart_print_the_same_label_for_the_same_item(
    kept: Any,  # noqa: F811
    plugin: Any,  # noqa: F811
) -> None:
    payload = KeptLabelPayload.model_validate(
        body(
            short_code=BOX_CODE,
            kind="container",
            name=BOX_NAME,
            path=["Home", "Garage", "Shelf 2"],
            details={"brand": "Acme", "model": "Stackbox 14"},
        )
    )
    store = _Store()

    looked_up = await plugin.lookup(BOX_CODE)
    webhook, lines = label_from_payload(payload, store=store)
    tested = _kept_preview(
        payload, ResolvedDecision("inbox", None, None, None, "printer_default", 1), store, 62
    ).label
    assert tested is not None
    parked = to_snapshot(webhook).model_copy(update={"qr_payload": None})
    cart_layout = park_layout(None, webhook.kept, kept_defaults_of(store, "container"))
    cart_form, cart = print_form(cart_layout, parked, store)

    forms = [
        print_form(None, looked_up, store),
        print_form(None, webhook, store),
        print_form(None, tested, store),
        (cart_form, cart),
    ]
    assert {f for f, _ in forms} == {ContentType.KEPT_LABEL}
    drawn = {_drawn(f, label) for f, label in forms}
    assert len(drawn) == 1
    defaults = label_defaults_for(store, "container", lines, has_facts=True)
    assert decision_content_type(None, lines, defaults, cart.kept) == "kept_label"


def test_a_decision_of_the_default_is_a_decision() -> None:
    """The default decision of the preset parses (a layout of ``None`` is allowed)."""
    assert Decision.model_validate(preset_default(RULE_SOURCES["kept"]).model_dump()).layout is None


def test_a_line_added_without_a_layout_takes_the_kinds_style_and_direction() -> None:
    """The inbox add route fills the layout from the lookup's defaults: a style, not a type."""
    from app.api.routes.inbox import _default_layout

    store = _Store(
        label__thing__style="classic",
        label__thing__orientation="along",
        label__thing__classic_content_type="qr_two_lines",
        label__thing__classic_layout_preset="small_qr",
    )
    defaults = label_defaults_for(
        store, "thing", ("Drill", "Garage", "Kept K7D-2QX"), has_facts=True
    )
    found = LabelData(source_app="kept", kept=facts())
    assert _default_layout(defaults, found) == {
        "kind": "kept_style",
        "style": "classic",
        "orientation": "along",
        "classic": {"content_type": "qr_two_lines", "layout_preset": "small_qr"},
    }
    without = LabelData(source_app="kept")  # a short ID still pending: no facts
    assert _default_layout(defaults, without) == {
        "kind": "content_type",
        "content_type": "qr_two_lines",
    }
    assert _default_layout(defaults, None)["kind"] == "content_type"


def test_a_classic_webhook_label_is_the_rc2_label() -> None:
    """Review focus 6: a migrated install (style Classic) prints the rc.2 label, byte for byte, by
    the same route a fresh install takes: the layout None of the preset, the kind's style."""
    from tests.unit.services.kept_label import rc2_reference as rc2

    payload = KeptLabelPayload.model_validate(body(kind="thing"))  # Home / Garage / Shelf 2
    store = _Store(label__thing__style="classic", label__thing__classic_content_type="qr_two_lines")
    label, _lines = label_from_payload(payload, store=store)
    form, printed = print_form(None, label, store)
    assert form is ContentType.KEPT_LABEL
    assert printed.kept is not None and printed.kept.style is KeptStyle.CLASSIC
    drawn = LayoutEngine().render(62, form, LabelData(source_app="kept", **printed.model_dump()))
    want = rc2.rc2_label(
        62,
        "thing",
        name=payload.name,
        place_path=("Garage", "Shelf 2"),
        code=payload.short_code,
        qr=str(printed.qr_payload),
        wanted="qr_two_lines",
    )
    assert drawn.tobytes() == want.tobytes()


def test_an_absent_orientation_is_the_kinds_direction_and_only_auto_is_automatic() -> None:
    along = KeptDefaults(KeptStyle.KEPT, ALONG)
    absent = apply_kept_layout(facts(), {"kind": "kept_style", "style": "tower"}, along)
    assert absent.orientation is ALONG
    auto = apply_kept_layout(
        facts(), {"kind": "kept_style", "style": "tower", "orientation": "auto"}, along
    )
    assert auto.orientation is None
    chosen = apply_kept_layout(
        facts(), {"kind": "kept_style", "style": "tower", "orientation": "across"}, along
    )
    assert chosen.orientation is ACROSS


def test_a_parked_layout_freezes_the_direction_it_prints_with() -> None:
    """``auto`` is written out, so a later change of the kind's direction does not move the line."""
    kind_defaults = KeptDefaults(KeptStyle.KEPT, None)
    assert park_layout(None, facts(), kind_defaults) == {
        "kind": "kept_style",
        "style": "kept",
        "orientation": "auto",
    }
