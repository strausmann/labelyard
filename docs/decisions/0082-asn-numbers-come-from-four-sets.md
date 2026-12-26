<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0082 — ASN numbers come from four sets and are unique by connection and integer

- **Status:** Superseded by 0101
- **Date:** 2026-12-23
- **Deciders:** maintainer
- **Decision labels:** D73
- **Applies to:** `backend/app/asn/numbers.py` (`pick_fill_gaps`, `pick_continue`, `held_numbers`, `SeriesExhaustedError`), `backend/app/asn/service.py` (`compute_numbers`, `reconcile_seen`, `change_number`), `backend/app/models/asn.py` (`AsnReservation`), the table `asn_reservations`, the Alembic revision `20261222p1`
- **Related:** 0053, 0054

## Decision

1. A number is in exactly one of four sets. **Assigned**: a document that the live read returns holds it. The read is repeated for every free-number calculation and its result is never stored; a preview may reuse a read for the few seconds of a short in-memory cache. The numbers a person saw are checked with Paperless directly before printing, each asked for itself. When they lie too scattered to be asked one by one, a read of the range is used that is running or that ended at most 60 seconds ago and began at most 300 seconds ago (the two bounds are constants of the Paperless client). Paperless refusing the scan of a number a document already holds stays the last guard. **Printed, not yet scanned**: a hub reservation in `pending` or `printed`. **Lost**: a person marked it lost, it is never reused. **Free**: inside the range of the series, in none of the other three. A printed number that appears in the live read is closed as `seen`; it stays held, also if its document is deleted later. A `released` row is free again and is reused when the number is reserved again. The live read does not include the Paperless trash: a number of a trashed document counts as free unless the hub holds it itself (spec 10.8).
2. Uniqueness is by integer within one Paperless connection: `asn_reservations` has one row per `(connection_id, number)` as its primary key. Paperless stores only the integer, so the prefix and a series marker are presentation, and changing either keeps every reservation. The same integer in two connections is two rows. A reservation carries the connection of its series: the pair `(series_id, connection_id)` is a foreign key onto the series.
3. A job takes numbers only inside the range of its series, in one of two modes. *Fill gaps* needs the assigned numbers inside the range and the held numbers. *Continue* needs only the highest assigned number inside the range and the held numbers inside it, so it works at any archive size. A number outside every series of the connection still blocks its integer for a series whose range covers it.
4. A pick returns exactly the requested count, ascending, or raises `SeriesExhaustedError` ("This series has no free numbers left") and returns nothing, so no number is reserved by a job that cannot be completed.
5. Only a definite "nothing was printed" frees numbers, and the rule holds **per page job**, not per run:
   1. A page job that failed before its page was sent, was cancelled before it started, or whose page never reached the queue frees its `pending` numbers. So a page that was never sent frees its numbers even when other pages of the same run were sent; a page that was sent follows its own outcome.
   2. A page job that ends `unconfirmed` or partly printed keeps all the numbers of its page as `printed`.
   3. A person's "not printed" (resolving unconfirmed cells by hand) frees the cell, never the number: a person's word is not a proof.
   4. Discarding a sheet and purging a discarded sheet keep every number; a purge keeps `sheet_code` and `cell_no`, so the stale list still names the sheet.
   5. The only way back for a possibly printed number is the confirmed release of the stale list (the person states that the old label is destroyed); mark lost never frees.

   A run prints one sheet today (`MAX_SHEETS_PER_RUN` is 1), so a run is one page job and 1 and 2 together read "partly printed keeps all its numbers" as spec 10.2 says. A guard test fails when the constant is raised, so that a run of several pages gets its own decision.

## Context

A label printed with a number Paperless already holds is not consumed when scanned, and a number printed twice makes one of its documents unfindable. Paperless knows its own numbers but not the labels the hub printed and nobody scanned yet. Milestone decision D19 of the 1.9.0 design settled how Paperless parses a label and that the hub reads the assigned set live; this record settles how the hub's own numbers are kept and chosen. A document in the Paperless trash keeps its ASN, and the document list does not show it (spec section 10.8).

## Rejected alternatives

- Key reservations by `(prefix, number)`: a prefix or marker change would free every printed number.
- Store a copy of the assigned set: it goes stale, and the live read is the guard.
- Free the numbers of an `unconfirmed` job: a label may exist on paper.
- Let `continue` read the whole assigned set: it fails over the 100,000 document cap.
- Fill as many numbers as fit when the range runs short: a job would reserve part of what it was asked for.
- Read the trash (`/api/trash/`) too: it has no filter on the ASN and every row carries the full document content, so content of deleted documents would cross the wire for each calculation.

## Consequences

- A number that the live read later shows becomes `seen` and stays held when its document is deleted; deleting the document of a `seen` number never makes that number free.
- Downgrading past the revision `20261222p1`, or restoring an older backup, drops the reservations: the hub then forgets which numbers it printed.
- Accepted risk: a number held only by a trashed document can be printed, and Paperless then refuses its scan. The documentation asks to empty the trash before printing a series and to mark such a number lost.
- The number logic has no Paperless client or settings in it; the callers read Paperless and pass sets and one integer.

## Enforced by

- `backend/tests/unit/asn/test_numbers.py` (`test_fill_gaps_prints_7_12_then_141`, `test_continue_needs_only_the_highest_assigned_number`, `test_free_numbers_only_inside_series_range`, `test_used_up_range_raises_series_exhausted_before_any_reserve`, `test_seen_reservation_counts_as_held`, `test_uniqueness_is_per_connection_by_integer`)
- `backend/tests/unit/models/test_asn_models.py` (`test_a_reservation_cannot_point_at_a_series_of_another_connection`, `test_a_released_number_can_be_reserved_again_under_the_same_key`)
- `backend/tests/integration/test_asn_migration.py` (`test_the_migrated_database_refuses_every_bad_row`, `test_the_migrated_tables_are_the_ones_the_models_build`)
- `backend/tests/unit/sheets/test_asn_outcome.py` (`test_outcome_apply_failed_before_start_deletes_pending`, `test_an_ended_job_keeps_its_numbers_only_when_it_may_have_printed`, `test_hand_resolve_to_free_keeps_the_number_printed`, `test_discard_sheet_keeps_all_its_numbers_printed`, `test_purge_of_a_discarded_sheet_keeps_reservations_and_the_stale_list_shows_the_code`, `test_cell_and_reservation_never_disagree_after_any_path`) and `backend/tests/unit/asn/test_settle.py` (`test_settle_cause_distinguishes_hand_resolve_from_never_started_job`): the outcome rules of item 5 for every path that settles a cell, and `test_a_hand_resolve_settles_a_stray_pending_reservation` and `test_a_run_prints_one_sheet_while_asn_reservations_settle_per_page_job` (item 5, points 3 and 1: the hook of a hand resolve, and the guard that fails when a run may print more than one sheet).
- `backend/tests/integration/api/test_asn_numbers.py` (`test_lost_and_release_answer_for_every_state`, `test_lost_number_never_in_later_free_list`, `test_seen_number_whose_document_was_deleted_stays_held`, `test_lost_against_release_on_one_number_has_one_winner`) and `backend/tests/unit/asn/test_service.py` (`test_reconcile_seen_is_idempotent`): which states mark lost and release change (only `printed`), that a `seen` or `lost` number never becomes free, and that two requests on one number have one winner.

## Revisit when

Paperless offers a read that returns the numbers in use without paging the document list.

## References

- https://github.com/strausmann/labelyard/issues/151
- `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, sections 10.2, 10.5 and 10.7
