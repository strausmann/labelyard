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
from app.db.engine import _apply_pragmas
from app.models.asn import (
    ASN_RESERVATION_STATES,
    AsnPrefixConfirmation,
    AsnReservation,
    AsnSeries,
    PaperlessConnection,
)
from app.models.sheet import Sheet
from app.security.secret_box import SecretBox, UndecryptableSecret
from sqlalchemy import Boolean, event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, col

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
        "connection_id", "prefix", "address_key", "confirmed_at",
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


@pytest.mark.parametrize(
    "value", ["v1.anything", "v1.", "v1.a.b.c", "v1..", "v1.a.", "v1..b", "v2.a.b", "V1.a.b"]
)
def test_only_the_three_part_sealed_format_is_accepted(value: str) -> None:
    # ``v1.<nonce>.<ciphertext>``, both base64url: a bare prefix is no sealed text.
    row = _connection()
    with pytest.raises(ValueError, match="sealed"):
        row.token = value
    with pytest.raises(ValueError, match="sealed"):
        PaperlessConnection(
            slug="x", name="X", url="https://p.example.invalid", token=value, timeout=10.0,
            prefix="ASN", stale_days=30,
        )  # fmt: skip


def test_a_token_from_the_secret_box_is_accepted_whatever_it_holds() -> None:
    for plain in ("a", "x" * 500, "ü€ \n tab\t"):
        row = _connection(plain)
        assert row.reveal_token(BOX) == plain


def test_the_sealed_token_is_bound_to_its_connection() -> None:
    # A ciphertext copied to another connection does not open (the slug is the associated data).
    row = _connection(PLAIN, slug="archive")
    other = _connection(slug="business")
    other.token = row.token
    with pytest.raises(UndecryptableSecret):
        other.reveal_token(BOX)


def test_repr_and_str_do_not_show_the_token() -> None:
    row = _connection(PLAIN)
    for shown in (repr(row), str(row), f"{row!r}", repr([row])):
        assert PLAIN not in shown and row.token not in shown and "token" not in shown.lower()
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
        s.add(_series(1, 4_294_967_295, padding=10))  # the whole ASN space of Paperless
        await s.commit()


@pytest.mark.parametrize("hi", [4_294_967_296, 10**10])
async def test_a_series_range_cannot_end_above_the_paperless_maximum(
    factory: async_sessionmaker[AsyncSession], hi: int
) -> None:
    # The table holds the ceiling itself: a write that skips Task 24's validation cannot store a
    # range whose numbers no label can carry (the reservation CHECK would refuse them later).
    await _commit_fails(factory, _series(1, hi))


@pytest.mark.parametrize("marker", ["G3M", "gem-x", "gem", "Gem", "ABCDEFGHI", "É"])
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


# ------------------------------------------------------ the foreign key, with the pragma on
@pytest_asyncio.fixture
async def fk_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """The tables as the app runs them: ``PRAGMA foreign_keys = ON`` on every connection.

    ``create_all`` fixtures without the pragma never enforce a foreign key; these tests do.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    event.listen(engine.sync_engine, "connect", _apply_pragmas)
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _reservation(connection: str, series: AsnSeries, number: int = 5) -> AsnReservation:
    return AsnReservation(
        connection_id=connection,
        number=number,
        series_id=series.id,
        created_at=NOW,
        state_changed_at=NOW,
    )


async def test_the_pragma_is_on_in_these_tests(
    fk_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with fk_factory() as s:
        assert (await s.execute(text("PRAGMA foreign_keys"))).scalar_one() == 1


async def test_a_reservation_of_an_unknown_series_is_refused(
    fk_factory: async_sessionmaker[AsyncSession],
) -> None:
    ghost = AsnSeries(  # never stored
        connection_id="default", name="s", range_from=1, range_to=10, padding=5
    )
    await _commit_fails(fk_factory, _reservation("default", ghost))


async def test_a_series_with_a_reservation_cannot_be_deleted(
    fk_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with fk_factory() as s:
        series = _series()
        other = _series(200, 300)
        s.add_all([series, other])
        await s.flush()
        s.add(_reservation("default", series))
        await s.commit()
        await s.delete(series)
        with pytest.raises(IntegrityError):
            await s.commit()
        await s.rollback()
        await s.delete(other)  # a series nothing points at can go
        await s.commit()


async def test_a_reservation_cannot_point_at_a_series_of_another_connection(
    fk_factory: async_sessionmaker[AsyncSession],
) -> None:
    # (series_id, connection_id) is a composite foreign key onto the series row, so a number of
    # connection A cannot be filed under a series of connection B (a later task's bug fails here).
    async with fk_factory() as s:
        mine, theirs = _series(), _series()
        theirs.connection_id = "archive"
        s.add_all([mine, theirs])
        await s.commit()
        s.add(_reservation("default", mine))  # the same connection: stored
        await s.commit()
        s.add(_reservation("default", theirs, number=6))
        with pytest.raises(IntegrityError):
            await s.commit()
        await s.rollback()


async def test_a_released_number_can_be_reserved_again_under_the_same_key(
    fk_factory: async_sessionmaker[AsyncSession],
) -> None:
    # One row per (connection, number): a ``released`` row is reused, no second row is added.
    async with fk_factory() as s:
        series = _series()
        s.add(series)
        await s.flush()
        row = _reservation("default", series)
        row.state = "released"
        s.add(row)
        await s.commit()
        row.state = "pending"
        row.released_confirmed = False
        await s.commit()
        states = (await s.execute(select(col(AsnReservation.state)))).scalars().all()
        assert states == ["pending"]
        # What makes it one row is the key: a second row under the same pair is refused, so the
        # test is red without the primary key (a plain ``UPDATE`` alone would not show it).
        s.add(_reservation("default", series))
        with pytest.raises(IntegrityError):
            await s.commit()
        await s.rollback()


async def test_a_prefix_confirmation_is_one_row_per_connection(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as s:
        s.add(
            AsnPrefixConfirmation(
                connection_id="default", prefix="ASN", address_key="k", confirmed_at=NOW
            )
        )
        await s.commit()
    await _commit_fails(
        factory,
        AsnPrefixConfirmation(
            connection_id="default", prefix="DOC", address_key="k", confirmed_at=NOW
        ),
    )
