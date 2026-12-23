<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0082 — ASN numbers come from four sets and are unique by connection and integer

- **Status:** Accepted
- **Date:** 2026-12-23
- **Deciders:** maintainer
- **Decision labels:** D73
- **Applies to:** `backend/app/asn/numbers.py` (`pick_fill_gaps`, `pick_continue`, `held_numbers`, `SeriesExhaustedError`), `backend/app/models/asn.py` (`AsnReservation`), the table `asn_reservations`, the Alembic revision `20261222p1`
- **Related:** 0053, 0054

## Decision

1. A number is in exactly one of four sets. **Assigned**: a document that the live read returns holds it; the read happens on every free-number calculation and its result is never stored. **Printed, not yet scanned**: a hub reservation in `pending` or `printed`. **Lost**: a person marked it lost, it is never reused. **Free**: inside the range of the series, in none of the other three. A printed number that appears in the live read is closed as `seen`; it stays held, also if its document is deleted later. A `released` row is free again and is reused when the number is reserved again.
2. Uniqueness is by integer within one Paperless connection: `asn_reservations` has one row per `(connection_id, number)` as its primary key. Paperless stores only the integer, so the prefix and a series marker are presentation, and changing either keeps every reservation. The same integer in two connections is two rows. A reservation carries the connection of its series: the pair `(series_id, connection_id)` is a foreign key onto the series.
3. A job takes numbers only inside the range of its series, in one of two modes. *Fill gaps* needs the assigned numbers inside the range and the held numbers. *Continue* needs only the highest assigned number inside the range and the held numbers inside it, so it works at any archive size. A number outside every series of the connection still blocks its integer for a series whose range covers it. A range ends at 4294967295 at the latest, the largest number Paperless stores.
4. A pick returns exactly the requested count, ascending, or raises `SeriesExhaustedError` ("This series has no free numbers left") and returns nothing, so no number is reserved by a job that cannot be completed.
5. Only a definite "nothing was printed" frees numbers: a job that failed before any page was sent, or was cancelled before it started, loses its `pending` reservations. A job that ends `unconfirmed` or partly printed keeps all its numbers as `printed`. The only way back for a possibly printed number is the confirmed release of the stale list (the person states that the old label is destroyed); mark lost never frees.
6. The number logic is pure and bounded: it never builds the range or a list of its free numbers. Its work follows the numbers taken inside the range and the requested count (at most 100,000), so a range of four billion numbers with few held numbers costs the same as a small one.

## Context

A label printed with a number Paperless already holds is not consumed when scanned, and a number printed twice makes one of its documents unfindable. Paperless knows its own numbers but not the labels the hub printed and nobody scanned yet. Milestone decision D19 of the 1.9.0 design settled how Paperless parses a label and that the hub reads the assigned set live; this record settles how the hub's own numbers are kept and chosen. Documents in the Paperless trash (spec section 10.8) are not decided here.

## Rejected alternatives

- Key reservations by `(prefix, number)`: a prefix or marker change would free every printed number.
- Store a copy of the assigned set: it goes stale, and the live read is the guard.
- Free the numbers of an `unconfirmed` job: a label may exist on paper.
- Let `continue` read the whole assigned set: it fails over the 100,000 document cap.
- Fill as many numbers as fit when the range runs short: a job would reserve part of what it was asked for.

## Consequences

- A number that the live read later shows becomes `seen` and stays held when its document is deleted; deleting the document of a `seen` number never makes that number free.
- Downgrading past the revision `20261222p1` drops the reservations: the hub then forgets which numbers it printed.
- The number logic has no Paperless client or settings in it; the callers read Paperless and pass sets and one integer.

## Enforced by

- `backend/tests/unit/asn/test_numbers.py` (`test_fill_gaps_prints_7_12_then_141`, `test_continue_needs_only_the_highest_assigned_number`, `test_free_numbers_only_inside_series_range`, `test_used_up_range_raises_series_exhausted_before_any_reserve`, `test_seen_reservation_counts_as_held`, `test_uniqueness_is_per_connection_by_integer`, `test_the_range_ceiling_is_the_paperless_maximum`, `test_a_huge_range_with_few_held_numbers_builds_nothing_big`)
- `backend/tests/unit/models/test_asn_models.py` (`test_a_reservation_cannot_point_at_a_series_of_another_connection`, `test_a_series_range_cannot_end_above_the_paperless_maximum`)
- `backend/tests/integration/test_asn_migration.py` (`test_the_migrated_database_refuses_every_bad_row`, `test_the_migrated_tables_are_the_ones_the_models_build`)
- The outcome rules of item 5 are enforced by the settlement tests of the ASN job (Tasks 26 and 28 of the plan), not by this commit.

## Revisit when

Paperless offers a read that returns the numbers in use without paging the document list.

## References

- https://github.com/strausmann/labelyard/issues/151
- `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, sections 10.2, 10.5 and 10.7
