<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0089 — A Kept label's style and direction are set per kind, and the variant follows the medium

- **Status:** Accepted
- **Date:** 2026-12-17
- **Deciders:** maintainer
- **Decision labels:** D80
- **Applies to:** `backend/app/settings_store/registry.py`, `backend/app/integrations/kept/label.py`, `backend/app/integrations/kept/styles.py`, `backend/app/inbox/layouts.py`, `backend/alembic/versions/2026_12_16_0001-20261216k1_kept_label_style.py`, the Kept rule source and the Kept default
- **Related:** 0071, 0081, 0087

## Decision

1. Each Kept kind (`container`, `place`, `thing`) has a **style** (`kept`, `name_first`, `headline`, `kind_bar`, `tower`, `classic`; default `kept`) and a **direction** (`auto`, `across`, `along`; default `auto`). The settings keys are `integrations.kept.label.<kind>.style` and `.orientation`. `along` puts the QR beside the content, `across` stacks it with the content (on a cell, across turns the cell); `auto` leaves it to the variant.
2. The **variant** (size, arrangement, QR content) is never stored. A pure function (`resolve_variant`) picks it from style, direction, kind and medium, with a fixed fallback when a style has no variant on a medium; the answer says when it fell back.
3. The 1.9.0-rc.2 label is kept as the sixth style, **Classic**. The per-kind content type and layout preset become `.classic_content_type` and `.classic_layout_preset`, read only by Classic; they keep their rc.2 choices and defaults (`qr_three_lines`, `compact`).
4. A layout of a Kept line or decision is `{"kind": "kept_style", "style", "orientation"?, "classic"?: {"content_type", "layout_preset"?}}` (`classic` only with the Classic style). The layout wins over the kind's defaults on every print path. An absent `orientation` means the kind's direction; only an explicit `auto` is automatic. A new Kept rule decision carries no layout: the integration default, then the kind's style and direction, apply.
5. The update **changes no printed label**, except that a character the font cannot draw, which rc.2 printed as an empty box, now prints `?` and invisible format characters are dropped (as in the new styles). The migration treats an install as configured when it has any trace of Kept (an `integrations.kept.*` or `webhooks.kept_label.*` settings row, a print rule or default of source `kept`, an inbox line of source `kept`). For every kind it writes style `classic` with the stored content type, preset and direction (rc.2 defaults where none was stored), and rewrites the Kept rule and default layouts to Classic layouts. A fresh install gets no rows and starts on `kept`. Parked inbox lines created before the update keep their layout.
6. The migration carries its own frozen copy of the mapping and imports nothing from `app`; a test pins it to the spec's table.
7. A line parked after the update stores the resolved style and direction. A repeated delivery after the kind's style changed is a new line, not a merge into the old one.
8. The printed code is the folded short code grouped 3 + 3 with an ASCII hyphen (`7KQ-4MZ`); Kept's U+2011 hyphen has no glyph on the printer fonts.
9. On the QL 62 mm roll a Kept label prints across only, in every style, Classic included. `along` stays a valid stored direction (tape, QL 29); on QL 62 the choice is off with its reason, and a stored `along` prints the style's automatic form with a direction note. It never fails a print and the stored value is not changed. This is a second exception to rule 5.
10. The Tower always stands across: on every roll and tape that has a Tower form (QL 62, QL 29, P-touch 18 and 24 mm), a stored `along` draws the Tower with a direction note, never another style. The chosen style wins over a stored direction it cannot take. Sheet cells are unchanged (only `across` turns a cell).

## Context

rc.2 let an admin choose a content type and a preset per kind, which is a choice of text lines, not of a label design. P5b adds designed label styles per medium. Replacing the old label silently would reprint different labels for every configured install, and labels already stuck on boxes must reprint the same.

## Rejected alternatives

- Migrating to the new default style `kept`: an update would change every printed Kept label.
- Storing the variant or size on the line: one line must print correctly on a QL roll, a tape and a sheet.
- A second Alembic revision for the rule layouts with the readers: the first revision's rows would be unreadable between two commits.
- A Kept label along the 62 mm roll: printed 2026-12-25, over 16 cm of roll per label, no use.

## Consequences

- Only an install without any Kept trace starts on the new style; every other install chooses a new style consciously, later.
- The downgrade turns the Classic keys and layouts back into the rc.2 ones; a style chosen later has no rc.2 form and becomes `qr_three_lines`.
- Settings clients read `style`, `orientation`, `classic_content_type` and `classic_layout_preset` from `label_defaults`; `content_type` and `layout_preset` are gone.

## Enforced by

- `backend/tests/integration/test_migration_20261216k1.py`
- `backend/tests/unit/integrations/test_kept_label_defaults.py`

## Revisit when

A style needs a stored size, or Kept offers label styles of its own.

## References

- Issue #551 and PR #555; spec sections 5, 6, 9.1, 9.2 and 9.4; maintainer rulings M10, M11; rc notes 2026-12-17 (item 7)
