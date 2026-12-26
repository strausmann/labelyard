<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0105 — An ASN page prints exactly the labels a person saw

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** maintainer
- **Decision labels:** D96
- **Applies to:** `backend/app/asn/job.py` (job and retry), the ASN job page of the web UI
- **Related:** 0054, 0101, 0103, 0104

## Decision

1. A job takes exactly the previewed numbers, in cell order, and never substitutes or renumbers one.
2. When a previewed number is no longer free, or the sheet or series changed since the preview (in *continue* mode also: a higher number is now taken), nothing is reserved and the answer is `asn_preview_stale` with a fresh preview, or the refusal of the series or sheet when nothing is left.
3. A retry of a failed or cancelled page prints the same numbers with the same label text on the same cells, as a new job. It refuses with `asn_series_changed` when connection or series are gone, the range no longer holds a number, or the stored text is not the text the number has now (prefix, marker, padding); a new page is printed instead.
4. A retry applies the prefix rule (0104) and asks Paperless about its numbers like a new job; a number that is taken answers `asn_number_taken`.
5. Cells and number reservations of a job or retry are stored together or not at all.

## Context

The person decides with the list in front of them, and labels are stuck on paper in that order. A silently replaced number, or a retry with another text, produces labels nobody checked. Between preview and print, documents are filed, other jobs run and settings change.

## Rejected alternatives

- Taking the next free number instead: the print differs from what was approved.
- Holding the numbers from the preview on: every abandoned preview would block numbers.
- Retrying with the text of the current settings: a page would mix two kinds of labels.
- Retrying the old text after a change: Paperless could read it as another number or not at all.

## Consequences

- A person who previews and waits may have to look again.
- A second identical request never prints the same number twice; it is stale, or gets other numbers after a new preview.

## Enforced by

- `backend/tests/integration/api/test_asn_job.py` (among them `test_job_with_stale_previewed_numbers_is_409_asn_preview_stale_with_a_fresh_preview`)
- `backend/tests/integration/api/test_asn_retry.py`, `test_asn_retry_races.py`
- `backend/tests/unit/asn/test_asn_retry_page.py`

## Revisit when

A job of several pages is introduced (0101 rule 8), or numbers are chosen without a preview.

## References

- https://github.com/strausmann/labelyard/issues/151; PR #558; spec `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 10
