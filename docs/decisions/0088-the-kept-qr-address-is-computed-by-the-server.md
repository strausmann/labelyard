<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0088 — The QR address of a Kept delivery is computed by the server

- **Status:** Superseded by 0090
- **Date:** 2026-12-16
- **Deciders:** maintainer
- **Decision labels:** D79
- **Applies to:** `backend/app/inbox/kept_execute.py`, `backend/app/integrations/kept/label.py`, `backend/app/integrations/links.py`
- **Superseded by:** 0090
- **Related:** 0033, 0081

## Decision

1. The address printed in a Kept delivery's QR code is `<integrations.kept.web_url>/l/<short_code>`, built by the server with `stored_code_link`. The payload's `label_url` is never read.
2. Without a web address a QR layout cannot print: a print now on a roll or tape printer answers `422 web_address_required`; on a page printer the delivery is accepted and the sheet print refuses it only when the sheet draws a code (the job fails with `web_address_required`; a sheet without QR prints the label as text); a parked line stores no code.
3. A parked line never holds a code, whether or not an address is set: the snapshot is stored without `qr_payload`, and the print path builds the code from the address as it is then.
4. The check for a roll or tape runs in the executor's prepare stage, before the delivery is reserved, so a refused fresh delivery stores nothing.

## Context

ADR 0033 says printed QR payloads are computed by the server. Kept's code is its web address, so a sender-chosen `label_url` would let anyone who can sign a delivery put any address into a printed code, and a stored link would survive a change of the address.

## Rejected alternatives

- Using `label_url` as a fallback: a sender-chosen address must never reach a printed QR.
- Storing the code in a parked snapshot: it goes stale when the web address changes.

## Consequences

- A hub without a Kept web address parks labels fine and prints them later once the address is set.

## Enforced by

- `backend/tests/integration/api/test_kept_label_webhook_routing.py`

## Revisit when

Kept signs the address it wants printed.

## References

- Issue #489; spec section 8.3
