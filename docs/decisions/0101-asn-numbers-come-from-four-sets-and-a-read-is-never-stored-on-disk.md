<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0101 — ASN numbers come from four sets, are unique by connection and integer, and a read of Paperless is never stored on disk

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** maintainer
- **Decision labels:** D73, D92
- **Applies to:** `backend/app/asn/` (`numbers.py`, `service.py`, `last_known.py`, `settle.py`), `backend/app/integrations/paperless/client.py`, `backend/app/models/asn.py` (`AsnReservation`), the table `asn_reservations`, the Alembic revision `20261222p1`
- **Supersedes:** 0082
- **Related:** 0054, 0095, 0104, 0105

## Decision

1. A number is in exactly one of four sets. **Assigned**: a document of a live read holds it. **Printed, not yet scanned**: a hub reservation `pending` or `printed`. **Lost**: a person marked it lost; never reused. **Free**: inside the series range and in none of the other three. A printed number that appears in a live read is closed as `seen` and stays held, also if its document is deleted; a `released` row is free again. The Paperless trash is not read: a number of a trashed document counts as free unless the hub holds it.
2. A read is never written to the database or a file. In memory a preview may reuse a read of the client for 30 s (a read that took long, up to 10 minutes while it is asked for). Before printing, the numbers a person saw are asked for each by itself; when too scattered for that, a read of the range is used that runs or ended at most 60 s ago and began at most 300 s ago. Paperless refusing a number a document holds stays the last guard.
3. D92 — the hub keeps the last complete read of a series in process memory (at most 16 per connection, 64 in all) and shows it, with its time, only on the numbers page after a read failed. Nothing is chosen, reserved, printed or freed on it.
4. Uniqueness is by integer within one Paperless connection: primary key `(connection_id, number)`. Prefix and series marker are presentation; changing them keeps every reservation. A reservation's `(series_id, connection_id)` is a foreign key onto the series.
5. A job takes numbers only inside its series range. *Fill gaps* needs the assigned numbers in the range and the held numbers; *continue* needs only the highest assigned number in the range and the held numbers in it, so it works at any archive size. A number outside every series still blocks its integer for a series that covers it.
6. A pick returns exactly the requested count, ascending, or raises `SeriesExhaustedError` and reserves nothing.
7. Only a definite "nothing was printed" frees numbers, **per page job**:
   1. A page job that failed before its page was sent, was cancelled before it started, or never reached the queue frees its `pending` numbers.
   2. A page job that ends `unconfirmed` or partly printed keeps all numbers of its page as `printed`.
   3. A person's "not printed" frees the cell, never the number.
   4. Discarding and purging a sheet keep every number; a purge keeps `sheet_code` and `cell_no`.
   5. The only way back for a possibly printed number is the confirmed release of the stale list (the old label is destroyed); "mark lost" never frees.
8. A run prints one sheet (`MAX_SHEETS_PER_RUN` is 1). A guard test fails when it is raised, so that runs of several pages get their own decision.

## Context

A label with a number Paperless already holds is not consumed when scanned, and a number printed twice makes one document unfindable. Paperless does not know the labels printed and not yet scanned.

## Rejected alternatives

- Key reservations by `(prefix, number)`: a prefix change would free every printed number.
- Store a copy of the assigned set and pick from it: it goes stale.
- Free the numbers of an `unconfirmed` job: a label may exist on paper.
- Let *continue* read the whole assigned set: it fails over the 100,000 document cap.
- Fill as many numbers as fit: a job would reserve part of what was asked.
- Read the Paperless trash too: no filter on the ASN, every row carries the document content.

## Consequences

- Downgrading past `20261222p1` or restoring an older backup makes the hub forget which numbers it printed.
- Accepted risk: a number held only by a trashed document can be printed and Paperless refuses its scan; the documentation asks to empty the trash first and mark such a number lost.
- After a restart there is no last read to show.

## Enforced by

- `backend/tests/unit/asn/test_numbers.py`, `test_service.py` (`test_reconcile_seen_is_idempotent`), `test_settle.py`
- `backend/tests/unit/models/test_asn_models.py`, `backend/tests/integration/test_asn_migration.py`
- `backend/tests/unit/sheets/test_asn_outcome.py` (rules 7 and 8, among them `test_a_run_prints_one_sheet_while_asn_reservations_settle_per_page_job`)
- `backend/tests/integration/api/test_asn_numbers.py`
- `backend/tests/unit/api/test_asn_last_known_guard.py`, `backend/tests/unit/asn/test_last_known.py`, `backend/tests/integration/api/test_asn_last_known.py` (rule 3)

## Revisit when

Paperless offers a read of the numbers in use without paging the document list.

## References

- Supersedes ADR 0082: the storage and freshness rule changes, the rest is carried over.
- https://github.com/strausmann/labelyard/issues/151; spec `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, sections 10.2, 10.5, 10.7
