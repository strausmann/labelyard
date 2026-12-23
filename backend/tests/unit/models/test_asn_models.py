# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Shape and guards of the ASN tables (spec 10.4, 10.7) and of ``Sheet.asn``."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import uuid4

import app.models  # noqa: F401  (registers every table)
import pytest
import pytest_asyncio
from app.models.asn import (
    ASN_RESERVATION_STATES,
    AsnPrefixConfirmation,
    AsnReservation,
    AsnSeries,
    PaperlessConnection,
)
from app.models.sheet import Sheet
from app.security.secret_box import SecretBox, UndecryptableSecret
from sqlalchemy import Boolean
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from tests.helpers.tables import table_of

BOX = SecretBox(b"k" * 32)
NOW = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
PLAIN = "plain-token-value-not-a-secret"


def _connection(token: str | None = None, slug: str = "archive") -> PaperlessConnection:
    row = PaperlessConnection(  # type: ignore[call-arg]  # the sealed token is set below
        slug=slug, name="Archive", url="https://paperless.example.invalid", timeout=10.0,
        prefix="ASN", stale_days=30,
    )  # fmt: skip
    if token is not None:
        row.set_token(BOX, token)
    return row


# ------------------------------------------------------------------------------------- shape
def test_the_four_tables_and_their_columns() -> None:
    assert set(table_of(PaperlessConnection).columns.keys()) == {
        "id", "slug", "name", "url", "token", "timeout", "prefix", "stale_days",
    }  # fmt: skip
    assert set(table_of(AsnSeries).columns.keys()) == {
        "id", "connection_id", "name", "marker", "range_from", "range_to", "padding",
    }  # fmt: skip
    assert set(table_of(AsnPrefixConfirmation).columns.keys()) == {
        "connection_id", "prefix", "confirmed_at",
    }  # fmt: skip
    assert set(table_of(AsnReservation).columns.keys()) == {
        "connection_id", "number", "series_id", "state", "sheet_id", "sheet_code", "cell_no",
        "job_id", "created_at", "state_changed_at", "released_confirmed",
    }  # fmt: skip


def test_reservation_key_is_connection_and_number() -> None:
    table = table_of(AsnReservation)
    assert [c.name for c in table.primary_key.columns] == ["connection_id", "number"]
    # sheet and job are plain columns, no foreign key: the reservation outlives both rows
    assert not table.columns["sheet_id"].foreign_keys
    assert not table.columns["job_id"].foreign_keys
    assert table.columns["sheet_id"].nullable and table.columns["sheet_code"].nullable


def test_connection_slug_is_unique_and_the_prefix_confirmation_is_per_connection() -> None:
    assert table_of(PaperlessConnection).columns["slug"].unique
    assert [c.name for c in table_of(AsnPrefixConfirmation).primary_key.columns] == [
        "connection_id"
    ]


def test_reservation_states_are_the_five_of_the_spec() -> None:
    assert ASN_RESERVATION_STATES == ("pending", "printed", "seen", "lost", "released")


def test_sheet_has_the_asn_flag_false_by_default() -> None:
    column = table_of(Sheet).columns["asn"]
    assert isinstance(column.type, Boolean) and not column.nullable
    assert column.server_default is not None
    assert Sheet.model_fields["asn"].default is False


# --------------------------------------------------------------------------- the sealed token
def test_a_plain_token_cannot_be_assigned() -> None:
    row = _connection()
    with pytest.raises(ValueError, match="sealed"):
        row.token = PLAIN


def test_a_plain_token_cannot_be_passed_to_the_constructor() -> None:
    with pytest.raises(ValueError, match="sealed"):
        PaperlessConnection(
            slug="x", name="X", url="https://p.example.invalid", token=PLAIN, timeout=10.0,
            prefix="ASN", stale_days=30,
        )  # fmt: skip


def test_set_token_seals_and_reveal_opens_it() -> None:
    row = _connection(PLAIN)
    assert row.token.startswith("v1.") and PLAIN not in row.token
    assert row.reveal_token(BOX) == PLAIN


def test_the_sealed_token_is_bound_to_its_connection() -> None:
    # A ciphertext copied to another connection does not open (the slug is the associated data).
    row = _connection(PLAIN, slug="archive")
    other = _connection(slug="business")
    other.token = row.token
    with pytest.raises(UndecryptableSecret):
        other.reveal_token(BOX)


def test_repr_and_str_do_not_show_the_token() -> None:
    row = _connection(PLAIN)
    for text in (repr(row), str(row), f"{row!r}", repr([row])):
        assert PLAIN not in text and row.token not in text and "token" not in text.lower()
    assert "archive" in repr(row)


# ------------------------------------------------------------------------- database guards
@pytest_asyncio.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _commit_fails(factory: async_sessionmaker[AsyncSession], *rows: SQLModel) -> None:
    async with factory() as s:
        s.add_all(rows)
        with pytest.raises(IntegrityError):
            await s.commit()


def _series(lo: int = 1, hi: int = 100, padding: int = 5) -> AsnSeries:
    return AsnSeries(
        connection_id="default", name="s", marker="", range_from=lo, range_to=hi, padding=padding
    )


async def test_a_valid_series_is_stored(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as s:
        s.add(_series(1, 1))  # a range of one number is a range
        s.add(_series(1, 4_294_967_295, padding=10))
        s.add(_series(1, 10**10))  # the ceiling of the ASN space is the series validation's rule
        await s.commit()


@pytest.mark.parametrize("marker", ["G3M", "gem-x", "ABCDEFGHI", "É"])
async def test_a_series_marker_is_up_to_eight_letters(
    factory: async_sessionmaker[AsyncSession], marker: str
) -> None:
    series = _series()
    series.marker = marker
    await _commit_fails(factory, series)


@pytest.mark.parametrize("lo,hi", [(10, 9), (0, 10), (-1, 10)])
async def test_a_series_range_must_be_ordered_and_start_at_one_or_above(
    factory: async_sessionmaker[AsyncSession], lo: int, hi: int
) -> None:
    await _commit_fails(factory, _series(lo, hi))


@pytest.mark.parametrize("padding", [0, 2, 11])
async def test_series_padding_is_three_to_ten(
    factory: async_sessionmaker[AsyncSession], padding: int
) -> None:
    await _commit_fails(factory, _series(padding=padding))


async def test_a_plain_token_is_refused_by_the_database_too(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    # The model refuses it first; a raw insert (a bug in a later task) meets the CHECK.
    from sqlalchemy import text

    async with factory() as s:
        with pytest.raises(IntegrityError):
            await s.execute(
                text(
                    "INSERT INTO paperless_connections (id, slug, name, url, token, timeout,"
                    " prefix, stale_days) VALUES (:i, 'x', 'X', 'https://p.example.invalid',"
                    f" '{PLAIN}', 10.0, 'ASN', 30)"
                ),
                {"i": uuid4().hex},
            )


async def test_a_sealed_connection_is_stored_and_its_slug_is_unique(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as s:
        s.add(_connection(PLAIN))
        await s.commit()
    await _commit_fails(factory, _connection(PLAIN))


@pytest.mark.parametrize("state", ["done", "", "PRINTED"])
async def test_a_reservation_state_outside_the_five_is_refused(
    factory: async_sessionmaker[AsyncSession], state: str
) -> None:
    async with factory() as s:
        series = _series()
        s.add(series)
        await s.commit()
    await _commit_fails(
        factory,
        AsnReservation(
            connection_id="default",
            number=5,
            series_id=series.id,
            state=state,
            created_at=NOW,
            state_changed_at=NOW,
        ),
    )


@pytest.mark.parametrize("number", [0, -3, 4_294_967_296])
async def test_a_reservation_number_is_a_paperless_asn(
    factory: async_sessionmaker[AsyncSession], number: int
) -> None:
    async with factory() as s:
        series = _series()
        s.add(series)
        await s.commit()
    await _commit_fails(
        factory,
        AsnReservation(
            connection_id="default",
            number=number,
            series_id=series.id,
            state="pending",
            created_at=NOW,
            state_changed_at=NOW,
        ),
    )


async def test_a_reservation_defaults(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as s:
        series = _series()
        s.add(series)
        await s.flush()
        row = AsnReservation(
            connection_id="default", number=5, series_id=series.id, created_at=NOW,
            state_changed_at=NOW,
        )  # fmt: skip
        s.add(row)
        await s.commit()
        assert (row.state, row.released_confirmed) == ("pending", False)
        assert (row.sheet_id, row.sheet_code, row.cell_no, row.job_id) == (None, None, None, None)


async def test_a_prefix_confirmation_is_one_row_per_connection(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as s:
        s.add(AsnPrefixConfirmation(connection_id="default", prefix="ASN", confirmed_at=NOW))
        await s.commit()
    await _commit_fails(
        factory, AsnPrefixConfirmation(connection_id="default", prefix="DOC", confirmed_at=NOW)
    )
