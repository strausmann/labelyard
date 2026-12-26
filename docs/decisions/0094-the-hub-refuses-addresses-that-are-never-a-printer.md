<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0094 — The hub refuses addresses that are never a printer

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** Björn Strausmann
- **Decision labels:** D85
- **Applies to:** every connection to a printer: print, status, SNMP, IPP, and saving a printer; `backend/app/printer_backends/target.py`
- **Related:** 0050, 0056

## Decision

1. The hub opens no printer connection to a link-local, multicast or unspecified address, however it is spelled (IPv4 inside IPv6 included).
2. IPP also refuses loopback. Tape printers keep it: a hub on host networking reaches a USB bridge on its own machine that way.
3. Every connection resolves the name once, drops forbidden answers and connects to an address it has judged. It refuses only when no allowed answer is left. IPP follows no redirect.
4. Private addresses and container names are allowed.
5. A refusal is `printer_target_forbidden` and is not retried.

## Context

An address entered by an admin could reach the hub's own services or link-local metadata, and a name can change its answer between the save and the print. A check at save alone does not hold.

## Rejected alternatives

- A list of allowed subnets: breaks ordinary home setups.
- Refuse loopback for tape printers too: breaks the USB bridge.
- Refuse a name as soon as one answer is forbidden: a printer that also announces a link-local address would be lost.

## Consequences

- A page printer stored under loopback (CUPS on the hub's machine) needs its network address or container name; the upgrade page says so.
- Accepted risk: an admin key can make the hub open a TCP connection to its own machine through a tape printer on loopback.

## Enforced by

- `backend/tests/unit/printer_backends/ipp/test_target_guard.py`, `backend/tests/unit/printer_backends/test_tape_target.py`, `backend/tests/integration/api/test_printer_target_guard.py`

## Revisit when

- A supported setup needs IPP over loopback.

## References

- #353
