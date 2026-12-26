<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0104 — An ASN job prints only with a matching or confirmed barcode prefix

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** maintainer
- **Decision labels:** D95
- **Applies to:** `backend/app/asn/service.py` (prefix check and confirmation), `backend/app/asn/job.py`, the routes `/api/v1/asn/connections/{id}/prefix-check` and `prefix-confirmation`
- **Related:** 0083, 0101, 0105

## Decision

1. The hub asks Paperless for its barcode prefix before every ASN job and retry. A prefix that differs from the connection's, or that the hub cannot write, refuses the job (`asn_prefix_mismatch`); it can never be confirmed.
2. When Paperless does not tell its prefix, the job is refused (`asn_prefix_unconfirmed`) until a person confirms the prefix they saw.
3. A confirmation counts for one connection, one prefix and one address. A check that reads a prefix from Paperless, or that sees another prefix or address, deletes it; so does editing the address of an added connection.
4. Prefix and address are compared again in the step that reserves; a change in between refuses with `asn_prefix_changed` and reserves nothing.
5. The label text is built from the prefix that was checked.

## Context

Paperless reads an ASN barcode only when it starts with the configured prefix, and may read another number when the prefix differs. Labels with a wrong prefix are noticed only when the documents are scanned, and the numbers are spent by then. Some Paperless set-ups do not let the hub read the prefix.

## Rejected alternatives

- Only a warning badge: the sheet is printed before anyone reads it.
- Refusing whenever the prefix cannot be read: those set-ups could not print ASN labels at all.
- A confirmation that holds for good: it would cover a later prefix or another Paperless.

## Consequences

- A connection whose prefix cannot be read needs one confirmation per prefix and address.
- Accepted gap: when the address of the default connection is moved away and back in the settings and no check runs in between, the earlier confirmation counts again (same prefix, same address).

## Enforced by

- `backend/tests/integration/api/test_asn_prefix_check.py` (among them `test_a_mismatch_can_never_be_confirmed_away`, `test_a_round_trip_of_default_that_no_check_saw_keeps_the_row_the_documented_gap`)
- `backend/tests/integration/api/test_asn_job.py::test_a_prefix_edit_between_the_check_and_the_reservation_is_refused`, `::test_the_label_text_is_built_from_the_prefix_of_the_check`
- `backend/tests/integration/api/test_asn_retry.py::test_a_retry_when_the_prefix_cannot_be_checked_needs_the_confirmation`

## Revisit when

Every supported Paperless lets the hub read the prefix.

## References

- https://github.com/strausmann/labelyard/issues/151; PR #558; spec `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 10.1
