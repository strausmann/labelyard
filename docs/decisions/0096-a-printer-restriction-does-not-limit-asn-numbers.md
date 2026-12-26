<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0096 — A printer restriction of an API key does not limit ASN numbers

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** maintainer
- **Decision labels:** D87
- **Applies to:** `backend/app/api/routes/asn.py`
- **Related:** 0082 (ASN numbers), 0095 (rule 9: the same for sheets)

## Decision

1. Marking an ASN lost, releasing it and confirming a barcode prefix need the `print` scope and nothing more. A key restricted to printers may do all three for every Paperless connection.
2. Printing ASN labels stays restricted: the job names its page printer, and a restricted key must be allowed to use it.

## Context

A number belongs to a Paperless connection and a sheet, not to a printer; the printer of a reservation is only where it came out. The security audit of 1.9.0 asked whether a restricted key should be kept away from the number routes.

## Rejected alternatives

- Refuse restricted keys: the device that printed a spoiled sheet could no longer mark its numbers lost.
- Compare with the printer of the reservation: a sheet can be fed into another printer later, and older numbers have none.

## Consequences

- Accepted risk: a restricted key can burn numbers, or free one whose label still exists. A release needs a confirmation, both actions are audited, and Paperless refuses the scan of a duplicate number.

## Enforced by

- Not enforced (accepted risk); the API page names it.

## Revisit when

A key can be restricted to Paperless connections.

## References

- Pull request #558; security audit of 1.9.0
