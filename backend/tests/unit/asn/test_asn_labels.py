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
from app.asn import labels
from app.asn.errors import ERRORS
from app.asn.labels import (
    QUIET_LEAST,
    QUIET_PREFERRED,
    SAFE_INSET_MM,
    AsnLabelDoesNotFitError,
    asn_cell_fits,
    asn_label,
    asn_series_fits,
    label_parts,
    plan_cell,
    refusal,
    render_asn_cell,
    widest_digit,
)
from app.models.asn import AsnSeries
from app.printer_backends.exceptions import ContentTypeDataMismatchError
from app.schemas.label_data import LabelData
from app.sheets import cell_render
from app.sheets.cell_render import box_px, qr_edge_px, sheet_min_module_px
from PIL import Image

LABEL_MM = (25.4, 10.0)  # the A4 189-up cell (L4731REV)
DPIS = (300, 600)

#: The texts the measurement is made on, as ``(head, number)``: the two of the spec, the longest the
#: series rules allow with a marker and the widest padding, and the longest the settings allow at
#: all (a prefix of 32 characters, an 8 letter marker, 10 digits), in capitals and with a lower-case
#: prefix. The parts are written out here, never found by a pattern.
PARTS = {
    "short": ("ASN", "00107"),
    "marker": ("ASN-GEM-", "20107"),
    "marker_wide": ("ASN-ABCDEFGH-", "0000020107"),
    "longest_upper": ("P" * 32 + "-ABCDEFGH-", "4294967295"),
    "longest_lower": ("p" * 32 + "-ABCDEFGH-", "4294967295"),
}
TEXTS = {key: head + number for key, (head, number) in PARTS.items()}


def cell(dpi: int) -> tuple[int, int]:
    return box_px(*LABEL_MM, dpi)


def _series(marker: str = "", padding: int = 5) -> AsnSeries:
    return AsnSeries(
        connection_id="archive", name="S", marker=marker, range_from=1, range_to=999999,
        padding=padding,
    )  # fmt: skip


def _label(key: str) -> Any:
    head, number = PARTS[key]
    return LabelData(
        source_app="paperless-asn", title=head, primary_id=head + number, qr_payload=head + number
    )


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
    plain = asn_label("ASN", _series(), 107)
    assert (plain.primary_id, plain.qr_payload) == ("ASN00107", "ASN00107")
    marked = asn_label("ASN", _series("GEM", 5), 20107)
    assert (marked.primary_id, marked.qr_payload) == ("ASN-GEM-20107", "ASN-GEM-20107")
    wide = asn_label("ASN", _series("GEM", 10), 7)
    assert wide.qr_payload == "ASN-GEM-0000000007"
    other = asn_label("AS1", _series(), 42)  # a digit in the instance prefix is fine
    assert other.qr_payload == "AS100042"
    assert plain.source_app == "paperless-asn"


def test_the_label_carries_its_head_so_the_cell_never_finds_the_number_by_its_digits() -> None:
    assert asn_label("ASN", _series(), 107).title == "ASN"
    assert asn_label("ASN", _series("GEM"), 20107).title == "ASN-GEM-"
    assert label_parts(asn_label("ASN", _series("GEM"), 20107)) == (
        "ASN-GEM-",
        "20107",
    )


def test_the_label_is_built_from_a_prefix_and_never_from_a_connection_view() -> None:
    """Re-review 28a, P6: the listing that gives a view starts background probes, and the job
    builds the text from the prefix it checked."""
    import inspect

    first = next(iter(inspect.signature(asn_label).parameters.values()))
    assert first.name == "prefix" and first.annotation in (str, "str")
    assert "ConnectionView" not in Path(labels.__file__).read_text(encoding="utf-8")


def test_the_label_starts_with_the_instance_prefix_of_the_connection() -> None:
    assert asn_label("PAPER", _series("AB"), 1).qr_payload.startswith("PAPER-AB-")  # type: ignore[union-attr]


def test_no_qr_is_fetched_from_an_external_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rendered locally: any network use fails the test."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the ASN label must not touch the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    for dpi in DPIS:
        w, h = cell(dpi)
        assert _decode(render_asn_cell(_label("marker"), width_px=w, height_px=h, dpi=dpi))


def test_the_cell_design_imports_nothing_from_kept_label() -> None:
    source = Path(__file__).parents[3] / "app" / "asn" / "labels.py"
    imported: list[str] = []
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
        elif isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
    assert not [m for m in imported if "kept_label" in m], imported


def test_the_cell_design_cuts_the_text_by_its_parts_and_uses_no_pattern() -> None:
    """Spec 10.1: the hub never splits a label text by its digits. No regular expression in the
    module that sets the text (review 28a, M6)."""
    source = Path(__file__).parents[3] / "app" / "asn" / "labels.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert "re" not in imported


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
            plan_cell(*PARTS[key], w, h, dpi)
        assert refused.value.reason == want
        return
    plan = plan_cell(*PARTS[key], w, h, dpi)
    assert (plan.version, plan.module_px, plan.quiet_modules, len(plan.lines)) == want


@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize("padding", [3, 5, 7, 10])
@pytest.mark.parametrize(
    "head",
    ["ASN", "ASN-GEM-", "ASN-BASEMENT-", "ASN-WORKSHOP-", "ASN-INVOICES-"],
)
def test_the_texts_a_person_really_uses_fit_at_both_resolutions(
    dpi: int, padding: int, head: str
) -> None:
    """The real texts (review 28a, I2): the default prefix, the examples of the docs and markers
    of eight letters are drawn at 300 and 600 dpi with every padding."""
    w, h = cell(dpi)
    assert asn_series_fits(head, padding, w, h, dpi)


@pytest.mark.parametrize(
    ("head", "padding", "dpi", "fits"),
    [
        # Ten capital A and no marker: the boundary lies between the two resolutions.
        ("A" * 10, 5, 300, True),
        ("A" * 10, 5, 600, False),
        # A prefix of ten wide capitals is refused at both: no length is promised anywhere.
        ("W" * 10, 5, 300, False),
        ("W" * 10, 5, 600, False),
        # A marker of eight wide letters after a short prefix is refused at both resolutions.
        ("ASN-" + "W" * 8 + "-", 5, 300, False),
        ("ASN-" + "W" * 8 + "-", 5, 600, False),
        # The same marker in narrow letters fits: the width of the letters decides, not the count.
        ("ASN-" + "I" * 8 + "-", 5, 300, True),
        ("ASN-" + "I" * 8 + "-", 5, 600, True),
    ],
)
def test_the_boundary_of_the_text_is_measured_not_promised(
    head: str, padding: int, dpi: int, fits: bool
) -> None:
    """Review 28a, I2: there is no length that always fits (it depends on the letters, the
    padding and the resolution), so the test pins the real boundary instead of a slogan. A label
    that does not fit is refused before anything is reserved, never cut."""
    w, h = cell(dpi)
    assert asn_series_fits(head, padding, w, h, dpi) is fits


def test_no_text_of_the_labels_promises_a_length_that_fits() -> None:
    """The refusal texts name the remedy (a shorter prefix or marker) and promise no number: the
    promise "up to ten characters fit" was false (review 28a, I2)."""
    for code in ("asn_label_qr_too_small", "asn_label_text_too_long"):
        text = ERRORS[code][1]
        assert "shorter prefix" in text and "shorter marker" in text, code
        assert not any(ch.isdigit() for ch in text), code
    source = (Path(__file__).parents[3] / "app" / "asn" / "labels.py").read_text(encoding="utf-8")
    assert "up to ten characters" not in source


@pytest.mark.parametrize("dpi", DPIS)
def test_the_generic_path_would_draw_the_symbol_below_the_floor_without_refusing(
    dpi: int,
) -> None:
    """Why the cell has a design of its own, and why the generic path must refuse the source: in
    the content box of the generic QR types (the label less 1.0 mm plus 0.3 of the 1.5 mm corner
    radius, 7.1 mm high) version 1 gets a module below the floor, and the generic path draws it all
    the same (it asks for one dot per module only; review 28a, I1). The floor belongs to the spool
    layouts, not to ``QR_ONE_LINE``."""
    edge = qr_edge_px(22.5, 7.1, dpi)
    assert edge >= 17 + 4 + 8  # a whole dot per module fits: the generic path draws it
    assert edge // (17 + 4 + 8) < sheet_min_module_px(dpi)  # ... below the floor


@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize("key", list(TEXTS))
def test_the_module_floor_is_never_lowered(dpi: int, key: str) -> None:
    w, h = cell(dpi)
    if not asn_cell_fits(*PARTS[key], w, h, dpi):
        return  # refused: never drawn smaller
    plan = plan_cell(*PARTS[key], w, h, dpi)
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
    if asn_cell_fits(*PARTS[key], w, h, dpi):
        assert plan_cell(*PARTS[key], w, h, dpi).module_px >= sheet_min_module_px(dpi)


def test_the_floor_is_met_at_300_dpi_for_the_texts_the_series_rules_allow() -> None:
    """The preference of the design: no 600 dpi print needed for any realistic label."""
    w, h = cell(300)
    for key in ("short", "marker", "marker_wide"):
        assert plan_cell(*PARTS[key], w, h, 300).module_px >= 3, key


def test_the_largest_text_in_lower_case_is_refused_and_the_job_can_ask_first() -> None:
    for dpi in DPIS:
        w, h = cell(dpi)
        assert not asn_cell_fits(*PARTS["longest_lower"], w, h, dpi)
        with pytest.raises(AsnLabelDoesNotFitError, match="does not fit"):
            render_asn_cell(_label("longest_lower"), width_px=w, height_px=h, dpi=dpi)


def test_a_label_in_a_cell_too_small_for_the_floor_is_refused_not_shrunk() -> None:
    w, h = box_px(25.4, 6.0, 300)  # 6 mm high: version 1 would need 2 dots a module
    assert not asn_cell_fits("ASN", "00107", w, h, 300)


# --------------------------------------------------------------------------------- the picture
@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize("key", list(TEXTS))
def test_the_rendered_cell_is_decoded_back_to_its_text_at_both_resolutions(
    dpi: int, key: str
) -> None:
    w, h = cell(dpi)
    if not asn_cell_fits(*PARTS[key], w, h, dpi):
        pytest.skip("refused by design")
    image = render_asn_cell(_label(key), width_px=w, height_px=h, dpi=dpi)
    assert image.size == (w, h) and image.mode == "1"
    assert _decode(image) == [TEXTS[key]]  # the cell's own edge is the image edge
    assert _decode(image, frame=int(dpi / 25.4 * 2)) == [TEXTS[key]]  # and with 2 mm of paper


@pytest.mark.parametrize("dpi", DPIS)
def test_every_mask_of_the_symbol_is_read(dpi: int) -> None:
    w, h = cell(dpi)
    for mask in range(8):
        image = render_asn_cell(_label("marker"), width_px=w, height_px=h, dpi=dpi, qr_mask=mask)
        assert _decode(image) == ["ASN-GEM-20107"], mask


@pytest.mark.parametrize("dpi", DPIS)
@pytest.mark.parametrize("key", ["short", "marker", "marker_wide"])
def test_nothing_is_inked_inside_the_safety_inset(dpi: int, key: str) -> None:
    w, h = cell(dpi)
    image = render_asn_cell(_label(key), width_px=w, height_px=h, dpi=dpi)
    assert SAFE_INSET_MM == 0.5  # the design value, written out here on purpose
    inset = round(0.5 / 25.4 * dpi)
    box = image.convert("L").point(lambda p: 255 if p < 128 else 0).getbbox()
    assert box is not None
    left, top, right, bottom = box
    assert left >= inset and top >= inset and right <= w - inset and bottom <= h - inset


@pytest.mark.parametrize("dpi", DPIS)
def test_the_text_scales_to_its_length_and_is_never_cut(dpi: int) -> None:
    w, h = cell(dpi)
    sizes = [plan_cell("A" * n, "00107", w, h, dpi).lines for n in (2, 3, 4, 5, 6)]
    assert all(len(lines) == 1 for lines in sizes[:3])  # up to four letters: one line
    one_line = [lines[0].size_px for lines in sizes if len(lines) == 1]
    assert one_line == sorted(one_line, reverse=True) and one_line[0] > one_line[-1]  # shrinks
    for key in ("short", "marker", "marker_wide"):
        plan = plan_cell(*PARTS[key], w, h, dpi)
        assert "".join(line.text for line in plan.lines) == TEXTS[key]  # every character, in order
        assert "…" not in "".join(line.text for line in plan.lines)  # no ellipsis


def test_a_long_text_is_set_in_lines_with_the_number_largest() -> None:
    w, h = cell(300)
    two = plan_cell(*PARTS["marker"], w, h, 300)
    assert [line.text for line in two.lines] == ["ASN-GEM-", "20107"]
    three = plan_cell(*PARTS["marker_wide"], w, h, 300)
    assert [line.text for line in three.lines] == ["ASN-", "ABCDEFGH-", "0000020107"]
    assert three.lines[0].size_px == three.lines[1].size_px  # the head lines look alike


def test_a_text_that_cannot_be_set_at_the_cap_height_floor_is_refused() -> None:
    w, h = cell(300)
    with pytest.raises(AsnLabelDoesNotFitError) as refused:
        plan_cell(*PARTS["marker_wide"], w // 2, h, 300)  # half the cell: no room beside the QR
    assert refused.value.reason == "text"


def test_the_label_text_beside_the_qr_is_the_qr_text() -> None:
    w, h = cell(300)
    data = asn_label("ASN", _series("GEM"), 20107)
    plan = plan_cell(*label_parts(data), w, h, 300)
    assert "".join(line.text for line in plan.lines) == data.primary_id


# ------------------------------------------------- review 28a: M6, M7, I2 and N-g
@pytest.mark.parametrize(
    ("prefix", "marker", "padding", "number", "lines"),
    [
        ("ASN2", "", 10, 107, ["ASN2", "0000000107"]),  # the review's case
        ("PREFIX99", "", 10, 107, ["PREFIX99", "0000000107"]),  # the prefix ends in two digits
        ("A1B2", "GEM", 10, 5, ["A1B2-GEM-", "0000000005"]),  # digits inside and at the head
    ],
)
def test_a_prefix_with_digits_is_cut_where_the_number_starts_not_at_its_last_digits(
    prefix: str, marker: str, padding: int, number: int, lines: list[str]
) -> None:
    """The review's case: prefix ``ASN2`` + ``0000000107`` was set as ``ASN`` / ``20000000107``,
    and the big line read as a number of eleven digits (review 28a, M6)."""
    w, h = cell(300)
    data = asn_label(prefix, _series(marker, padding), number)
    plan = plan_cell(*label_parts(data), w, h, 300)
    assert [line.text for line in plan.lines] == lines
    assert lines[-1] == f"{number:0{padding}d}"  # the large line is exactly the padded number


def test_the_rendered_label_of_a_prefix_with_digits_reads_back_and_keeps_the_number_whole() -> None:
    w, h = cell(300)
    data = asn_label("ASN2", _series("", 10), 107)
    image = render_asn_cell(data, width_px=w, height_px=h, dpi=300)
    assert _decode(image) == ["ASN20000000107"]


def test_a_label_without_a_head_is_set_in_one_line_never_guessed() -> None:
    """No ``title``: nothing says where the number starts, and nothing is searched for."""
    w, h = cell(300)
    bare = LabelData(
        source_app="paperless-asn", primary_id="ASN20000000107", qr_payload="ASN20000000107"
    )
    assert label_parts(bare) == ("", "ASN20000000107")
    try:
        plan = plan_cell(*label_parts(bare), w, h, 300)
    except AsnLabelDoesNotFitError:
        return  # too long for one line: refused, still never split by its digits
    assert [line.text for line in plan.lines] == ["ASN20000000107"]


@pytest.mark.parametrize(
    "title",
    ["ASN-", "ZZZ", "ASN2"],  # not the start of the text / the rest is not digits
)
def test_a_head_that_is_not_the_start_of_the_text_is_refused(title: str) -> None:
    bad = LabelData(
        source_app="paperless-asn",
        title=title,
        primary_id="ASN-GEM-20107",
        qr_payload="ASN-GEM-20107",
    )
    with pytest.raises(ContentTypeDataMismatchError):
        label_parts(bad)


def test_qr_payload_and_printed_text_must_be_the_same() -> None:
    w, h = cell(300)
    other = LabelData(source_app="paperless-asn", primary_id="ASN00001", qr_payload="ASN00002")
    with pytest.raises(ContentTypeDataMismatchError) as refused:
        render_asn_cell(other, width_px=w, height_px=h, dpi=300)
    assert not isinstance(refused.value, ValueError)  # a refusal of the content, no defect


class _ProportionalDigits:
    """A font whose digit ``1`` is a third as wide as the bundled digit and every other digit a
    third wider: a stand-in for a ``LABELYARD_PDF_FONT`` with proportional digits (the bundled
    font has one width for all ten)."""

    def __init__(self, real: Any) -> None:
        self._real = real

    def getlength(self, text: str) -> float:
        return float(sum(self._real.getlength(c) * (0.33 if c == "1" else 1.3) for c in text))

    def getbbox(self, text: str) -> Any:
        return self._real.getbbox(text)


def test_the_series_is_asked_with_the_widest_digit_of_the_active_font(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With a proportional font a number of ones is narrower than another of the same length. The
    check of a series asks with the widest digit, so a number that would fail at the render is
    refused before the cells are reserved (review 28a, M7)."""
    real = cell_render.load_cell_font
    monkeypatch.setattr(labels, "load_cell_font", lambda size: _ProportionalDigits(real(size)))
    w, h = cell(300)
    digit = widest_digit()
    assert digit != "1"

    # a length at the edge: a number of ones fits (the line of the number alone), a number of the
    # widest digit of the same length does not
    digits = next(
        d
        for d in range(4, 11)
        if asn_cell_fits("ASN-", "1" * d, w, h, 300)
        and not asn_cell_fits("ASN-", digit * d, w, h, 300)
    )
    assert asn_cell_fits("ASN-", "1" * digits, w, h, 300)  # what the job used to ask with
    assert not asn_series_fits("ASN-", digits, w, h, 300)  # now refused: another would not fit
    assert asn_series_fits("ASN-", 5, w, h, 300)  # and a series that fits stays accepted


def test_the_bundled_font_has_one_width_for_every_digit() -> None:
    assert widest_digit() == "0"  # ties go to the first: nothing changes for the bundled font
    w, h = cell(300)
    for key in ("short", "marker", "marker_wide"):
        head, number = PARTS[key]
        assert asn_series_fits(head, len(number), w, h, 300) == asn_cell_fits(
            head, number, w, h, 300
        )


def test_the_refusal_is_a_content_mismatch_not_a_value_error() -> None:
    """``retry_sheet_page``'s callers turn every ``ValueError`` into "the stored page is not
    valid": a label that does not fit must never take that road (review 28a, I2)."""
    w, h = cell(300)
    with pytest.raises(AsnLabelDoesNotFitError) as refused:
        plan_cell(*PARTS["longest_upper"], w, h, 300)
    assert isinstance(refused.value, ContentTypeDataMismatchError)
    assert not isinstance(refused.value, ValueError)
    assert refused.value.missing_fields == ("primary_id",)
    with pytest.raises(AsnLabelDoesNotFitError) as small:
        plan_cell(*PARTS["longest_lower"], w, h, 300)
    assert small.value.missing_fields == ("qr_payload",)


def test_the_message_of_the_refusal_carries_no_label_text() -> None:
    """A log line of the error must not print the text of a label (review 28a, N4)."""
    w, h = cell(300)
    head, number = PARTS["longest_upper"]
    with pytest.raises(AsnLabelDoesNotFitError) as refused:
        plan_cell(head, number, w, h, 300)
    assert head not in str(refused.value) and number not in str(refused.value)
    assert "text" in str(refused.value)  # the reason is there


@pytest.mark.parametrize(
    ("reason", "code"), [("qr", "asn_label_qr_too_small"), ("text", "asn_label_text_too_long")]
)
def test_each_reason_has_its_own_registered_422_code_and_a_fixed_text(
    reason: Literal["qr", "text"], code: str
) -> None:
    error = refusal(AsnLabelDoesNotFitError(reason, "ASN-SECRETLOOKING-00107"))
    assert error.code == code and error.status == 422
    assert error.message == ERRORS[code][1] and "ASN-SECRETLOOKING" not in error.message
    assert "prefix" in error.message  # the hint a person can act on
    assert (
        refusal(AsnLabelDoesNotFitError("qr", "x")).message
        != refusal(AsnLabelDoesNotFitError("text", "x")).message
    )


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
            image = render_asn_cell(_label(key), width_px=w, height_px=h, dpi=dpi)
            image.convert("L").save(out / f"asn-{key}-{dpi}dpi.png", dpi=(dpi, dpi))
            big = image.convert("L").resize((w * 4, h * 4), Image.Resampling.NEAREST)
            big.save(out / f"asn-{key}-{dpi}dpi-x4.png", dpi=(dpi, dpi))
