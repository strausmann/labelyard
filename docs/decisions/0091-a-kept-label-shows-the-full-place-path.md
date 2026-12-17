<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0091 — A Kept thing label shows the full place path

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** maintainer
- **Decision labels:** D82
- **Applies to:** `backend/app/integrations/kept/lines.py`, `backend/app/integrations/kept/path.py`, `backend/app/integrations/kept/label.py`, `frontend/src/features/lookup/LabelSources.tsx`
- **Related:** 0081

## Decision

1. Line 2 of a thing label is the full place path as Kept shows it, steps joined by ` › ` (`UG › Büro`). The location's name is left out. This holds for the five new styles. Classic keeps rc.2's `In <last step>` (0089). The line source `in_place` is gone: the source of line 2 for a thing is `place_path`, as for a place.
2. A thing outside any place (a final `Unplaced` step in the webhook path, the `isUnplaced` flag in the lookup) has no path line and prints two lines.
3. A path that does not fit one drawn line is cut at the front with `…` by `fit_path`, so the last steps stay (`… › Regal 2 › Fach 3`); `last_steps` keeps only that many final steps first for narrow media. The text bound stays `PATH_MAX` steps and `LINE_MAX` characters.

## Context

The P4 rule printed only the last step (`In Shelf 2`, mockup p4-06). The maintainer wants the path as Kept shows it, because a thing's whole route is what people look for. This replaces that rule for things.

## Rejected alternatives

- Keeping `In <last step>` and adding the path elsewhere: a second place line costs a line on every label.
- Cutting the path at the end: the last steps say most about where the thing is.

## Consequences

- A stored Kept snapshot keeps its old line 2 until it is built again.
- Frontend sources for a thing now report `place_path`; the client has no word for `in_place` any more.

## Enforced by

- `backend/tests/unit/integrations/test_kept_lines.py`
- `backend/tests/unit/integrations/test_kept_path.py`

## Revisit when

Kept shows the location in its own path, or a medium needs a different cut.

## References

- Issue #551; spec section 7
