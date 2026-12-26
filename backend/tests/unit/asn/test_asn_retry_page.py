# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The pure part of the retry of an ASN page (1.9.0 P4, #151, Task 28b2, spec 10.2).

A page is recognised as an ASN page by the **source of its cells**, never by a name in a label; the
stored text of a cell and its number belong together, and a retry prints a text only while it is the
text the number has now (the prefix, the marker and the padding of the series). Every number and
text is invented.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from app.asn import job, labels
from app.models.asn import AsnSeries
from app.schemas.content_type import ContentType
from app.sheets.errors import PageJobNotRetryableError
from app.sheets.sheet_page import SheetCellPayload


def _series(marker: str = "GEM", padding: int = 5) -> AsnSeries:
    return AsnSeries(
        id=uuid4(),
        connection_id="archive",
        name="S",
        marker=marker,
        range_from=20001,
        range_to=20999,
        padding=padding,
    )


def _cell(cell: int, number: Any, *, source: str | None = "paperless-asn") -> SheetCellPayload:
    data = labels.asn_label("ASN", _series(), 20001)
    return SheetCellPayload(
        cell=cell,
        content_type=ContentType(labels.ASN_CONTENT_TYPE),
        label_data=data.model_dump(exclude_none=True),
        mapped=False,
        source=source,
        purpose=data.primary_id,
        ref=None if number is None else str(number),
    )


def _payload(*cells: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "sheet_page", "detail": {"cells": list(cells)}}


# ---------------------------------------------------------------------------- recognition
@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (_payload({"cell": 3, "source": "paperless-asn", "ref": "20001"}), True),
        (_payload({"cell": 3, "source": "api"}, {"cell": 4, "source": "paperless-asn"}), True),
        (_payload({"cell": 3, "source": "api"}, {"cell": 4, "source": "grocy"}), False),
        # the name in the label alone is an ordinary label (the retry rewrites it), not an ASN cell
        (
            _payload({"cell": 3, "source": "api", "label_data": {"source_app": "paperless-asn"}}),
            False,
        ),
        (_payload({"cell": 3}), False),
        (_payload(), False),
        ({"kind": "sheet_page"}, False),
        ({"kind": "sheet_page", "detail": None}, False),
        ({"kind": "sheet_page", "detail": {"cells": None}}, False),
        ({"kind": "sheet_page", "detail": {"cells": "paperless-asn"}}, False),
        ({"kind": "sheet_page", "detail": {"cells": ["paperless-asn"]}}, False),
        ({"kind": "calibration_page"}, False),
        (None, False),
        ("paperless-asn", False),
    ],
)
def test_a_page_is_an_asn_page_by_the_source_of_its_cells(payload: Any, expected: bool) -> None:
    assert job.is_asn_page(payload) is expected


# ---------------------------------------------------------------------------- the numbers
def test_the_numbers_of_a_page_come_from_the_ref_of_its_asn_cells() -> None:
    cells = [_cell(7, 20003), _cell(5, 20001), _cell(6, 20002)]

    assert [(n, c.cell) for n, c in job.stored_numbers(cells)] == [
        (20003, 7),
        (20001, 5),
        (20002, 6),
    ]


@pytest.mark.parametrize(
    "number",
    [None, "twenty", "20001.5", " 20001", "0", "-3", "4294967296", True, ""],
)
def test_a_cell_without_a_usable_number_is_not_retryable(number: Any) -> None:
    cell = _cell(5, "1").model_copy(update={"ref": None if number is None else str(number)})

    with pytest.raises(PageJobNotRetryableError):
        job.stored_numbers([cell])


def test_a_page_that_mixes_asn_cells_with_another_source_is_not_retryable() -> None:
    with pytest.raises(PageJobNotRetryableError):
        job.stored_numbers([_cell(5, 20001), _cell(6, 20002, source="api")])


def test_a_page_with_a_number_twice_is_not_retryable() -> None:
    with pytest.raises(PageJobNotRetryableError):
        job.stored_numbers([_cell(5, 20001), _cell(6, 20001)])


# ---------------------------------------------------------------------------- the stored text
def _stored(prefix: str = "ASN", series: AsnSeries | None = None, number: int = 20001) -> Any:
    return labels.asn_label(prefix, series or _series(), number).model_dump(exclude_none=True)


def test_the_stored_text_is_current_when_nothing_changed() -> None:
    assert job.label_is_current("ASN", _series(), 20001, _stored())


@pytest.mark.parametrize(
    ("now_prefix", "now_series"),
    [
        ("LAB", _series()),  # the prefix of the instance changed: Paperless would not read it
        ("ASN", _series(marker="ABC")),
        ("ASN", _series(marker="")),
        ("ASN", _series(padding=6)),
        ("ASN", _series(padding=3)),
    ],
)
def test_the_stored_text_is_not_current_when_the_prefix_the_marker_or_the_padding_changed(
    now_prefix: str, now_series: AsnSeries
) -> None:
    # 107 is narrower than every padding here, so the padding shows in the text
    assert not job.label_is_current(now_prefix, now_series, 107, _stored(number=107))


def test_a_padding_that_does_not_change_the_text_of_a_wide_number_leaves_it_current() -> None:
    """20001 has five digits: padding 3 or 5 write the same text, so there is nothing to refuse."""
    assert job.label_is_current("ASN", _series(padding=3), 20001, _stored())


@pytest.mark.parametrize("field", ["title", "primary_id", "qr_payload"])
def test_a_stored_label_with_one_field_of_another_text_is_not_current(field: str) -> None:
    label = _stored()
    label[field] = "ASN-GEM-20002" if field != "title" else "ASN-ABC-"

    assert not job.label_is_current("ASN", _series(), 20001, label)


def test_a_stored_text_that_reads_as_another_number_is_not_current() -> None:
    """Its digits are 20002: the number of the cell (the ref) says 20001, so it is refused."""
    label = _stored(number=20002)

    assert not job.label_is_current("ASN", _series(), 20001, label)


def test_a_stored_label_without_a_text_is_not_current() -> None:
    assert not job.label_is_current("ASN", _series(), 20001, {"source_app": "paperless-asn"})
    assert not job.label_is_current("ASN", _series(), 20001, {})
