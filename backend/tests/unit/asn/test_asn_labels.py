# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN label and its cell design (1.9.0 P4, #151, Task 28a; spec 10.1, mockups p4-07a/c).

The design is decided by measurement, and these tests are the measurement: the payload lengths of
real texts, the QR version they need, the module size in dots at 300 and 600 dpi in the 25.4 x 10 mm
cell, against ``sheet_min_module_px`` (3 dots at 300 dpi, 6 at 600: 0.25 mm). The floor is kept; a
label that would need less is refused, never drawn smaller. Every render is read back with the
reader Paperless uses (zxing-cpp), so what is asserted is what a scan would see.
"""

from __future__ import annotations

import ast
import os
import socket
from pathlib import Path
from typing import Any, Literal

import pytest
import zxingcpp
from app.asn.labels import (
    QUIET_LEAST,
    QUIET_PREFERRED,
    SAFE_INSET_MM,
    AsnLabelDoesNotFitError,
    asn_cell_fits,
    asn_label,
    plan_cell,
    render_asn_cell,
)
from app.models.asn import AsnSeries
from app.schemas.asn import ConnectionView
from app.sheets.cell_render import box_px, qr_edge_px, sheet_min_module_px
from PIL import Image

LABEL_MM = (25.4, 10.0)  # the A4 189-up cell (L4731REV)
DPIS = (300, 600)

#: The texts the measurement is made on: the two of the spec, the longest the series rules allow
#: with a marker and the widest padding, and the longest the settings allow at all (a prefix of 32
#: characters, an 8 letter marker, 10 digits), in capitals and with a lower-case prefix.
TEXTS = {
    "short": "ASN00107",
    "marker": "ASN-GEM-20107",
    "marker_wide": "ASN-ABCDEFGH-0000020107",
    "longest_upper": "P" * 32 + "-ABCDEFGH-4294967295",
    "longest_lower": "p" * 32 + "-ABCDEFGH-4294967295",
}


def cell(dpi: int) -> tuple[int, int]:
    return box_px(*LABEL_MM, dpi)


def _connection(prefix: str = "ASN") -> ConnectionView:
    return ConnectionView(
        id="archive", name="Archive", prefix=prefix, state="connected", series_count=1
    )


def _series(marker: str = "", padding: int = 5) -> AsnSeries:
    return AsnSeries(
        connection_id="archive", name="S", marker=marker, range_from=1, range_to=999999,
        padding=padding,
    )  # fmt: skip


def _label(text: str) -> Any:
    from app.schemas.label_data import LabelData

    return LabelData(source_app="paperless-asn", primary_id=text, qr_payload=text)


def _decode(image: Image.Image, *, frame: int = 0) -> list[str]:
    """The QR texts of a rendered cell; ``frame`` dots of white paper around it (0: the cell's edge
    is the image's edge, the hardest case for the quiet zone)."""
    gray = image.convert("L")
    if frame:
        framed = Image.new("L", (gray.width + 2 * frame, gray.height + 2 * frame), 255)
        framed.paste(gray, (frame, frame))
        gray = framed
    reader = zxingcpp.read_barcodes(gray, formats=zxingcpp.barcode_formats_from_str("QRCode"))
    return [r.text for r in reader]


# ---------------------------------------------------------------------------- the text
def test_asn_label_text_and_qr_are_instance_prefix_marker_and_padded_number() -> None:
    plain = asn_label(_connection("ASN"), _series(), 107)
    assert (plain.primary_id, plain.qr_payload) == ("ASN00107", "ASN00107")
    marked = asn_label(_connection("ASN"), _series("GEM", 5), 20107)
    assert (marked.primary_id, marked.qr_payload) == ("ASN-GEM-20107", "ASN-GEM-20107")
    wide = asn_label(_connection("ASN"), _series("GEM", 10), 7)
    assert wide.qr_payload == "ASN-GEM-0000000007"
    other = asn_label(_connection("AS1"), _series(), 42)  # a digit in the instance prefix is fine
    assert other.qr_payload == "AS100042"
    assert plain.source_app == "paperless-asn"


def test_the_label_starts_with_the_instance_prefix_of_the_connection() -> None:
    assert asn_label(_connection("PAPER"), _series("AB"), 1).qr_payload.startswith("PAPER-AB-")  # type: ignore[union-attr]


def test_no_qr_is_fetched_from_an_external_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rendered locally: any network use fails the test."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the ASN label must not touch the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    for dpi in DPIS:
        w, h = cell(dpi)
        assert _decode(render_asn_cell(_label("ASN-GEM-20107"), width_px=w, height_px=h, dpi=dpi))


def test_the_cell_design_imports_nothing_from_kept_label() -> None:
    source = Path(__file__).parents[3] / "app" / "asn" / "labels.py"
    imported: list[str] = []
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
        elif isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
    assert not [m for m in imported if "kept_label" in m], imported


# ------------------------------------------------------------------------------ the measurement
#: ``(dpi, text key) -> (QR version, dots per module, quiet modules)``, or ``None`` when the label
#: is refused. Measured with ``plan_cell`` on the 25.4 x 10 mm label less the 0.5 mm inset
#: (288 x 106 dots at 300 dpi, 576 x 213 at 600); see the task report for the table with
#: millimetres. The generic content box (22.5 x 7.1 mm) gives 2 dots at 300 dpi and 5 at 600 for
#: version 1, both below the floor.
MEASURED: dict[tuple[int, str], tuple[int, int, int, int] | Literal["qr", "text"]] = {
    # (version, dots per module, quiet modules, lines of text) or the reason it is refused
    (300, "short"): (1, 3, 4, 1),
    (300, "marker"): (1, 3, 4, 2),
    (300, "marker_wide"): (2, 3, 4, 3),
    (300, "longest_upper"): "text",  # a 32 character prefix cannot be set at 1.6 mm cap height
    (300, "longest_lower"): "qr",  # lower case is byte mode: version 4, 2 dots a module
    (600, "short"): (1, 7, 4, 1),
    (600, "marker"): (1, 7, 4, 2),
    (600, "marker_wide"): (2, 6, 4, 3),
    (600, "longest_upper"): "text",
    (600, "longest_lower"): "qr",
}


@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize("key", list(TEXTS))
def test_the_measured_design_of_every_text(dpi: int, key: str) -> None:
    w, h = cell(dpi)
    want = MEASURED[(dpi, key)]
    if isinstance(want, str):
        with pytest.raises(AsnLabelDoesNotFitError) as refused:
            plan_cell(TEXTS[key], w, h, dpi)
        assert refused.value.reason == want
        return
    plan = plan_cell(TEXTS[key], w, h, dpi)
    assert (plan.version, plan.module_px, plan.quiet_modules, len(plan.lines)) == want


@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize("tail", ["00107", "-GEM-20107", "-ABCDEFGH-0000020107"])
def test_a_prefix_of_up_to_ten_characters_fits_every_series_shape(dpi: int, tail: str) -> None:
    """The measured reach of the text: a prefix of ten capitals with any marker and padding is
    drawn at both resolutions (the settings allow 32; the longer ones are refused, never cut)."""
    w, h = cell(dpi)
    assert asn_cell_fits("P" * 10 + tail, w, h, dpi)


@pytest.mark.parametrize("dpi", DPIS)
def test_the_generic_content_box_could_not_hold_even_the_smallest_symbol(dpi: int) -> None:
    """Why the cell has a design of its own: in the content box of the generic QR types (the label
    less 1.0 mm plus 0.3 of the 1.5 mm corner radius, 7.1 mm high) version 1 is below the floor."""
    edge = qr_edge_px(22.5, 7.1, dpi)
    assert edge // (17 + 4 + 8) < sheet_min_module_px(dpi)


@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize("key", list(TEXTS))
def test_the_module_floor_is_never_lowered(dpi: int, key: str) -> None:
    w, h = cell(dpi)
    if not asn_cell_fits(TEXTS[key], w, h, dpi):
        return  # refused: never drawn smaller
    plan = plan_cell(TEXTS[key], w, h, dpi)
    assert plan.module_px >= sheet_min_module_px(dpi)
    assert plan.quiet_modules in (QUIET_PREFERRED, QUIET_LEAST)


@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize("height_mm", [5.0, 6.0, 7.0, 7.5, 8.0, 9.0, 10.0, 12.0, 15.0])
@pytest.mark.parametrize("key", ["short", "marker", "marker_wide"])
def test_whatever_the_cell_height_an_accepted_label_meets_the_floor(
    dpi: int, height_mm: float, key: str
) -> None:
    """The floor is a property of the design, not of one cell: wherever a label is accepted its
    module is at least ``sheet_min_module_px``, and where it would not be, it is refused."""
    w, h = box_px(25.4, height_mm, dpi)
    if asn_cell_fits(TEXTS[key], w, h, dpi):
        assert plan_cell(TEXTS[key], w, h, dpi).module_px >= sheet_min_module_px(dpi)


def test_the_floor_is_met_at_300_dpi_for_the_texts_the_series_rules_allow() -> None:
    """The preference of the design: no 600 dpi print needed for any realistic label."""
    w, h = cell(300)
    for key in ("short", "marker", "marker_wide"):
        assert plan_cell(TEXTS[key], w, h, 300).module_px >= 3, key


def test_the_largest_text_in_lower_case_is_refused_and_the_job_can_ask_first() -> None:
    for dpi in DPIS:
        w, h = cell(dpi)
        assert not asn_cell_fits(TEXTS["longest_lower"], w, h, dpi)
        with pytest.raises(AsnLabelDoesNotFitError, match="does not fit"):
            render_asn_cell(_label(TEXTS["longest_lower"]), width_px=w, height_px=h, dpi=dpi)


def test_a_label_in_a_cell_too_small_for_the_floor_is_refused_not_shrunk() -> None:
    w, h = box_px(25.4, 6.0, 300)  # 6 mm high: version 1 would need 2 dots a module
    assert not asn_cell_fits("ASN00107", w, h, 300)


# --------------------------------------------------------------------------------- the picture
@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize("key", list(TEXTS))
def test_the_rendered_cell_is_decoded_back_to_its_text_at_both_resolutions(
    dpi: int, key: str
) -> None:
    w, h = cell(dpi)
    if not asn_cell_fits(TEXTS[key], w, h, dpi):
        pytest.skip("refused by design")
    image = render_asn_cell(_label(TEXTS[key]), width_px=w, height_px=h, dpi=dpi)
    assert image.size == (w, h) and image.mode == "1"
    assert _decode(image) == [TEXTS[key]]  # the cell's own edge is the image edge
    assert _decode(image, frame=int(dpi / 25.4 * 2)) == [TEXTS[key]]  # and with 2 mm of paper


@pytest.mark.parametrize("dpi", DPIS)
def test_every_mask_of_the_symbol_is_read(dpi: int) -> None:
    w, h = cell(dpi)
    for mask in range(8):
        image = render_asn_cell(
            _label("ASN-GEM-20107"), width_px=w, height_px=h, dpi=dpi, qr_mask=mask
        )
        assert _decode(image) == ["ASN-GEM-20107"], mask


@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize("key", ["short", "marker", "marker_wide"])
def test_nothing_is_inked_inside_the_safety_inset(dpi: int, key: str) -> None:
    w, h = cell(dpi)
    image = render_asn_cell(_label(TEXTS[key]), width_px=w, height_px=h, dpi=dpi)
    assert SAFE_INSET_MM == 0.5  # the design value, written out here on purpose
    inset = round(0.5 / 25.4 * dpi)
    box = image.convert("L").point(lambda p: 255 if p < 128 else 0).getbbox()
    assert box is not None
    left, top, right, bottom = box
    assert left >= inset and top >= inset and right <= w - inset and bottom <= h - inset


@pytest.mark.parametrize("dpi", DPIS)
def test_the_text_scales_to_its_length_and_is_never_cut(dpi: int) -> None:
    w, h = cell(dpi)
    sizes = [plan_cell(f"{'A' * n}00107", w, h, dpi).lines for n in (2, 3, 4, 5, 6)]
    assert all(len(lines) == 1 for lines in sizes[:3])  # up to four letters: one line
    one_line = [lines[0].size_px for lines in sizes if len(lines) == 1]
    assert one_line == sorted(one_line, reverse=True) and one_line[0] > one_line[-1]  # shrinks
    for key in ("short", "marker", "marker_wide"):
        plan = plan_cell(TEXTS[key], w, h, dpi)
        assert "".join(line.text for line in plan.lines) == TEXTS[key]  # every character, in order
        assert "…" not in "".join(line.text for line in plan.lines)  # no ellipsis


def test_a_long_text_is_set_in_lines_with_the_number_largest() -> None:
    w, h = cell(300)
    two = plan_cell(TEXTS["marker"], w, h, 300)
    assert [line.text for line in two.lines] == ["ASN-GEM-", "20107"]
    three = plan_cell(TEXTS["marker_wide"], w, h, 300)
    assert [line.text for line in three.lines] == ["ASN-", "ABCDEFGH-", "0000020107"]
    assert three.lines[0].size_px == three.lines[1].size_px  # the head lines look alike


def test_a_text_that_cannot_be_set_at_the_cap_height_floor_is_refused() -> None:
    w, h = cell(300)
    with pytest.raises(AsnLabelDoesNotFitError) as refused:
        plan_cell(TEXTS["marker_wide"], w // 2, h, 300)  # half the cell: no room beside the QR
    assert refused.value.reason == "text"


def test_the_label_text_beside_the_qr_is_the_qr_text() -> None:
    w, h = cell(300)
    data = asn_label(_connection(), _series("GEM"), 20107)
    plan = plan_cell(data.qr_payload or "", w, h, 300)
    assert "".join(line.text for line in plan.lines) == data.primary_id


def test_qr_payload_and_printed_text_must_be_the_same() -> None:
    from app.schemas.label_data import LabelData

    w, h = cell(300)
    other = LabelData(source_app="paperless-asn", primary_id="ASN00001", qr_payload="ASN00002")
    with pytest.raises(ValueError, match="one text"):
        render_asn_cell(other, width_px=w, height_px=h, dpi=300)


# ------------------------------------------------------------------------------- the samples
def test_write_the_sample_renderings_when_asked() -> None:
    """Writes PNG samples to ``$ASN_LABEL_SAMPLES_DIR`` (set by the author of the task report);
    quiet otherwise. True size at 300 and 600 dpi, and a 4 x enlargement to look at."""
    target = os.environ.get("ASN_LABEL_SAMPLES_DIR")
    if not target:
        pytest.skip("no sample directory asked for")
    out = Path(target)
    out.mkdir(parents=True, exist_ok=True)
    for dpi in DPIS:
        w, h = cell(dpi)
        for key in ("short", "marker", "marker_wide"):
            image = render_asn_cell(_label(TEXTS[key]), width_px=w, height_px=h, dpi=dpi)
            image.convert("L").save(out / f"asn-{key}-{dpi}dpi.png", dpi=(dpi, dpi))
            big = image.convert("L").resize((w * 4, h * 4), Image.Resampling.NEAREST)
            big.save(out / f"asn-{key}-{dpi}dpi-x4.png", dpi=(dpi, dpi))
