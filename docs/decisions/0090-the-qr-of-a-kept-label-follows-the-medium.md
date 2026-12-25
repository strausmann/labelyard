<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0090 — The QR of a Kept label follows the medium

- **Status:** Accepted
- **Date:** 2026-12-17
- **Deciders:** maintainer
- **Decision labels:** D81
- **Applies to:** `backend/app/integrations/kept/label.py`, `backend/app/inbox/kept_execute.py`, `backend/app/services/print_service.py`, `backend/app/sheets/print_service.py`, `backend/app/inbox/resolve.py`, `backend/app/inbox/sources.py`
- **Supersedes:** 0088
- **Related:** 0033, 0071, 0081

## Decision

1. What the QR code holds is decided by the variant that prints (`kept_qr_content` names it; the address reaches a print through `printable_label`, the bare code is drawn by the renderers from the facts' own folded code). `address` is `<integrations.kept.web_url>/l/<short_code>`, built by the server with `stored_code_link`; the payload's `label_url` is never read. `short_code` is the bare 6-character code (QR version 1), folded from the item's own code, never text a caller supplied. `none` has no code.
2. The address is on QL 62 and 29, P-touch tape from 12 mm and every sheet cell with `allow_qr`; the bare code is on 9 and 6 mm tape; 3.5 mm tape has none. Classic keeps the address wherever it draws (QL 62, QL 102, P-touch 12, 18 and 24 mm, cells with `allow_qr`) and falls back to the Kept style on QL 29 and on 9, 6 and 3.5 mm tape (bare code on 9 and 6 mm, text on 3.5 mm).
3. A web address is needed only where the variant that prints carries it (`needs_web_address(content_type, kept, tape_mm)`); QL 102, which has no Kept variants, follows its plain content type. Without one, a print that needs it answers `422 web_address_required`: a lookup print asks the variant of the tape it prints on, a sheet asks the variant of its cell (a sheet type without QR prints the label as text), a parked line stores no code and builds it when it prints.
4. The webhook reads the loaded tape while it prepares (`PrintService.loaded_tape_mm`) and refuses before the delivery is reserved, so a refused fresh delivery stores nothing. A tape that cannot be read skips the check; the deferred job then decides at the tape it finds and fails with `web_address_required` (`A web address is required for this label.`) when that variant needs the address.

## Context

Kept's code is its web address, so a sender-chosen address must never reach a printed QR (0033). The narrow tapes cannot hold the address legibly, so 9 and 6 mm tape carry the short code instead, and a label that carries no address needs none.

## Rejected alternatives

- The address on every medium: it does not scan on 9 and 6 mm tape.
- Refusing without an address everywhere: a bare-code label prints without one.
- Reading the tape only in the deferred job: the delivery would be reserved and the sender told too late.

## Consequences

- A hub without a Kept web address prints the 9 and 6 mm labels and parks every label.
- The lookup stays an advice (`label_blocked`, `label_blocked_for: address`); only the variants that draw the address are blocked.

## Enforced by

- `backend/tests/unit/integrations/test_kept_qr_content.py`
- `backend/tests/integration/test_kept_print_without_web_address.py`

## Revisit when

Kept signs the address it wants printed, or a narrow tape reads the address.

## References

- Issue #551; ADR 0088 (superseded)
