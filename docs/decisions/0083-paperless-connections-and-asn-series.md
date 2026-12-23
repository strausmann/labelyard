<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0083 — Paperless connections have their own number space, and a connection prints through explicit series

- **Status:** Accepted
- **Date:** 2026-12-23
- **Deciders:** maintainer
- **Decision labels:** D74
- **Applies to:** `backend/app/asn/connections.py`, `backend/app/asn/series.py`, `backend/app/asn/text.py`, the tables `paperless_connections` and `asn_series`, `/api/v1/asn/connections`
- **Related:** 0082, 0049, 0069, 0073

## Decision

1. The hub has several Paperless connections, each one Paperless instance with its own address, sealed token, instance prefix and integer number space. `default` is the connection of the settings (`integrations.paperless.*`); it has no row and its slug is reserved. Every connection is a different Paperless: an address belongs to one connection, compared by a fixed normalisation (spec 10.7), and aliases of one host are not detected.
2. A connection holds several series, and a job names one. There is no implicit series. A series has a name, a marker, a range inside 1 to 4294967295 and a padding of 3 to 10. Ranges of one connection never overlap, touching ends included; other connections are other number spaces.
3. The label text is `<instance prefix>-<marker>-<zero-padded number>` (`ASN-GEM-20107`), and `<instance prefix><number>` without a marker. It starts with the instance prefix. Digits belong to the number only, so a marker is up to eight letters A to Z; the API accepts any case and stores upper case.

## Context

The operator wanted persons, shared documents and business numbering kept apart. Paperless has one barcode prefix per instance, removes every non-digit after it and parses an integer, so a marker cannot carry digits and two connections with one address would print the same number twice.

## Rejected alternatives

- One connection with several prefixes: Paperless has one barcode prefix per instance.
- An implicit series per connection: a job could print without a range, and a reservation would have no series row.
- Compare ranges across all connections: it refuses ranges that are in different number spaces.
- Detect aliases of one host (other DNS name, IP): not decidable from the address.

## Consequences

- A connection cannot print before a series exists; the interface says "Add a series first".
- Two names for one Paperless go unnoticed; the numbers are then separate in the hub and can collide in Paperless.
- The address normalisation, the token binding, the probes, the limits and the removal rules are specified in spec 10.7 and may change without a new decision.

## Enforced by

- `backend/tests/unit/asn/test_series_validation.py` (`test_marker_with_digit_refused`, `test_same_range_on_different_connections_accepted`, `test_one_marker_rule_for_the_api_the_table_and_the_label_text`)
- `backend/tests/unit/asn/test_address_key.py` (`test_written_another_way_is_one_address`, `test_aliases_of_one_host_stay_undetectable`)
- `backend/tests/integration/api/test_asn_connections.py` (`test_two_creates_of_one_address_at_once_make_one_connection`)
- `backend/tests/integration/api/test_asn_series.py` (`test_two_overlapping_series_at_once_make_one`, `test_range_edit_excluding_a_reservation_is_refused`)

## Revisit when

The operator decides how documents in the Paperless trash are treated (spec 10.8), or Paperless offers more than one barcode prefix per instance.

## References

- https://github.com/strausmann/labelyard/issues/151
- `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 10.7 (address key, token binding, probes, limits, removal)
- ADR 0049 and 0073 (sealed, address-bound tokens), ADR 0069 (no database connection during a probe)
