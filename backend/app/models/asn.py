# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""SQLModel tables of the Paperless ASN labels (spec 10.4, 10.7; 1.9.0 P4, #151; ADR 0082).

``connection_id`` is the slug of a Paperless connection and a plain column, not a foreign key:
the connection ``default`` is read from the ``integrations.paperless.*`` settings and has no row
(no data moves), so no key can point at it. Task 24 reserves the slug and checks "in use" by hand.
``asn_reservations.sheet_id`` and ``job_id`` are plain columns too (as ``sheet_cells.job_id``): a
reservation outlives its sheet row and its job row, and keeps ``sheet_code`` and ``cell_no`` so
the stale list still names the sheet after the sheet was purged.

The ASN space is the integers 1 to 4294967295 (what Paperless stores, minus 0). The series table
holds that ceiling itself (a range never ends above it), and so does the reservation table, so no
write path can store a range or a number that no label can carry. A reservation points at its
series by the **pair** ``(series_id, connection_id)`` (a composite foreign key), so the connection
of a reservation is always the connection of its series. Times are UTC.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    false,
)
from sqlalchemy.orm import validates
from sqlmodel import Column, Field, SQLModel

from app.security.secret_box import SecretBox

ASN_RESERVATION_STATES = ("pending", "printed", "seen", "lost", "released")
#: States whose number is taken: a ``released`` number is free again, all others are held.
ASN_HELD_STATES = ("pending", "printed", "seen", "lost")
ASN_MAX_NUMBER = 4_294_967_295
_SEALED_PREFIX = "v1."  # the format of ``SecretBox.seal`` (``v1.<nonce>.<ciphertext>``)
# ``v1.<b64url nonce>.<b64url ciphertext>``, both parts unpadded and not empty: what the box writes.
_SEALED = re.compile(r"v1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


def _now() -> datetime:
    return datetime.now(UTC)


def _dt(*, nullable: bool = False) -> Column[Any]:
    return Column(DateTime(timezone=True), nullable=nullable)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(v) for v in values)})"


def token_aad(slug: str) -> str:
    """The associated data of a connection's sealed token: a ciphertext copied elsewhere fails."""
    return f"paperless_connections.{slug}.token"


class PaperlessConnection(SQLModel, table=True):
    """An additional Paperless instance (spec 10.7); the connection ``default`` has no row.

    The token is stored sealed with the secret box (ADR 0049): ``token`` holds only the sealed
    text. A plain value cannot be assigned (the model refuses anything but ``v1.<nonce>.<text>``)
    or inserted (a CHECK refuses what does not start with ``v1.``), and neither ``repr`` nor
    ``str`` shows the field. Open it with ``reveal_token``.
    """

    __tablename__ = "paperless_connections"
    __table_args__ = (
        CheckConstraint(f"token LIKE '{_SEALED_PREFIX}%'", name="ck_paperless_connections_sealed"),
    )

    id: UUID = Field(default_factory=uuid4, sa_column=Column(Uuid, primary_key=True))
    slug: str = Field(sa_column=Column(String, nullable=False, unique=True))
    name: str = Field(sa_column=Column(String, nullable=False))
    url: str = Field(sa_column=Column(String, nullable=False))
    token: str = Field(sa_column=Column(String, nullable=False), repr=False)
    timeout: float = Field(default=5.0, sa_column=Column(Float, nullable=False))
    prefix: str = Field(default="ASN", sa_column=Column(String, nullable=False))
    stale_days: int = Field(default=30, sa_column=Column(Integer, nullable=False))

    @validates("token")
    def _only_sealed(self, _key: str, value: object) -> str:
        if not isinstance(value, str) or _SEALED.fullmatch(value) is None:
            raise ValueError("token must be sealed with the secret box (set_token), not plain")
        return value

    def set_token(self, box: SecretBox, plaintext: str) -> None:
        """Seal ``plaintext`` for this connection and store the sealed text."""
        self.token = box.seal(plaintext, aad=token_aad(self.slug))

    def reveal_token(self, box: SecretBox) -> str:
        """The plain token; raises ``UndecryptableSecret`` for a wrong key or another slug."""
        return box.open(self.token, aad=token_aad(self.slug))

    def __repr__(self) -> str:
        return f"PaperlessConnection(slug={self.slug!r}, name={self.name!r})"

    __str__ = __repr__


class AsnSeries(SQLModel, table=True):
    """A numbered series of one connection: a letters-only marker, a range and a padding.

    The range lies inside the ASN space (``1 <= range_from <= range_to <= 4294967295``). The
    unique pair ``(id, connection_id)`` is the target of the reservations' composite key.
    """

    __tablename__ = "asn_series"
    __table_args__ = (
        CheckConstraint("range_from <= range_to", name="ck_asn_series_range_order"),
        CheckConstraint("range_from >= 1", name="ck_asn_series_range_start"),
        CheckConstraint(f"range_to <= {ASN_MAX_NUMBER}", name="ck_asn_series_range_end"),
        CheckConstraint("padding BETWEEN 3 AND 10", name="ck_asn_series_padding"),
        CheckConstraint(
            "length(marker) <= 8 AND marker NOT GLOB '*[^A-Z]*'", name="ck_asn_series_marker"
        ),
        UniqueConstraint("id", "connection_id", name="uq_asn_series_id_connection"),
        Index("ix_asn_series_connection", "connection_id"),
    )

    id: UUID = Field(default_factory=uuid4, sa_column=Column(Uuid, primary_key=True))
    connection_id: str = Field(sa_column=Column(String, nullable=False))
    name: str = Field(sa_column=Column(String, nullable=False))
    marker: str = Field(default="", sa_column=Column(String, nullable=False, server_default=""))
    range_from: int = Field(sa_column=Column(Integer, nullable=False))
    range_to: int = Field(sa_column=Column(Integer, nullable=False))
    padding: int = Field(sa_column=Column(Integer, nullable=False))


class AsnPrefixConfirmation(SQLModel, table=True):
    """The operator's confirmation that the configured prefix matches Paperless (spec 10.1).

    One row per connection; it counts only while ``prefix`` equals the connection's current
    prefix and ``address_key`` equals the key of its current address (``app.asn.connections.
    address_key_text``), so a changed prefix or a move to another Paperless needs a new
    confirmation. The address of ``default`` changes through the settings store, which cannot
    delete a row, so the row names the address it was given for and the comparison is made when
    the confirmation is read.
    """

    __tablename__ = "asn_prefix_confirmations"

    connection_id: str = Field(sa_column=Column(String, primary_key=True))
    prefix: str = Field(sa_column=Column(String, nullable=False))
    address_key: str = Field(sa_column=Column(String, nullable=False))
    confirmed_at: datetime = Field(default_factory=_now, sa_column=_dt())


class AsnReservation(SQLModel, table=True):
    """One hub-side record of an ASN: one row per (connection, number), keyed by the integer.

    Paperless stores only the integer, so the prefix and a series marker are presentation and are
    no part of the key; a ``released`` row is reused when the number is reserved again. The pair
    ``(series_id, connection_id)`` is a composite foreign key onto the series: the connection of a
    reservation is the connection of its series, whoever writes the row (the database refuses
    anything else when foreign keys are on, as the app runs them). A series that has reservations
    cannot be deleted; Task 24 checks that first, so the person gets a 422 and not this error.
    """

    __tablename__ = "asn_reservations"
    __table_args__ = (
        CheckConstraint(_in("state", ASN_RESERVATION_STATES), name="ck_asn_reservations_state"),
        CheckConstraint(
            f"number BETWEEN 1 AND {ASN_MAX_NUMBER}", name="ck_asn_reservations_number"
        ),
        ForeignKeyConstraint(
            ["series_id", "connection_id"],
            ["asn_series.id", "asn_series.connection_id"],
            name="fk_asn_reservations_series",
        ),
        Index("ix_asn_reservations_series", "series_id"),
        Index("ix_asn_reservations_sheet_cell", "sheet_id", "cell_no"),
        Index("ix_asn_reservations_job", "job_id"),
    )

    connection_id: str = Field(sa_column=Column(String, primary_key=True))
    number: int = Field(sa_column=Column(Integer, primary_key=True, autoincrement=False))
    series_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    state: str = Field(
        default="pending", sa_column=Column(String, nullable=False, server_default="pending")
    )
    sheet_id: UUID | None = Field(default=None, sa_column=Column(Uuid, nullable=True))
    sheet_code: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    cell_no: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    job_id: UUID | None = Field(default=None, sa_column=Column(Uuid, nullable=True))
    created_at: datetime = Field(default_factory=_now, sa_column=_dt())
    state_changed_at: datetime = Field(default_factory=_now, sa_column=_dt())
    released_confirmed: bool = Field(
        default=False, sa_column=Column(Boolean, nullable=False, server_default=false())
    )
