<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0103 — The hub stops in a fixed order within Docker's stop time

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** maintainer
- **Decision labels:** D94
- **Applies to:** `backend/app/shutdown.py`, `backend/app/main.py` (lifespan), `backend/app/services/print_queue.py`, `page_job_runner.py`, the `--timeout-graceful-shutdown` of `backend/Dockerfile`
- **Related:** 0039, 0043, 0047, 0062

## Decision

1. From SIGTERM or SIGINT every way into the print queue refuses with `503 hub_stopping` and `Retry-After`; nothing is stored for a refused request. Labels of the same request that were already accepted stay.
2. Jobs that only wait stay `queued` and print after the restart. A delayed Grocy sheet label not yet handed to the queue ends as interrupted and frees its cell. Open event streams end themselves at the signal.
3. A print in flight gets until the signal plus 5 s. A tape job that surely never reached the printer is recorded as not started and frees what it held; one that may have printed is recorded as outcome unknown and holds its sheet cells and ASN numbers.
4. A page job gets that wait only while its document is uploading, and is cut as soon as the document is out. In every other phase it is cut at once and settled or tracked again at the next start.
5. Every lifespan shutdown step has a cap; a failed or cut step is logged by name and does not skip the later ones. All caps and waits added up stay clearly below the 10 s of `docker stop` (at most 8.5 s); uvicorn's graceful timeout is 1 s.

## Context

Uvicorn waits for open connections before it shuts the application down, and an event stream stays open for minutes: the hub was killed by Docker before its own shutdown ran. A killed print leaves unknown whether a label exists.

## Rejected alternatives

- Finishing the whole queue before stopping: it cannot fit into the stop time.
- Asking operators for a longer `stop_grace_period`: every installation would have to change its Compose file.
- Cutting every print at the signal: a label about to finish would be of unknown outcome.
- Waiting for the printer to finish a page job: it can take minutes, and the job is tracked again after the restart.

## Consequences

- A client gets `503` during a restart and has to send again.
- An upload that outlasts the wait leaves cells unconfirmed and numbers held for a person to resolve.
- Accepted risk: a second SIGTERM or SIGINT makes uvicorn exit without the shutdown steps; a print in flight is then settled as unknown at the next start.

## Enforced by

- `backend/tests/unit/test_shutdown_budget.py` (rule 5 and the Dockerfile value)
- `backend/tests/integration/test_lifespan_shutdown.py`, `test_sigterm_with_open_stream.py`, `test_stop_cut_sheet_job_sources.py`
- `backend/tests/unit/services/test_print_queue_drain.py`, `test_print_queue_stop_page_phases.py`
- `backend/tests/integration/api/test_hub_stopping.py`, `test_asn_job_stopping.py`, `test_kept_label_webhook_stopping.py`, `test_sheet_routes_stopping.py`
- `backend/tests/unit/api/test_print_routes_document_hub_stopping.py`

## Revisit when

The hub runs where the stop time differs from 10 s, or a backend needs longer than 5 s to send one label.

## References

- Issue #151; PR #558; `backend/app/shutdown.py` (the time table)
