<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0084 — A sheet printed by the ASN job is tagged and takes no other label

- **Status:** Accepted
- **Date:** 2026-12-23
- **Deciders:** maintainer
- **Decision labels:** D75
- **Applies to:** `backend/app/models/sheet.py` (`Sheet.asn`), `backend/app/sheets/reservation.py` (`check_asn_targets`, `reserve`, `reserve_exact`), `backend/app/sheets/print_service.py`, `backend/app/sheets/grocy_sheet.py` (`choose_grocy_sheet`), `backend/app/repositories/sheets.py`, `backend/app/api/routes/asn.py`, `GET /api/v1/asn/sheets`, `frontend/src/features/sheets/print/`
- **Related:** 0053, 0054, 0082, 0083

## Decision

1. A sheet the Paperless ASN job prints is tagged (`sheets.asn`, set when the sheet is created, never by a request). Sheets from before 1.9.0 are not tagged and behave as before.
2. A tagged sheet takes labels from the ASN job only. Every other path that names a sheet is refused with `409 sheet_reserved_for_asn`, one registered code with one fixed text and no detail: the sheet print and its preview, the inbox sheet print and its preview, and the retry of an old page job; the Grocy and Kept filler treats the refusal like a sheet that is gone and chooses again. The check runs where the cells are reserved, under the sheet write lock, on the views the plan decides on, because the deferred Grocy and Kept labels and the retries reach the reservation without a route, and the ASN job's own pages need the same place to be allowed. The preview and the dry plan of a print run it earlier, to refuse before any lookup. A discarded sheet is refused as discarded (`sheet_discarded`) before anything else, on every path. No code path tags an existing sheet (decision 1), so the checks for "tagged since the choice" and "tagged since the first attempt" are defence in depth.
3. The automatic choices skip tagged sheets: the Grocy and Kept filler (`choose_grocy_sheet`), the sheet chooser of the print page and the print inbox (`fittingFirst`, the offered sheets), and the sheet a link or a scan names (the chooser says the sheet is reserved). The sheet list shows tagged sheets with their flag; `GET /api/v1/asn/sheets?type=` lists the tagged sheets of a type that still have a free cell, for the job's "use up a started sheet".
4. The ASN job passes the internal `allow_asn=True` to the print and the reservation, and only that module (`backend/app/asn/job.py`) may: no request model carries `allow_asn` or `asn`. With it the run fills tagged sheets only (`sheet_not_asn` for an untagged one) and a new sheet is created tagged.
5. A hand mark on a tagged sheet stays allowed, and so do the prints of the sheet's own code (the back of the liner, the margin code): they put no label of another source on a cell.

## Context

Spec section 10.1 keeps ASN labels apart from other labels so that a sheet of numbered labels is never mixed with Grocy or inbox labels. The sheet archive (ADR 0053, 0054) reserves cells under one write lock, which is the place where every print onto a sheet meets, so one check there covers every route and every deferred path.

## Rejected alternatives

- Check only in the routes: a deferred Grocy label and a retry reach the reservation without a route, and the ASN job would need a second way in.
- Mark the sheet by a source on its cells: an empty ASN sheet would not be tagged yet.
- Hide tagged sheets from the sheet list: the person must still find and read them.
- Let a request ask for the tag: a client could then open a sheet the job never printed.

## Consequences

- A retry of a page onto a tagged sheet is refused like any other print, except the retry of a failed ASN page: the jobs page calls a function of `asn/job.py` that passes `allow_asn` and checks the numbers again.
- A tagged sheet stays tagged for life; it is used up by the job or discarded.

## Enforced by

- `backend/tests/unit/sheets/test_asn_sheets_excluded.py` (`test_the_asn_job_never_fills_a_sheet_that_is_not_tagged`, `test_grocy_filler_skips_asn_sheets`, `test_a_discarded_asn_sheet_is_refused_as_discarded_by_the_reservation`; defence in depth: `test_a_sheet_tagged_after_it_was_chosen_is_refused_under_the_lock`)
- `backend/tests/integration/api/test_asn_sheets.py` (`test_explicit_target_asn_sheet_refused_on_the_sheet_print_route`, `test_explicit_target_asn_sheet_refused_on_the_inbox_sheet_route`, `test_refusal_is_one_registered_code_with_fixed_text`, `test_back_side_and_margin_code_print_on_an_asn_sheet`)
- `backend/tests/integration/api/test_asn_sheet_plumbing.py` (the flag reaches `print_sheets`, `preview` and `retry_sheet_page`)
- `backend/tests/unit/api/test_asn_sheet_entry_points_guard.py` (`test_every_route_taking_a_sheet_code_refuses_asn_sheets_or_is_allowlisted`, `test_asn_job_path_is_the_only_caller_with_allow_asn`, `test_only_the_known_callers_reach_the_reservation`)
- `frontend/src/features/sheets/print/SheetPicker.test.tsx`, `frontend/src/features/sheets/print/SheetSection.asn.test.tsx`

## Revisit when

A person needs to turn an ordinary sheet into an ASN sheet, or an ASN sheet back into an ordinary one.

## References

- https://github.com/strausmann/labelyard/issues/151
- `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 10.1
