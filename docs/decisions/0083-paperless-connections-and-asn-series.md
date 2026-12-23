<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0083 — Paperless connections have their own number space, and a connection prints through explicit series

- **Status:** Accepted
- **Date:** 2026-12-23
- **Deciders:** maintainer
- **Decision labels:** D74
- **Applies to:** `backend/app/asn/connections.py`, `backend/app/asn/series.py`, `backend/app/asn/text.py`, `backend/app/api/routes/asn_admin.py`, the tables `paperless_connections` and `asn_series`, `/api/v1/asn/connections`
- **Related:** 0082, 0049, 0073

## Decision

1. A connection is one Paperless instance with its own address, sealed token, instance prefix and integer number space. `default` is the connection of the settings (`integrations.paperless.*`) and has no row; its slug is reserved and every slug is immutable. Every connection must be a different Paperless: a second connection with the same address (host, effective port and path, whatever the scheme) is refused with `paperless_connection_address_in_use`, also against `default`. A settings change that makes `default` equal to another connection cannot be refused by the store; both connections then show `address_shared`.
2. The token is sealed with the secret box and bound to its address: a changed scheme, host, port or path needs the token again, for a save and for a probe with unsaved values. A token is never in an answer, a log line, an audit entry, an error or the OpenAPI document. Every write and the probe need the admin scope; a print key reads only the list (no address) and the series.
3. A connection holds series, and a job names one. There is no implicit series. A series has a name, a marker, a range inside 1 to 4294967295 and a padding of 3 to 10. Ranges of one connection never overlap, touching ends included; other connections are other number spaces.
4. The label text is `<instance prefix>-<marker>-<zero-padded number>` (`ASN-GEM-20107`), and `<instance prefix><number>` without a marker. It starts with the instance prefix. Digits belong to the number only: Paperless removes every non-digit after the prefix and parses an integer, so a marker is up to eight letters A to Z. The API accepts any case and stores upper case; the table check and the label text accept capitals only. A digit in a marker is `asn_marker_has_digits`.
5. A connection with series or reservations cannot be removed, and neither can `default`. A series with reservations cannot be deleted; a range edit that leaves a held number outside is refused. A marker edit keeps every reservation. Each check and its write run in one transaction under the write lock, so two writes at once cannot both pass.
6. The hub holds at most 20 connections besides `default`, and a connection at most 16 series (the number of ranges the client reads at once).

## Context

The operator wanted persons, shared documents and business numbering kept apart, with a label that Paperless parses correctly. Paperless has one barcode prefix per instance and reads the digits after it as the number, which fixes where a marker may carry digits and why two connections with one address would print the same number twice.

## Rejected alternatives

- One connection with several prefixes: Paperless has one barcode prefix per instance.
- An implicit series per connection: a job could print without a range, and a reservation would have no series row.
- Compare ranges across all connections: it refuses ranges that are in different number spaces.
- Detect aliases of one host (other DNS name, IP): not decidable from the address; the documentation says every connection must be a different Paperless.

## Consequences

- A connection cannot print before a series exists; the interface says "Add a series first".
- Two names for one Paperless go unnoticed; the numbers are then separate in the hub and can collide in Paperless.
- The probe warns about a token that does not see every document and never blocks a job.

## Enforced by

- `backend/tests/unit/asn/test_series_validation.py` (`test_marker_with_digit_refused`, `test_same_range_on_different_connections_accepted`, `test_one_marker_rule_for_the_api_the_table_and_the_label_text`)
- `backend/tests/integration/api/test_asn_connections.py` (`test_changing_url_requires_token_again`, `test_token_never_in_response_logs_or_errors`, `test_two_creates_of_one_address_at_once_make_one_connection`)
- `backend/tests/integration/api/test_asn_series.py` (`test_two_overlapping_series_at_once_make_one`, `test_range_edit_excluding_a_reservation_is_refused`)

## Revisit when

The operator decides how documents in the Paperless trash are treated (spec 10.8), or Paperless offers more than one barcode prefix per instance.

## References

- https://github.com/strausmann/labelyard/issues/151
- `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 10.7
