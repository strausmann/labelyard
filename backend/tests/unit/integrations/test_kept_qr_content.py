# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the QR of a Kept label holds per medium, and where a web address is needed
(1.9.0 P5b, #551, ADR 0090). Pure functions plus the rendered bare code.

Every host, code and name is invented.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.integrations.kept.label import kept_qr_content, needs_web_address
from app.integrations.kept.styles import resolve_variant
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import ClassicLayout, KeptFacts
from app.services.kept_label import medium_for_tape, render_kept_label
from app.services.kept_label.draw import build_code_qr

from tests.unit.services.kept_label.conftest import CODE, facts

WEB = "https://kept.example.invalid"
KEPT = ContentType.KEPT_LABEL


class Store:
    """A settings store that holds the web address (or none)."""

    def __init__(self, web: str = WEB) -> None:
        self._web = web

    def get(self, key: str) -> Any:
        return self._web if key == "integrations.kept.web_url" else ""


def _variant(tape_mm: int, style: KeptStyle = KeptStyle.KEPT):
    kept = facts(style=style)
    return resolve_variant(kept.style, kept.orientation, kept.kind, medium_for_tape(tape_mm))


def _read(image):
    import zxingcpp
    from PIL import Image

    gray = image.convert("L")
    framed = Image.new("L", (gray.width + 40, gray.height + 40), 255)
    framed.paste(gray, (20, 20))
    return zxingcpp.read_barcodes(framed, formats=zxingcpp.barcode_formats_from_str("QRCode"))


# --- the payload ---------------------------------------------------------------------------------


def test_the_address_variant_carries_the_address() -> None:
    assert kept_qr_content(_variant(24), CODE, Store()) == f"{WEB}/l/{CODE}"


def test_the_address_variant_without_a_web_address_has_no_payload() -> None:
    assert kept_qr_content(_variant(24), CODE, Store("")) is None


def test_the_short_code_variant_carries_the_six_character_code() -> None:
    assert _variant(9).qr == "short_code"
    assert kept_qr_content(_variant(9), CODE, Store("")) == CODE
    assert kept_qr_content(_variant(6), CODE, None) == CODE


def test_a_text_only_variant_carries_nothing() -> None:
    assert _variant(4).qr == "none"
    assert kept_qr_content(_variant(4), CODE, Store()) is None


def test_the_payload_label_url_is_never_used() -> None:
    """The delivery's own ``label_url`` names an address; the label is built from the stored web
    address and the code (spec 8.3), so a hostile ``label_url`` changes nothing."""
    import json
    from pathlib import Path

    from app.integrations.kept.label import label_from_payload
    from app.schemas.kept_label import KeptLabelPayload

    raw = json.loads(
        (Path(__file__).parents[2] / "fixtures" / "kept_label_test_delivery.json").read_text()
    )
    raw["label_url"] = "https://evil.example.invalid/l/OTHER1"
    label, _ = label_from_payload(KeptLabelPayload.model_validate(raw), store=Store())
    assert label.qr_payload == f"{WEB}/l/K7D2QX"
    assert "evil" not in json.dumps(label.model_dump(mode="json"))


@pytest.mark.parametrize(
    "caller_text", ["hello world", "K7D", "https://x.invalid/t/not-a-code", ""]
)
def test_a_bare_code_is_never_caller_text(caller_text: str) -> None:
    """The short-code payload is the folded code or nothing; text a caller made up is not it."""
    assert kept_qr_content(_variant(9), caller_text, Store()) is None


def test_the_bare_code_is_the_six_character_code_and_encodes_as_version_1() -> None:
    rendered = render_kept_label(facts(), None, medium_for_tape(9))
    assert rendered.variant.qr == "short_code"
    found = _read(rendered.image)
    assert [r.text for r in found] == [CODE]
    assert build_code_qr(CODE, 2).modules == 21  # version 1


# --- where an address is needed -----------------------------------------------------------------


@pytest.mark.parametrize("tape_mm", [9, 6, 4])
def test_the_narrow_tapes_need_no_address_for_the_kept_style(tape_mm: int) -> None:
    assert needs_web_address(KEPT, facts(), tape_mm) is False


@pytest.mark.parametrize("tape_mm", [12, 18, 24, 62, 29])
def test_the_wider_media_need_the_address_for_the_kept_style(tape_mm: int) -> None:
    assert needs_web_address(KEPT, facts(), tape_mm) is True


def test_a_medium_without_kept_variants_follows_the_plain_content_type() -> None:
    """QL 102 draws the plain label (qr_three_lines), which has a QR code."""
    assert needs_web_address(KEPT, facts(), 102) is True


@pytest.mark.parametrize("tape_mm", [102, 62, 24, 18, 12])
def test_classic_asks_for_the_address_wherever_it_draws(tape_mm: int) -> None:
    kept = facts(style=KeptStyle.CLASSIC, classic=ClassicLayout(content_type="qr_three_lines"))
    assert needs_web_address(KEPT, kept, tape_mm) is True


@pytest.mark.parametrize("tape_mm", [9, 6, 4])
def test_classic_on_the_narrow_tapes_follows_the_kept_style(tape_mm: int) -> None:
    kept = facts(style=KeptStyle.CLASSIC, classic=ClassicLayout(content_type="qr_three_lines"))
    assert needs_web_address(KEPT, kept, tape_mm) is False


def test_classic_on_12_mm_tape_never_uses_the_bare_code() -> None:
    kept = facts(style=KeptStyle.CLASSIC, classic=ClassicLayout(content_type="qr_three_lines"))
    variant = resolve_variant(kept.style, kept.orientation, kept.kind, medium_for_tape(12))
    assert variant.qr == "address"
    assert kept_qr_content(variant, CODE, Store("")) is None


def test_a_non_kept_content_type_follows_has_qr() -> None:
    assert needs_web_address(ContentType.QR_ONLY, None, 24) is True
    assert needs_web_address(ContentType.TEXT_TWO_LINES, None, 24) is False
    assert needs_web_address(ContentType.QR_ONLY, None, None) is True


def test_a_kept_label_without_facts_needs_nothing_yet() -> None:
    """The renderer refuses the missing facts; the address check is not its job."""
    assert needs_web_address(KEPT, None, 24) is False


def test_without_a_tape_the_address_is_needed_when_any_tape_needs_it() -> None:
    assert needs_web_address(KEPT, facts(), None) is True


def test_the_facts_type_is_the_one_the_check_reads() -> None:
    assert isinstance(facts(), KeptFacts)


def test_an_inbox_line_with_a_kept_style_layout_asks_the_variants_of_that_style() -> None:
    """With no printer known, a ``kept_style`` line needs the address when a variant of its style
    on any tape does (every style has one on QL 62); a content type layout is its own."""
    from types import SimpleNamespace

    from app.inbox.resolve import _line_needs_address
    from app.schemas.label_data import LabelData

    label = LabelData(source_app="kept", kept=facts(), qr_payload=None)
    styled = SimpleNamespace(layout={"kind": "kept_style", "style": "name_first"})
    text = SimpleNamespace(layout={"kind": "content_type", "content_type": "text_two_lines"})
    qr = SimpleNamespace(layout={"kind": "content_type", "content_type": "qr_two_lines"})
    assert _line_needs_address(styled, label) is True  # type: ignore[arg-type]
    assert _line_needs_address(text, label) is False  # type: ignore[arg-type]
    assert _line_needs_address(qr, label) is True  # type: ignore[arg-type]
