# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The rules of an ASN series (1.9.0 P4, #151, spec 10.7, ADR 0083): marker, range, padding and
overlap, as a pure function; and the one marker rule that the API, the table and the label text
share.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import app.models  # noqa: F401  (registers every table)
import pytest
import pytest_asyncio
from app.asn.errors import ERRORS, AsnApiError, SeriesInvalidError
from app.asn.series import example_text, to_row, validate_series
from app.asn.text import MAX_NUMBER, asn_text, normalise_marker
from app.models.asn import AsnSeries
from app.schemas.asn import SeriesIn
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel


def _candidate(**over: object) -> SeriesIn:
    fields: dict[str, object] = {
        "name": "Private",
        "marker": "",
        "range_from": 1,
        "range_to": 100,
        "padding": 5,
    }
    fields.update(over)
    return SeriesIn.model_validate(fields)


def _row(lo: int, hi: int, connection: str = "default", **over: object) -> AsnSeries:
    return AsnSeries(
        connection_id=connection,
        name="Existing",
        marker=str(over.get("marker", "")),
        range_from=lo,
        range_to=hi,
        padding=5,
    )


def _refused(candidate: SeriesIn, existing: list[AsnSeries] | None = None, **kw: object) -> str:
    with pytest.raises(SeriesInvalidError) as caught:
        validate_series("default", candidate, existing or [], **kw)  # type: ignore[arg-type]
    return caught.value.code


# ------------------------------------------------------------------------------------- marker
def test_marker_with_digit_refused() -> None:
    assert _refused(_candidate(marker="G3M")) == "asn_marker_has_digits"


def test_a_digit_is_refused_first_even_in_a_too_long_or_odd_marker() -> None:
    assert _refused(_candidate(marker="GEMGEMGEM3")) == "asn_marker_has_digits"
    assert _refused(_candidate(marker="G٣M")) == "asn_marker_has_digits"  # an Arabic-Indic 3


@pytest.mark.parametrize("marker", ["", "A", "GEM", "gem", "Gem", "ABCDEFGH", "abcdefgh"])
def test_marker_letters_only_up_to_eight(marker: str) -> None:
    validate_series("default", _candidate(marker=marker), [])


@pytest.mark.parametrize(
    "marker", ["ABCDEFGHI", "GE M", "GEM-", "Ä", "GEM\n", " GEM", "G_M", "G.M"]
)
def test_marker_with_anything_but_up_to_eight_letters_is_invalid(marker: str) -> None:
    assert _refused(_candidate(marker=marker)) == "asn_marker_invalid"


@pytest_asyncio.fixture
async def marker_table() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


_MARKERS = [
    "",
    "GEM",
    "gem",
    "Gem",
    "ABCDEFGH",
    "ABCDEFGHI",
    "G3M",
    "GE M",
    "GEM-",
    "Ä",
    "GEM\n",
    "G٣M",
    "é",
]


@pytest.mark.parametrize("marker", _MARKERS)
async def test_one_marker_rule_for_the_api_the_table_and_the_label_text(
    marker: str, marker_table: async_sessionmaker[AsyncSession]
) -> None:
    """The API, ``ck_asn_series_marker`` and ``asn_text`` agree on one rule: up to eight letters
    A to Z. The API takes any case and stores the upper-case form; the table and the label text
    take the capitals only."""
    try:
        validate_series("default", _candidate(marker=marker), [])
        stored = normalise_marker(marker)
        api = True
    except SeriesInvalidError:
        stored, api = marker, False
    try:
        asn_text("ASN", stored, 107, 5)
        label = True
    except ValueError:
        label = False
    async with marker_table() as session:
        session.add(_row(1, 10, marker=stored))
        try:
            await session.commit()
            table = True
        except IntegrityError:
            table = False
    assert api == label == table, marker


@pytest.mark.parametrize("marker", ["gem", "Gem", "gEm"])
async def test_a_lower_case_marker_is_refused_by_the_table_and_the_label_text(
    marker: str, marker_table: async_sessionmaker[AsyncSession]
) -> None:
    """A direct bad-row insert: whoever writes a row without the API cannot store lower case."""
    with pytest.raises(ValueError):
        asn_text("ASN", marker, 107, 5)
    async with marker_table() as session:
        session.add(_row(1, 10, marker=marker))
        with pytest.raises(IntegrityError):
            await session.commit()


def test_a_lower_case_marker_is_accepted_and_stored_in_upper_case() -> None:
    validate_series("default", _candidate(marker="gem"), [])
    assert normalise_marker("gem") == "GEM"
    assert asn_text("ASN", normalise_marker("gem"), 20107, 5) == "ASN-GEM-20107"


def test_the_case_change_only_applies_to_ascii_letters() -> None:
    with pytest.raises(ValueError):
        normalise_marker("\u00df")  # an upper-case of it would be "SS"


# -------------------------------------------------------------------------------------- range
def test_range_from_must_not_exceed_to() -> None:
    assert _refused(_candidate(range_from=101, range_to=100)) == "asn_series_range_invalid"
    validate_series("default", _candidate(range_from=100, range_to=100), [])


@pytest.mark.parametrize(
    ("low", "high"), [(0, 10), (-5, 10), (1, MAX_NUMBER + 1), (MAX_NUMBER + 1, MAX_NUMBER + 1)]
)
def test_the_range_lies_inside_the_asn_space(low: int, high: int) -> None:
    assert _refused(_candidate(range_from=low, range_to=high)) == "asn_series_range_invalid"


def test_the_range_may_use_the_whole_asn_space() -> None:
    validate_series("default", _candidate(range_from=1, range_to=MAX_NUMBER), [])


@pytest.mark.parametrize("padding", [3, 5, 10])
def test_padding_in_bounds_is_accepted(padding: int) -> None:
    validate_series("default", _candidate(padding=padding), [])


@pytest.mark.parametrize("padding", [-1, 0, 2, 11, 100])
def test_padding_bounds(padding: int) -> None:
    assert _refused(_candidate(padding=padding)) == "asn_series_padding_invalid"


# ------------------------------------------------------------------------------------ overlap
def test_first_series_has_nothing_to_overlap_with() -> None:
    validate_series("default", _candidate(range_from=1, range_to=MAX_NUMBER), [])


def test_overlap_on_same_connection_refused() -> None:
    existing = [_row(1, 100)]
    assert _refused(_candidate(range_from=50, range_to=150), existing) == "asn_series_overlap"
    assert _refused(_candidate(range_from=10, range_to=20), existing) == "asn_series_overlap"
    assert _refused(_candidate(range_from=1, range_to=1_000), existing) == "asn_series_overlap"
    assert _refused(_candidate(range_from=1, range_to=1), existing) == "asn_series_overlap"


def test_touching_ranges_overlap_but_adjacent_ones_do_not() -> None:
    existing = [_row(1, 100)]
    assert _refused(_candidate(range_from=100, range_to=200), existing) == "asn_series_overlap"
    validate_series("default", _candidate(range_from=101, range_to=200), existing)
    assert _refused(_candidate(range_from=1, range_to=1), [_row(1, 100)]) == "asn_series_overlap"


def test_same_range_on_different_connections_accepted() -> None:
    existing = [_row(1, 100, connection="archive"), _row(1, 100, connection="shared")]
    validate_series("default", _candidate(range_from=1, range_to=100), existing)
    validate_series("other", _candidate(range_from=50, range_to=60), existing)


def test_overlap_is_found_among_several_series_of_the_connection() -> None:
    existing = [_row(1, 100), _row(200, 300), _row(1, 10_000, connection="other")]
    assert _refused(_candidate(range_from=250, range_to=260), existing) == "asn_series_overlap"
    validate_series("default", _candidate(range_from=101, range_to=199), existing)


def test_editing_a_series_does_not_overlap_itself() -> None:
    mine = _row(1, 100)
    neighbour = _row(200, 300)
    validate_series(
        "default", _candidate(range_from=1, range_to=150), [mine, neighbour], editing=mine.id
    )
    assert (
        _refused(_candidate(range_from=1, range_to=250), [mine, neighbour], editing=mine.id)
        == "asn_series_overlap"
    )
    # Without the id the same edit overlaps the stored row of itself.
    assert (
        _refused(_candidate(range_from=1, range_to=150), [mine, neighbour]) == "asn_series_overlap"
    )


def test_the_overlap_is_also_refused_on_edit() -> None:
    mine, other = _row(1, 100), _row(200, 300)
    assert (
        _refused(_candidate(range_from=150, range_to=250), [mine, other], editing=mine.id)
        == "asn_series_overlap"
    )


def test_an_overlap_carries_the_series_it_runs_into_as_structured_fields() -> None:
    """The form builds its sentence from fields: the id, the name and the range of the other one."""
    mine = _row(1, 9999)
    with pytest.raises(SeriesInvalidError) as caught:
        validate_series("default", _candidate(range_from=9999, range_to=12000), [mine])
    detail: Any = caught.value.to_http().detail
    assert detail["error_detail"] == {
        "field": "range_from",
        "overlaps": {
            "series_id": str(mine.id),
            "name": "Existing",
            "range_from": 1,
            "range_to": 9999,
        },
    }


def test_the_lowest_series_the_range_runs_into_is_named() -> None:
    """Several overlaps: always the same one (the lowest start), so the text stays the same."""
    low, high = _row(100, 200), _row(300, 400)
    with pytest.raises(SeriesInvalidError) as caught:
        validate_series("default", _candidate(range_from=1, range_to=1000), [high, low])
    assert caught.value.extra["overlaps"]["range_from"] == 100


@pytest.mark.parametrize(
    ("low", "high", "wrong"),
    [
        (0, 100, "range_from"),
        (4294967296, 4294967297, "range_from"),
        (1, 4294967296, "range_to"),  # only the end is too large
        (1, 0, "range_to"),
        (10, 9, "range_to"),
    ],
)
def test_a_range_error_names_the_field_that_is_wrong(low: int, high: int, wrong: str) -> None:
    with pytest.raises(SeriesInvalidError) as caught:
        validate_series("default", _candidate(range_from=low, range_to=high), [])
    assert (caught.value.code, caught.value.field) == ("asn_series_range_invalid", wrong)


# --------------------------------------------------------------------------------- the errors
def test_every_series_rule_has_a_fixed_code_status_and_text() -> None:
    for code in (
        "asn_marker_has_digits",
        "asn_marker_invalid",
        "asn_series_range_invalid",
        "asn_series_padding_invalid",
        "asn_series_overlap",
    ):
        status, message = ERRORS[code]
        assert status == 422
        assert message and "{" not in message  # no template: nothing of the input is in it
    assert SeriesInvalidError("asn_series_overlap").status == 422


def test_an_unknown_error_code_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        AsnApiError("not_a_code")


def test_the_error_names_the_field_only() -> None:
    http = SeriesInvalidError("asn_marker_has_digits", field="marker").to_http()
    detail: Any = http.detail
    assert http.status_code == 422
    assert detail == {
        "error_code": "asn_marker_has_digits",
        "error_message": ERRORS["asn_marker_has_digits"][1],
        "error_detail": {"field": "marker"},
    }


# -------------------------------------------------------------------------- the example text
def test_the_example_is_the_107th_number_of_the_range() -> None:
    series = AsnSeries(
        id=uuid4(), connection_id="default", name="s", marker="GEM", range_from=20001,
        range_to=29999, padding=5,
    )  # fmt: skip
    assert example_text("ASN", series) == "ASN-GEM-20107"
    assert to_row(series, "ASN").example == "ASN-GEM-20107"


def test_the_example_without_a_marker_has_no_hyphens() -> None:
    series = AsnSeries(
        connection_id="default", name="s", marker="", range_from=1, range_to=99999, padding=5
    )
    assert example_text("ASN", series) == "ASN00107"


def test_a_range_shorter_than_107_numbers_shows_its_last_number() -> None:
    series = AsnSeries(
        connection_id="default", name="s", marker="X", range_from=10, range_to=20, padding=4
    )
    assert example_text("DOC", series) == "DOC-X-0020"
