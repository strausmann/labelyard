# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label: lookup lines, QR address, print defaults, structure at 62 mm (1.9.0 P4, #173).

The line rules themselves are in ``test_kept_lines.py``. All hosts, names and codes are invented.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import respx
import zxingcpp
from app.config import get_settings
from app.integrations import links
from app.integrations.kept.lines import container_lines, line_map
from app.integrations.kept.plugin import KeptPlugin
from app.schemas.content_type import ContentType, has_qr
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.schemas.sheet_print import SheetItem
from app.security.secret_box import SecretBox
from app.services.errors import WebAddressRequiredError
from app.services.layout_engine import LayoutEngine
from app.settings_store import SettingsStore
from PIL import Image

from tests.helpers.fake_kept import (
    BASE,
    BOX,
    BOX_CODE,
    DRILL,
    DRILL_CODE,
    OWNER,
    SHELF_CODE,
    TOKEN,
    FakeKept,
)

WEB = "https://kept-public.example.invalid"
KEY = b"test-secret-key-0123456789abcdef"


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


class _Settings:
    def __init__(self, values: dict[str, Any]) -> None:
        self._values = values

    def get(self, key: str) -> Any:
        return self._values.get(key, "")


# -- lookup lines -------------------------------------------------------------------------


async def test_container_label_lines(kept: FakeKept, store: SettingsStore) -> None:
    label = await plugin(store).lookup(BOX_CODE)
    # Line 1 large, line 2 medium, line 3 small: the fields qr_three_lines draws in that order.
    assert label.primary_id == "Box Cables (14 \u00d7 18 \u00d7 10 cm)"
    assert label.title == "Acme Stackbox 14"
    assert label.secondary == ("Kept 7KQ-4MZ",)
    assert label.item_name == label.primary_id
    assert OWNER not in repr(label)


async def test_place_label_lines(kept: FakeKept, store: SettingsStore) -> None:
    label = await plugin(store).lookup(SHELF_CODE)
    assert label.primary_id == "Shelf 2"
    assert label.title == "Garage"  # the path above the place; the place itself is left out
    assert label.secondary == (f"Kept {SHELF_CODE[:3]}-{SHELF_CODE[3:]}",)


async def test_thing_label_lines_show_where_it_is_and_the_code(
    kept: FakeKept, store: SettingsStore
) -> None:
    """A thing shows its full place path (ADR 0091): name, path, "Kept <code>"."""
    label = await plugin(store).lookup(DRILL_CODE)
    assert label.primary_id == "Cordless Drill"
    assert label.title == "Garage \u203a Shelf 2"
    assert label.secondary == (f"Kept {DRILL_CODE[:3]}-{DRILL_CODE[3:]}",)


async def test_a_classic_thing_label_says_in_the_last_step_as_rc2_did(
    kept: FakeKept, store: SettingsStore, async_session_factory: Any
) -> None:
    """The lookup builds the generic lines like the webhook: Classic keeps ``In <last step>``."""
    async with async_session_factory() as session:
        await store.set_many(session, {"integrations.kept.label.thing.style": "classic"})
    label = await plugin(store).lookup(DRILL_CODE)
    assert label.primary_id == "Cordless Drill"
    assert label.title == "In Shelf 2"
    assert label.secondary == (f"Kept {DRILL_CODE[:3]}-{DRILL_CODE[3:]}",)


async def test_the_lookup_maps_lines_with_the_registered_line_map(
    kept: FakeKept, store: SettingsStore
) -> None:
    label = await plugin(store).lookup(BOX)
    fields = line_map("container").apply(("a", "b", "c"))
    assert set(fields) == {"primary_id", "title", "secondary"}
    assert label.primary_id is not None and label.secondary


# -- QR address ---------------------------------------------------------------------------


async def test_qr_payload_uses_web_url_not_internal(kept: FakeKept, store: SettingsStore) -> None:
    label = await plugin(store).lookup(BOX_CODE)
    settings = _Settings({"integrations.kept.url": BASE, "integrations.kept.web_url": WEB})
    payload = links.qr_payload_for("kept", BOX_CODE, label, settings)
    assert payload == f"{WEB}/l/{BOX_CODE}"
    assert BASE not in (payload or "")


async def test_no_web_url_means_no_qr_payload_error_fixed_text(
    kept: FakeKept, store: SettingsStore
) -> None:
    label = await plugin(store).lookup(BOX_CODE)
    settings = _Settings({"integrations.kept.url": BASE, "integrations.kept.web_url": ""})
    # A read keeps working without the address: only the code is missing.
    assert links.printed_label("kept", BOX_CODE, label, settings).qr_payload is None
    with pytest.raises(WebAddressRequiredError) as caught:
        links.printable_label("kept", BOX_CODE, label, settings)
    # One fixed answer that names the setting and nothing of Kept: no address, code or token.
    assert (caught.value.status, caught.value.code) == (422, "web_address_required")
    assert "Settings > Integrations > Kept" in caught.value.message
    for secret in (BASE, TOKEN, BOX_CODE):
        assert secret not in caught.value.message + str(caught.value)
    # With the address set the same call answers the label.
    web = _Settings({"integrations.kept.url": BASE, "integrations.kept.web_url": WEB})
    assert links.printable_label("kept", BOX_CODE, label, web).qr_payload == f"{WEB}/l/{BOX_CODE}"


def test_other_apps_keep_the_internal_address_without_a_web_address() -> None:
    label = LabelData(source_app="grocy", qr_payload="http://grocy.internal.example.invalid/p/1")
    settings = _Settings({"integrations.grocy.url": "http://grocy.internal.example.invalid"})
    assert links.qr_payload_for("grocy", "1", label, settings) == label.qr_payload


# -- print defaults -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("identifier", "kind", "copies"),
    [(BOX_CODE, "container", 2), (SHELF_CODE, "place", 1), (DRILL_CODE, "thing", 1)],
)
async def test_defaults_per_kind(
    kept: FakeKept, store: SettingsStore, identifier: str, kind: str, copies: int
) -> None:
    defaults = (await plugin(store).lookup(identifier)).label_defaults
    assert defaults is not None
    assert defaults.model_dump(exclude={"sources", "note"}) == {
        "style": "kept",
        "orientation": "auto",
        "classic_content_type": "qr_three_lines",
        "classic_layout_preset": "compact",
        "copies": copies,
        "medium": "QL 62 mm continuous",
        "kind": kind,
        "has_facts": True,
    }


async def test_container_defaults_two_copies_compact_across_qr_three_lines(
    kept: FakeKept, store: SettingsStore
) -> None:
    d = (await plugin(store).lookup(BOX_CODE)).label_defaults
    assert d is not None
    assert (d.copies, d.classic_layout_preset, d.orientation, d.classic_content_type) == (
        2,
        "compact",
        "auto",
        "qr_three_lines",
    )


async def test_place_and_thing_default_one_copy(kept: FakeKept, store: SettingsStore) -> None:
    p = plugin(store)
    for identifier in (SHELF_CODE, DRILL_CODE):
        d = (await p.lookup(identifier)).label_defaults
        assert d is not None
        assert d.copies == 1


async def test_label_defaults_follow_the_registry_settings(
    kept: FakeKept, store: SettingsStore, async_session_factory: Any
) -> None:
    p = plugin(store)
    async with async_session_factory() as session:
        await store.set_many(
            session,
            {
                "integrations.kept.label.container.copies": 3,
                "integrations.kept.label.container.classic_layout_preset": "standard",
                "integrations.kept.label.thing.copies": 4,
            },
        )
    box = (await p.lookup(BOX_CODE)).label_defaults
    drill = (await p.lookup(DRILL_CODE)).label_defaults
    shelf = (await p.lookup(SHELF_CODE)).label_defaults
    assert box is not None and drill is not None and shelf is not None
    assert (box.copies, box.classic_layout_preset) == (3, "standard")
    assert drill.copies == 4
    assert shelf.copies == 1  # the other kinds keep their own defaults


@pytest.mark.parametrize("copies", [0, 11, True, "2"])
async def test_copies_setting_is_bounded(
    store: SettingsStore, async_session_factory: Any, copies: object
) -> None:
    from app.settings_store import InvalidSettingValueError

    async with async_session_factory() as session:
        with pytest.raises(InvalidSettingValueError):
            await store.set_many(session, {"integrations.kept.label.container.copies": copies})


# -- structure at 62 mm -------------------------------------------------------------------


def _bands(flags: list[bool], *, close: int = 6) -> int:
    """The runs of dark rows; gaps of up to ``close`` rows (the dot of an i) do not split one."""
    bands = 0
    gap = close + 1
    for on in flags:
        if on:
            bands += gap > close
            gap = 0
        else:
            gap += 1
    return bands


def _render_62(label: LabelData) -> Image.Image:
    d = label.label_defaults
    assert d is not None
    return LayoutEngine().render(
        62,
        ContentType(d.classic_content_type),
        label,
        orientation=None if d.orientation == "auto" else LabelOrientation(d.orientation),
        preset=QlLayoutPreset(d.classic_layout_preset),
    )


def _qr_boxes(image: Image.Image) -> list[tuple[str, int]]:
    """Text and right edge (in label pixels) of every QR code read from the label."""
    framed = Image.new("L", (image.width + 40, image.height + 40), 255)
    framed.paste(image.convert("L"), (20, 20))
    codes = zxingcpp.read_barcodes(framed, formats=zxingcpp.barcode_formats_from_str("QRCode"))
    return [(c.text, max(c.position.top_right.x, c.position.bottom_right.x) - 20) for c in codes]


async def test_container_label_renders_at_62mm_structurally(
    kept: FakeKept, store: SettingsStore
) -> None:
    """QR left, three text boxes right: compared by structure, not pixel for pixel."""
    found = await plugin(store).lookup(BOX_CODE)
    settings = _Settings({"integrations.kept.url": BASE, "integrations.kept.web_url": WEB})
    # The agreed example of #173 (a short name, so no line is wrapped) on the looked-up label.
    agreed = found.model_copy(
        update=line_map("container").apply(
            container_lines("BOX-022-001", "IKEA", "SAMLA 22 l", BOX_CODE)
        )
    )
    image = _render_62(links.printed_label("kept", BOX_CODE, agreed, settings))
    assert image.width == 696  # the 62 mm roll across: every dot of the head
    ((text, qr_right),) = _qr_boxes(image)
    assert text == f"{WEB}/l/{BOX_CODE}"
    dark = image.convert("L").point(lambda v: 255 if v < 128 else 0)

    def rows(x_from: int, x_to: int) -> list[bool]:
        """Per pixel row: is any pixel between the two columns dark?"""
        return [
            dark.crop((x_from, y, x_to, y + 1)).getbbox() is not None for y in range(image.height)
        ]

    assert _bands(rows(qr_right + 2, image.width)) == 3  # one box per line
    assert _bands(rows(0, qr_right)) == 1  # the code is one block, left of the text


async def test_the_looked_up_container_label_prints_with_its_code(
    kept: FakeKept, store: SettingsStore
) -> None:
    found = await plugin(store).lookup(BOX_CODE)
    settings = _Settings({"integrations.kept.url": BASE, "integrations.kept.web_url": WEB})
    image = _render_62(links.printed_label("kept", BOX_CODE, found, settings))
    assert [t for t, _ in _qr_boxes(image)] == [f"{WEB}/l/{BOX_CODE}"]


# -- fewer lines, long text, other consumers ----------------------------------------------


async def test_a_container_without_brand_and_model_is_drawn_by_two_lines(
    kept: FakeKept, store: SettingsStore
) -> None:
    kept.things[BOX] = {**kept.things[BOX], "brand": None, "model": None}
    label = await plugin(store).lookup(BOX_CODE)
    assert (label.primary_id, label.title, label.secondary) == (
        kept.things[BOX]["name"],
        "Kept 7KQ-4MZ",
        (),
    )
    assert label.label_defaults is not None
    assert label.label_defaults.classic_content_type == "qr_two_lines"
    # The label the defaults name is drawn without a missing-field refusal.
    settings = _Settings({"integrations.kept.url": BASE, "integrations.kept.web_url": WEB})
    image = _render_62(links.printable_label("kept", BOX_CODE, label, settings))
    assert [t for t, _ in _qr_boxes(image)] == [f"{WEB}/l/{BOX_CODE}"]


async def test_an_unplaced_thing_without_code_gets_the_content_type_that_fits(
    kept: FakeKept, store: SettingsStore
) -> None:
    kept.things[DRILL] = {**kept.things[DRILL], "path": [], "shortCode": None}
    label = await plugin(store).lookup(DRILL)
    assert (label.primary_id, label.title, label.secondary) == ("Cordless Drill", None, ())
    assert label.label_defaults is not None
    assert label.label_defaults.classic_content_type == "qr_one_line"


async def test_an_admin_who_asks_for_fewer_lines_keeps_the_setting(
    kept: FakeKept, store: SettingsStore, async_session_factory: Any
) -> None:
    async with async_session_factory() as session:
        await store.set_many(
            session, {"integrations.kept.label.container.classic_content_type": "qr_two_lines"}
        )
    defaults = (await plugin(store).lookup(BOX_CODE)).label_defaults
    assert defaults is not None
    assert defaults.classic_content_type == "qr_two_lines"  # the item has three lines


async def test_a_long_label_stays_within_62mm(kept: FakeKept, store: SettingsStore) -> None:
    long = "Heavy duty storage crate for the winter tyres, lid incl. 12345"[:60]
    assert len(long) == 60
    kept.things[BOX] = {**kept.things[BOX], "name": long, "brand": {"name": long}, "model": long}
    label = await plugin(store).lookup(BOX_CODE)
    assert label.primary_id == long  # the bound is 60 and the name has exactly 60
    settings = _Settings({"integrations.kept.url": BASE, "integrations.kept.web_url": WEB})
    image = _render_62(links.printable_label("kept", BOX_CODE, label, settings))
    assert image.width == 696
    ((_, qr_right),) = _qr_boxes(image)
    dark = image.convert("L").point(lambda v: 255 if v < 128 else 0)
    # Nothing is drawn into the last pixel column (no text cut off by the roll), one QR block,
    # at most six text bands (each of the three lines may wrap once).
    assert dark.crop((image.width - 2, 0, image.width, image.height)).getbbox() is None
    text_rows = [
        dark.crop((qr_right + 2, y, image.width, y + 1)).getbbox() is not None
        for y in range(image.height)
    ]
    assert 3 <= _bands(text_rows) <= 6
    assert image.height <= 300  # about 26 mm: it grows, but bounded (the example is 17.6 mm)


def test_the_lookup_of_a_cut_name_ends_with_an_ellipsis() -> None:
    from app.integrations.kept.lines import LINE_MAX

    assert container_lines("N" * 300, "B" * 300, None, None)[0].endswith("\u2026")
    assert all(
        len(line) <= LINE_MAX for line in container_lines("N" * 300, "B" * 300, None, "ABCDEF")
    )


# -- names where a label's title was read (M2) --------------------------------------------


def test_the_kept_diff_labels_name_the_lines_by_position() -> None:
    """A collapsed label keeps the code line in ``title``: the diff must not call it brand."""
    from app.inbox.refresh import diff_snapshots
    from app.schemas.print_request import RawLabelData

    # A container without brand and model: line 2 is the code.
    before = RawLabelData(primary_id="BOX-1", title="Kept 7KQ-4MZ")
    after = RawLabelData(primary_id="BOX-2", title="Kept 7KQ-4MD", secondary=("Extra",))
    labels = {c.field: c.label for c in diff_snapshots("kept", before, after).changes}
    assert labels == {
        "primary_id": "Name",
        "title": "Second line",
        "secondary[0]": "Third line",
    }
    # Other apps keep their own wording.
    other = {c.field: c.label for c in diff_snapshots("grocy", before, after).changes}
    assert other["title"] == "Name"


def test_purpose_and_job_title_of_a_kept_label_are_its_name() -> None:
    from app.schemas.label_data import name_and_other
    from app.sheets.print_service import default_purpose

    label = LabelData(
        source_app="kept", primary_id="BOX-022-001", title="IKEA SAMLA 22 l", secondary=("Kept 1",)
    )
    assert default_purpose(*name_and_other("kept", label.title, label.primary_id)) == "BOX-022-001"
    # The other apps keep reading the title first.
    assert name_and_other("grocy", "Oat", "7") == ("Oat", "7")


async def test_the_sheet_print_refuses_a_kept_label_without_the_web_address(
    kept: FakeKept, store: SettingsStore
) -> None:
    from app.schemas.print_request import PrintLookupRequest
    from app.schemas.sheet_print import SheetItem
    from app.sheets.errors import ItemLookupFailedError
    from app.sheets.print_service import resolve_items

    class _Lookup:
        async def lookup(self, app: str, identifier: str) -> LabelData:
            return await plugin(store).lookup(identifier)

    item = SheetItem(
        content_type=ContentType.QR_THREE_LINES,
        lookup=PrintLookupRequest(app="kept", identifier=BOX_CODE),
    )
    previous = links.bound_settings()
    try:
        links.bind_settings(_Settings({"integrations.kept.url": BASE}))
        with pytest.raises(ItemLookupFailedError) as caught:
            await resolve_items([item], _Lookup())  # type: ignore[arg-type]
        links.bind_settings(
            _Settings({"integrations.kept.url": BASE, "integrations.kept.web_url": WEB})
        )
        (resolved,) = await resolve_items([item], _Lookup())  # type: ignore[arg-type]
    finally:
        links.bind_settings(previous)
    assert (getattr(caught.value, "status", None), getattr(caught.value, "error_code", None)) == (
        422,
        "web_address_required",
    )
    assert resolved.label.qr_payload == f"{WEB}/l/{BOX_CODE}"


# -- text layouts need no web address (N2) ----------------------------------------------------


async def test_a_text_layout_prints_without_the_web_address(
    kept: FakeKept, store: SettingsStore
) -> None:
    label = await plugin(store).lookup(BOX_CODE)
    settings = _Settings({"integrations.kept.url": BASE, "integrations.kept.web_url": ""})
    for content_type in (ContentType.TEXT_ONE_LINE, ContentType.TEXT_TWO_LINES):
        printable = links.printable_label(
            "kept", BOX_CODE, label, settings, needs_qr=has_qr(content_type)
        )
        assert printable.qr_payload is None
    with pytest.raises(WebAddressRequiredError):
        links.printable_label(
            "kept", BOX_CODE, label, settings, needs_qr=has_qr(ContentType.QR_TWO_LINES)
        )


async def test_the_sheet_refusal_names_the_first_item_that_draws_a_code(
    kept: FakeKept, store: SettingsStore
) -> None:
    """Text at index 0 and a QR layout at index 1 name the same lookup: index 1 is refused."""
    from app.schemas.print_request import PrintLookupRequest
    from app.sheets.errors import ItemLookupFailedError
    from app.sheets.print_service import resolve_items

    class _Lookup:
        async def lookup(self, app: str, identifier: str) -> LabelData:
            return await plugin(store).lookup(identifier)

    lookup = PrintLookupRequest(app="kept", identifier=BOX_CODE)
    items = [
        SheetItem(content_type=ContentType.TEXT_TWO_LINES, lookup=lookup),
        SheetItem(content_type=ContentType.QR_THREE_LINES, lookup=lookup),
    ]
    previous = links.bound_settings()
    try:
        links.bind_settings(_Settings({"integrations.kept.url": BASE}))
        with pytest.raises(ItemLookupFailedError) as caught:
            await resolve_items(items, _Lookup())  # type: ignore[arg-type]
        text_only = await resolve_items(items[:1], _Lookup())  # type: ignore[arg-type]
    finally:
        links.bind_settings(previous)
    assert caught.value.error_code == "web_address_required"
    assert caught.value.detail["item_index"] == 1  # type: ignore[index]
    assert text_only[0].label.qr_payload is None
