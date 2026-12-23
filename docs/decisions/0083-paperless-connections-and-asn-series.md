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
- **Related:** 0082, 0049, 0069, 0073

## Decision

1. A connection is one Paperless instance with its own address, sealed token, instance prefix and integer number space. `default` is the connection of the settings (`integrations.paperless.*`) and has no row; its slug is reserved and every slug is immutable. Its display name is the setting `integrations.paperless.name` (default `Paperless`, at most the 64 characters of a table connection's name); the slug stays `default`.
2. Every connection must be a different Paperless. A create or an address edit whose address names the same place as another connection, `default` included, is refused with `paperless_connection_address_in_use`. Two addresses name the same place when host, effective port and path agree after this normalisation, and only this: the scheme is ignored; the host is lower case, without one trailing dot, an IPv6 address in its compressed text form and an internationalised name in its IDNA form; an explicit default port (80 or 443) and no port are one and the same, and the two default ports are one; the path has its unreserved percent-escapes decoded and the others in upper case, dot segments removed, no trailing slash and no trailing `/api`; query and fragment count for nothing. The address is stored and used as typed; only the comparison is normalised, by the HTTP library's parser, not by a parser of our own. An address that cannot be parsed has no key and never raises. Aliases of one host (another DNS name, an IP) cannot be told apart from the text and stay undetectable. A settings change that makes `default` equal to another connection cannot be refused by the store; both connections then show `address_shared`, and the settings page and the list must show that warning.
3. The token is sealed with the secret box and bound to its address: a changed scheme, host, port or path (compared strictly, not as in rule 2) needs the token again, for a save and for a probe with unsaved values. A token is never in an answer, a log line, an audit entry, an error or the OpenAPI document. Every write and the probe need the admin scope; a print key reads only the list (no address) and the series. A prefix confirmation belongs to the Paperless it was given for: a removed connection and an address edit to another place delete it.
4. A connection holds series, and a job names one. There is no implicit series. A series has a name, a marker, a range inside 1 to 4294967295 and a padding of 3 to 10. Ranges of one connection never overlap, touching ends included; other connections are other number spaces. An overlap names the series it runs into (id, name, range) in structured fields.
5. The label text is `<instance prefix>-<marker>-<zero-padded number>` (`ASN-GEM-20107`), and `<instance prefix><number>` without a marker. It starts with the instance prefix. Digits belong to the number only: Paperless removes every non-digit after the prefix and parses an integer, so a marker is up to eight letters A to Z. The API accepts any case and stores upper case; the table check and the label text accept capitals only. A digit in a marker is `asn_marker_has_digits`.
6. A connection with series cannot be removed, and neither can `default`. A series with a held reservation (`pending`, `printed`, `seen`, `lost`) cannot be deleted; one whose reservations are all `released` can, and its released rows go in the same transaction. A range edit that leaves a held number outside is refused. A marker edit keeps every reservation. Each check and its write run in one transaction under the write lock, so two writes at once cannot both pass.
7. A probe never holds a database connection or transaction (ADR 0069 rule 3). One probe per connection runs at a time and every caller shares it; a caller that goes away does not stop it. The list and the detail answer at once with the last known state, or `checking` while there is none. A save answers without asking Paperless, as the settings save does for the other integrations: it invalidates the cached state and the next read asks again.
8. The hub holds at most 20 connections besides `default`, and a connection at most 16 series (the number of ranges the client reads at once).

## Context

The operator wanted persons, shared documents and business numbering kept apart, with a label that Paperless parses correctly. Paperless has one barcode prefix per instance and reads the digits after it as the number, which fixes where a marker may carry digits and why two connections with one address would print the same number twice. A Paperless can hang for the whole timeout, so a probe must not hold a pooled database connection or make a save wait.

## Rejected alternatives

- One connection with several prefixes: Paperless has one barcode prefix per instance.
- An implicit series per connection: a job could print without a range, and a reservation would have no series row.
- Compare ranges across all connections: it refuses ranges that are in different number spaces.
- Detect aliases of one host (other DNS name, IP): not decidable from the address; the documentation says every connection must be a different Paperless.
- A hand-written address parser: the HTTP library's parser, the IDNA package and `ipaddress` are the tested ones.

## Consequences

- A connection cannot print before a series exists; the interface says "Add a series first".
- Two names for one Paperless go unnoticed; the numbers are then separate in the hub and can collide in Paperless.
- The probe warns about a token that does not see every document and never blocks a job.
- A list or a detail read right after a save shows `checking` and the interface asks again.

## Enforced by

- `backend/tests/unit/asn/test_series_validation.py` (`test_marker_with_digit_refused`, `test_same_range_on_different_connections_accepted`, `test_one_marker_rule_for_the_api_the_table_and_the_label_text`)
- `backend/tests/unit/asn/test_address_key.py` (`test_written_another_way_is_one_address`, `test_aliases_of_one_host_stay_undetectable`)
- `backend/tests/integration/api/test_asn_connections.py` (`test_changing_url_requires_token_again`, `test_token_never_in_response_logs_or_errors`, `test_two_creates_of_one_address_at_once_make_one_connection`)
- `backend/tests/integration/api/test_asn_probes.py` (`test_parallel_requests_make_one_probe_and_hold_no_database_connection`, `test_a_save_answers_at_once_and_asks_paperless_nothing`)
- `backend/tests/integration/api/test_asn_series.py` (`test_two_overlapping_series_at_once_make_one`, `test_range_edit_excluding_a_reservation_is_refused`)

## Revisit when

The operator decides how documents in the Paperless trash are treated (spec 10.8), or Paperless offers more than one barcode prefix per instance.

## References

- https://github.com/strausmann/labelyard/issues/151
- `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 10.7
