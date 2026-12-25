<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 1.9.0 P5b: Kept label layouts per medium

- **Date:** 2026-12-16
- **Status:** approved 2026-12-16; the open questions of section 16 are answered (2026-12-16) and written into the text; mockups (section 12) are approved by this page's PR (#550), ADRs (section 14) gate the merges
- **Milestone:** [1.9.0](https://github.com/strausmann/labelyard/milestone/9), package **P5b**, issue [#551](https://github.com/strausmann/labelyard/issues/551). Refs #489, #173.
- **Builds on:** [`2026-12-15-p4-integration-layer-design.md`](2026-12-15-p4-integration-layer-design.md) (Kept plugin, the three label kinds, the approved QL 62 container label p4-06), [`2026-12-15-p5a-kept-webhook-design.md`](2026-12-15-p5a-kept-webhook-design.md) (label from the payload, the Kept rule source), ADR 0071 (spool labels offer only layouts that fit the tape), 0081, 0087, 0088.
- **Mockups:** [`docs/designs/1.9.0/p5b-01-kept-label-layouts.html`](../../designs/1.9.0/p5b-01-kept-label-layouts.html), views overview, ql62, ql29, tape and sheets; PNGs in `docs/designs/1.9.0/png/p5b-01-kept-label-layouts-*-1280-light.png`.
- **Decision marking:** **"M#"** is a maintainer decision of 2026-12-16 (section 2); **"B#"** is a builder's call of this document (section 15); **"Q#"** is a question the maintainer answered (section 16).

## 1. Intent

Kept labels print today in one layout (`qr_three_lines`, preset `compact`), and only on the QL 62 mm roll is the Kept line map agreed. The label does not look like a Kept label, there is nothing for P-touch tape, QL 29 or label sheets that knows Kept, and the setting asks the admin for an exact layout preset that only makes sense for one medium.

P5b makes the label **follow the medium**. An admin chooses a **style** per kind of item (thing, container, place); the hub picks the **variant** of that style that fits the roll, tape or sheet cell the label is printed on, and falls back where a style cannot be drawn. The styles and variants of the mockups are built, and combinations that cannot work are not offered (`docs/learnings/print-feasibility.md`).

## 2. Maintainer decisions (2026-12-16, binding)

| # | Decision |
|---|---|
| **M1** | Build the styles of the mockups: **Kept style** (QR left, code bold, name, small place path, as Kept draws its own label), **Name first**, **Headline** and **Kind bar** (large media: QL 62, sheets) and **Tower** (portrait: QL 62, QL 29, portrait sheet cells). Scope is the variants in the mockups; impossible combinations are as marked there. The issue counts four styles, the later list of the new select names five entries; see Q1. |
| **M2** | The Kept code is shown grouped like Kept shows it (section 6). |
| **M3** | On 9 mm and 6 mm tape the QR may carry the bare short code (QR version 1, larger modules); 12 mm and up carry the full address `<web>/l/<code>`. |
| **M4** | The layout is chosen **automatically per medium**. The setting per kind is a **style** (plus the print direction, M7); the hub picks the variant for the loaded tape, roll or sheet cell, and the size follows the medium. This replaces the exact per-kind layout preset `integrations.kept.label.<kind>.layout_preset` and the content type, which live on as Classic's two values (M11). Stored values migrate to Classic, not to the Kept style (M11, section 9.2). |
| **M5** | A thing label shows the full place path without the location (`UG › Büro`), as Kept does; the P4 rule "In <last step>" goes, **except in Classic (M11), which keeps it**. The Kept style uses Kept's form; the other styles are decided in section 7 and marked as a proposal. |
| **M6** | In the **print inbox**, the layout select of a Kept line no longer lists the generic hub layouts ("QR code, code and title", "QR code and code", "QR code, code, title and detail", "QR code only", "Code and title, without QR code", "Code only, without QR code"). For a Kept line it offers the styles instead: Kept style, Name first, Headline, Kind bar, Tower and Classic (M11). |
| **M7** | Besides the style the person chooses the **orientation of the label on the medium**, for rolls, tape and sheet cells alike. In one orientation the QR code sits **left of** the rest of the content (side by side), in the other **above or below** it (stacked). The maintainer's words: a landscape label printed upright on a 62 mm roll came out across the roll; he does not want a 62 × 100 mm label but "the label with at most 62 mm height and a flexible width following the content". On rolls this is the existing `LabelOrientation` (`across`, `along`). The size is never chosen. How the choice meets each medium is section 5.5. |
| **M8** | The five new styles are Kept style, Name first, Headline, Kind bar and Tower (the inbox select), plus Classic (M11); the fallback between the related styles Name first and Headline stays (section 5.3). |
| **M9** | The Settings per-kind default is the style choice plus the direction (size follows the medium); stored values migrate to **Classic** (M11). The rule editor for Kept decisions shows **only** the Kept styles, Classic (with its content type and preset) and the direction, not the generic layouts. |
| **M10** | The code is shown "like Kept": the 3 + 3 grouping with a hyphen, no underscore. Kept uses a non-breaking hyphen (U+2011); the printer fonts are checked in section 6. |
| **M11** | *(2026-12-17, replaces the migration target of M9; corrected the same day after the foreign review)* A **sixth style, Classic**, is the 1.9.0-rc.2 label **exactly**: QR left, name, line 2, `Kept <code>`, drawn by the generic layout with the content type, preset and orientation stored for rc.2; line 2 of a thing stays **`In <last step>`** (M5 does not apply to Classic). rc.2 labels are already stuck on containers and reprints must look the same. Classic is offered for **every kind** and draws where rc.2's label was sound: QL 62 (across; along until M12), QL 102, P-touch 12, 18 and 24 mm and sheet cells. **It falls back (section 5.3) with `fallback_from == classic` and the dialog note on QL 29, where rc.2 refused, and on 9, 6 and 3.5 mm tape (maintainer, 2026-12-17), where rc.2's full-address QR had 1.59, 0.97 and 0.69 dots per module and did not scan on 6 and 3.5 mm: the Kept style draws there, with the bare code on 9 and 6 mm and text only on 3.5 mm.** An `across` on P-touch tape or on a cell, which rc.2 refused or never turned, draws along and says so. Where Classic draws, the QR holds the address. Every install that had the Kept integration configured (any trace of it: an `integrations.kept.*` or `webhooks.kept_label.*` row, a Kept rule or default, an inbox line of source `kept`) migrates to Classic **for all three kinds**, keeping the stored values or the rc.2 defaults (`qr_three_lines`, `compact`, `across`), together with the Kept rules and defaults; a fresh install defaults to the Kept style. An update therefore changes no printed label (section 9.2), except as M12 says. |
| **M12** | *(2026-12-25, after printing the labels on the QL 62 mm roll)* On the **QL 62 mm roll a Kept label prints across only**, in every style, Classic included: along it is over 16 cm of roll per label and of no use. `along` stays a valid stored direction (tape, QL 29). On QL 62 the direction is off with its reason (`ql62_across_only`; the Tower keeps `tower_is_stacked`), and a stored `along` (kind, line, rule, webhook) prints the style's automatic form with a direction note; it never fails a print and the stored value is not changed. Nothing else changes: QL 29 along, P-touch tape along, cells and the generic along layout of other content types. |

## 3. Goals, non-goals, anti-goals

**Goals**

1. Each kind has a style and a direction setting; a thing, a container and a place print in the Kept style, direction automatic, by default.
2. For every medium Labelyard prints Kept labels on (QL 62 across, QL 29, P-touch tape 24 to 3.5 mm, label sheets), exactly one variant is drawn for a given style, chosen by a pure function of the style and the medium (section 5).
3. A style with no variant on a medium falls back in a fixed order and never fails the print (section 5.3).
4. The code, the name and the place path read like Kept's own label (sections 6 and 7).
5. Where the QR codes carries the bare short code, no web address is needed to print (section 8).
6. An update does not change what an existing installation prints beyond the new look: stored values map to a style (section 9.2).

**Non-goals**

- A style or variant editor, user-defined layouts, colours, logos. The layout catalogue is P6.
- QL die-cut sizes (they keep the P4 label). The QL 12 mm DK roll is not told apart from P-touch 12 mm tape: the tape width does not carry the printer family, so it draws the P-touch 12 mm forms, as every generic layout does until the medium itself is checked ([#381](https://github.com/strausmann/labelyard/issues/381)); a test pins this.
- Person fields (D72), a layout per printer, rolls other than QL 62 and QL 29 (they print the P4 label), die-cut labels.
- Changing what any other integration prints.

**Anti-goals**

- A QR code smaller than one whole printer dot per module, or text below the printed minimum of 2.5 mm em (`print-feasibility.md`). A variant that would need either is not offered.
- Letting the payload's `label_url` into a QR code (ADR 0088 stays: the server builds the code).
- A new Kept-only copy of rendering helpers: variants reuse the engine's QR and font helpers (`LayoutEngine._build_qr_image`, `spool_label.font`).

## 4. What exists, what is new

Today (`backend/app/integrations/kept/`): `lines.py` builds three lines per kind (`container_lines`, `place_lines`, `thing_lines`; line 3 is `Kept 7KQ-4MZ`; a thing prints `In <last step>`), `LineMap.apply` puts them on `primary_id`, `title` and `secondary`; `label.py` builds the label (`build_kept_label`, `label_defaults_for`, `decision_content_type`, `label_from_payload`); the settings `integrations.kept.label.<kind>.{content_type, layout_preset, orientation, copies}` (`settings_store/registry.py`); the print goes through `qr_*` content types (`ContentType`, `LayoutEngine`). The Kept rule source offers four content types (`inbox/sources.py`, `KEPT_LABEL_CONTENT_TYPES`) and the inbox stores a tagged layout `{"kind": "content_type", ...}` (`inbox/layouts.py`, built so a new kind needs no migration).

New: a content type `kept_label` that carries the **item's facts** (kind, code, name, place path, brand and model, style) instead of three pre-mapped lines, and a renderer package `backend/app/services/kept_label/` that picks the variant at render time, when tape, roll or cell is known. This is the pattern of the spool labels (`spool_classic`, `spool_tower`, `spool_line`: the label carries the data, the renderer decides). The variant table is plain data in `backend/app/integrations/kept/styles.py` so the lookup, the webhook, the rule tester and the print check all read one source.

## 5. Styles, variants and the automatic choice

### 5.1 Values

Style (`KeptStyle`): `kept`, `name_first`, `headline`, `kind_bar`, `tower`, `classic` (the six entries of the inbox select, M6, M8, M11). Default for all three kinds on a **fresh install**: `kept` (B1); an upgraded install that had the Kept integration configured is migrated to `classic` (M11, section 9.2). Every list shows the six names in the order Kept style, Name first, Headline, Kind bar, Tower, Classic.

Direction: the existing `LabelOrientation` (`app/schemas/label_layout.py`: `across`, `along`), the value `PrintOptions.orientation` already carries and `resolve_layout` (`app/services/ql_layout.py`) already resolves (request, then stored default, then the medium's default). No new orientation type (M7). `None` (Automatic) means "the medium's default": QL 62 across (today's compact label), every other medium along, a sheet cell along; except that **choosing the Tower means across on a roll or tape** (section 5.5), also with Automatic. **On a sheet cell the stacked arrangement and the cell's rotation are two things**: Automatic keeps the cell as it is (the Tower draws unturned in a portrait cell); only an explicit `across` turns the cell by 90 degrees (section 5.4). QL 102 and the other roll widths keep the P4 label (section 5.2) and take no part in the Kept variants: QL 102 draws Classic through the generic layout (with the stored orientation), QL 38, 50 and 54 refuse as before. **Classic's direction is rc.2's orientation:** Automatic is across on QL 62 and QL 102 and along elsewhere; an explicit `across` on P-touch tape or on a cell draws along and says so. **QL 62 takes no `along`** (M12): it draws the Automatic form of the style and says so.

There is **no size choice**: the size follows the medium (M4, M9). The mockup's `kept_small` (62 × 15 mm, 4 dots/module, "needs a print test") is therefore **not built** in P5b (B2); it returns if the maintainer wants a second QL 62 size.

### 5.2 The variants (what the mockups draw), by arrangement

**Two arrangements** (M7, maintainer, 2026-12-16): **side by side**, the QR code to the left of the rest of the content, and **stacked**, the QR code above or below the rest. The direction the person chooses selects the arrangement (section 5.5): on rolls and tape, `along` is side by side (the label's height is the medium's width, its length follows the content) and `across` is stacked (the label's width is the medium's width, its length follows the content). Every style has both arrangements where the medium allows them; the **stacked arrangement of each style** is drawn in the mockup addendum (Task 1 of the plan) for QL 62 and PT 24, one example per style.

`Dots/module` and smallest text are from the mockup page; the status says how it is known (Printed, Calculated, Decided, Open; `print-feasibility.md`).

**Side by side (`along`; the default on tape and on cells)**

| Medium | `kept` | `name_first` / `headline` | `kind_bar` | `tower` |
|---|---|---|---|---|
| **QL 62 along** | not offered (M12): the style's Automatic form, across | not offered | not offered | not offered |
| **QL 29 along (default)** | `kept_ql29` height 29, 8 dots (new medium) | `name_first_ql29` 90 × 29, 8 dots; `headline` falls to `name_first` | falls back to `kept_ql29` | falls back |
| **PT tape 24 / 18** | `kept_tape` 3 lines, 4 / 3 dots/module (Calculated from 12 mm) | `name_first_tape` 24: name 5.4 mm on up to two lines, QR right | falls back to `kept_tape` | falls back |
| **PT tape 12** | `kept_tape_12` 2 dots/module; three lines (code, name, path or, for a container, brand and model), two when there is no third | `name_first_tape` | falls back | falls back |
| **PT tape 9** | `kept_tape_9_short`: QR with the bare short code, 2 dots/module (Decided, ADR 0071 precedent), two lines: code over name (2 x 24 dots fit 50) | `text_only_9`: no QR, the name large (3.2 mm) over the path (or brand and model) and the code, as the mockup draws it | falls back | falls back |
| **PT tape 6** | `one_line_short_6`: one line, the name (3.2 mm) and the code (2.5 mm), and a short-code QR, 1 dot/module (Calculated, print test) | same | falls back | falls back |
| **PT tape 3.5** | `text_only_3_5`: one line, no QR, text from the front (ADR 0071) | same | falls back | falls back |
| **Sheet cell, landscape** | by cell size, section 5.4 | `headline_cell` (from 70 × 36); `name_first` falls to `headline` | `kind_bar_cell` (from 70 × 36) | falls back |

**Stacked (`across`)**

| Medium | `kept` | `name_first` / `headline` | `kind_bar` | `tower` |
|---|---|---|---|---|
| **QL 62 across (default)** | the Kept compact label `kept_compact` 62 × about 20, QR left, 6 dots/module (the QR geometry was printed 2026-11-09; the Kept line layout is new) is the **automatic** default (no direction chosen, B2); a chosen `across` draws `kept_stacked`: QR on top, code bold, name, path, 12 dots/module (Calculated) | `headline` 62 × about 32 to 40, 6 dots (Calculated), stacked form `headline_stacked`: name on top, QR below (Calculated) | `kind_bar` 62 × 28, 6 dots, solid bar (print test); stacked form `kind_bar_stacked`: bar on top, QR below | `tower` 62 × 56 to 64 (length follows the content), 12 dots (Calculated): QR on top, name, path, code centred |
| **QL 29 across** | none: the direction falls to along (Kept style) | none | none | `tower_ql29` 29 × 44, 8 dots (23.5 mm text width: one-line path) |
| **PT tape 24 / 18 across** | `kept_stacked_tape`: QR across the printable width (4 / 3 dots/module), code, name and the last two path steps below (Calculated, new) | `name_first_stacked_tape` (name on top, QR below) | `kind_bar_stacked_tape` | `tower_tape` |
| **PT tape 12 and below across** | not possible: the code `K7D-2QX` at 2.5 mm needs about 74 dots, 12 mm tape has 70, and 9, 6 and 3.5 mm have 50, 32 and 24 | | | |
| **Sheet cell, turned or portrait** | by the canvas of the turned cell, section 5.4 | | | `tower_cell` (portrait cells from 60 × 80) |

**Not possible, as the mockup page marks it:** full-address QR on 6 mm and 3.5 mm tape (fewer than one dot per module) and on 9 mm (1 dot/module; the short code replaces it, M3); three lines on 9 mm tape and below (2 mm text); name and QR on a cell smaller than 38 × 21 mm (QR and code only). Every other roll width (QL 38, 50, 54, 102) keeps the P4 label (plain).

**Classic (M11, the rc.2 label)**

| Medium | Form | Notes |
|---|---|---|
| **QL 62 across (Automatic)** | `classic`: the rc.2 label, QR left, preset `compact`, `small_qr` or `standard` as stored | the label the maintainer's containers carry |
| **QL 62 along** | not offered (M12): `classic`, across | a stored `along` draws `classic` and says `ql62_across_only` |
| **QL 102** | the plain P4 label (no Kept variants), orientation and preset as stored | `has_kept_variants` stays false |
| **P-touch 12, 18, 24 mm** | `classic_tape`: the generic along strip | `across` draws this and says `tape_has_no_across_layout`; the QR is the address (12 mm marginal at 2.3 dots per module) |
| **P-touch 9, 6, 3.5 mm** | none: the Kept style's variant (`kept_tape_9_short`, `one_line_short_6`, `text_only_3_5`), `fallback_from == classic` | rc.2's address QR had 1.59, 0.97 and 0.69 dots per module; the dialog says "Classic is not available on this tape" |
| **Sheet cell** | `classic_cell`: the P4 sheet mapping of rc.2, never turned | `across` draws it unturned and says `classic_cell_is_not_turned`; the cell's own fit check decides, no Kept threshold |
| **QL 29** | none: the Kept style's variant, `fallback_from == classic` | rc.2 refused this roll |
| **QL 38, 50, 54** | the plain label, refused as before (`unsupported_tape`) | as for every style |

**The arrangement of each style, in both forms**

| Style | Side by side | Stacked |
|---|---|---|
| Kept style | QR left; code bold, name, path to its right | QR on top; code bold, name, path below, left aligned |
| Name first / Headline | Headline on QL 62: name 7 mm across the top (the whole width), below it the QR code with the code (bold) over the path to its right. Name first on QL 29 and tape (the mockup's drawing): the name on top (up to two lines, one on 12 mm tape), the **path left and the code right** on the bottom row, the QR code at the right end | name large on top, QR below it, code and path last |
| Kind bar | black bar on top (7.5 mm) with the kind symbol at its left and the code in white at its right; below the bar the QR code at the left with the name and the path (brand and model) to its right, as the mockup draws it. The code appears only in the bar | black bar on top, QR below it, name and path last; the code only in the bar |
| Tower | (not offered: the Tower is stacked by nature) | QR on top, name, path and code centred below |

### 5.3 Fallback

`resolve_variant(style, direction, kind, medium) -> Variant` is a pure function. **Classic (M11)** resolves to its own form on QL 62 (`classic`), P-touch 12, 18 and 24 mm (`classic_tape`), sheet cells (`classic_cell`) and QL 102 (the plain label with the stored content type and preset); on **QL 29 and on P-touch 9, 6 and 3.5 mm** it continues with the order below as if the Kept style had been asked, with `fallback_from == classic`; Classic is never itself a fallback target. Order within the requested direction: the requested style, then its neighbour (`name_first` and `headline` stand in for each other, the name leads in both), then `kept`, then `name_first`, then `tower` (where it is the only design in that direction, as on QL 29 across and on tape across), then the **plain** label: what the P4 label does today on that medium, from the same facts through the old three-line map and the generic `qr_*` layouts, **including its refusals** (QL 38, 50 and 54 mm have no generic layout and answer `unsupported_tape` as before; QL 102 prints the P4 label). If the direction has no variant at all on the medium, the **other direction** is used and the answer says so. `Variant.fallback_from` names the style that was asked for and `Variant.direction_note` why the direction changed, so the dialog and the tester can say "Tower is not available on 9 mm tape, drawn as Kept style". A test pins that **every supported medium resolves for every style and both directions** and that no resolution ends on a variant that breaks a rule of print-feasibility (module size, text size).

### 5.4 Sheet cells

A sheet cell has no named medium; `resolve_variant` receives the cell's width and height in hundredths of a millimetre. Kept style: three lines from a cell height of 25 mm, two lines from 21 mm, **QR and code** from 10 mm (the A4 189-per-sheet ASN size draws exactly that), nothing below (the existing `check_item_fits` refuses). `headline_cell` and `kind_bar_cell` need 70 × 36 mm, `tower_cell` a portrait cell of at least 60 × 80 mm (these thresholds are the mockup cells; anything between is **proposal B6**). **Classic draws `classic_cell` in any cell the sheet pipeline accepts: it has no Kept threshold, is never turned and leaves the refusal to `check_item_fits`.** A cell on a sheet type that cannot draw a QR (`allow_qr` false) draws the same variant without the QR code (ADR 0088's page printer rule stays).

**Direction in a cell** (M7, proposal for the exact meaning): **Automatic and `along` draw** the content for the cell as it is, the Tower unturned in a portrait cell (a 63.5 × 88.9 cell with Automatic and the Tower style draws `tower_cell`); **only an explicit `across` turns the cell**, whatever the style. Before the Tower's special case: `along` draws the content for the cell as it is (landscape content in a landscape cell, the Tower in a portrait cell); `across` draws the content for the cell turned by 90 degrees, i.e. the variant is chosen for the cell's width and height swapped and the image is rotated into the cell, so the text reads along the cell's short side. Example: a portrait 63.5 × 88.9 mm cell with `across` draws the Kept style 3-line label for an 88.9 × 63.5 mm canvas, turned. If **no variant of the requested style fits the turned cell**, the style falls back as in 5.3 and the answer says so. Example: a 70 × 36 landscape cell turned is a 36 × 70 canvas: the Kept style draws `qr_and_code` there (a canvas under 38 × 21 mm), the Tower (needs 60 × 80) falls back to the Kept style; so `across` is unavailable only for styles without any form on the turned canvas, which is none of the five. **Thresholds are cell sizes**; the sheet renderer receives the content box of the cell (`content_box` in `cell_render.py`: the cell minus an inset of 1.0 mm and more on rounded cells), so the implementation adds the inset back before it compares.

### 5.5 What the direction does on each medium (M7; the mapping to media is a proposal for the maintainer)

The person chooses the direction in the inbox select next to the style (and as the default in Settings and the rule editor). The maintainer's definition: in one orientation the QR code is **left of** the rest of the content (side by side), in the other it is **above or below** it (stacked); on a roll the label's height is at most the roll's width with a flexible length ("max 62 mm height, flexible width following the content", not a fixed 62 × 100 mm). The hub resolves the direction through the existing `resolve_layout` for QL rolls and through `resolve_variant` for everything else. Proposed mapping to the existing `LabelOrientation`:

| Medium | `along` | `across` | Where one direction cannot be printed | What the UI shows (proposal) |
|---|---|---|---|---|
| **QL 62 roll** | not offered (M12) | stacked, QR above; the label spans the roll's width, length follows the content (the existing cap of 50 mm is raised to 200 mm for Kept labels, B10). **No direction chosen** keeps the Kept compact label, QR left across (`kept_compact`; its QR geometry was printed 2026-11-09) | `along` draws the style's Automatic form | "Along" disabled, reason "The 62 mm roll prints Kept labels across only"; "Automatic" is the default |
| **QL 29 roll** | side by side (default) | the Tower only | across with another style resolves to along | "Across" disabled for other styles with the reason "QL 29 prints across for the Tower only" |
| **P-touch tape 24 / 18** | the strip as today: side by side, height limited by the printable width, length by content | stacked: the QR code across the printable width, content below, length by content | none | both enabled |
| **P-touch tape 12, 9, 6, 3.5** | side by side (the only form) | not possible: neither the QR code nor a text column fits (section 5.2) | across resolves to along | "Across" disabled, reason "This tape is too narrow for an across label" |
| **Sheet cell** | the content as the cell is shaped: side by side in a landscape cell, stacked in a portrait cell | the content turned by 90 degrees in the cell (section 5.4): stacked in a landscape cell turned portrait, side by side in a portrait cell turned | a turned cell too small for any variant | "Across" disabled, reason "The turned label does not fit this cell"; otherwise the preview shows the turned label |
| **Die-cut rolls** | not applicable: the die fixes width and length, and die-cut rolls are refused on every QL model today (`media_type_mismatch`) | | | the control is hidden |

**Classic (M11)** keeps rc.2's direction: QL 62 across only (M12), QL 102 across by default and along when `along` is chosen (QR left in both; the label is not a stacked one), P-touch tape along, a cell as it is; `across` on tape or a cell is unavailable with the reason keys `tape_has_no_across_layout` and `classic_cell_is_not_turned` and prints along or unturned. The Tower fixing the direction does not apply to it.

Rules that hold everywhere: **Tower is stacked by nature**: on a **roll or tape** choosing it sets the direction to across and the select shows it fixed; **on a sheet cell** the Tower is the stacked arrangement of a portrait cell and needs no turn, so with Automatic (and with `along`) it draws on the cell as it is, and only an explicit `across` turns the cell, after which the Tower no longer fits and falls back (section 5.4); the direction chosen on a line wins over the style (a style without a form in the requested direction falls back inside the direction, section 5.3), **except the Tower** *(2026-12-25)*: on every roll and tape that has a Tower form, a stored or asked `along` draws the Tower across with the note `tower_is_stacked`, never another style, so what the direction control shows (Across, fixed) is what prints; the requested direction is stored with the style, the **resolved** variant and direction never (the medium may change between choosing and printing); a stored direction the medium cannot print never fails the print, the hub prints the other direction and says so in the preview and check answers. A rotated copy of a drawn label as the answer for tape or roll is rejected (text running up a tape reads badly and every QR and text rule of print-feasibility was measured upright); only sheet cells turn a drawn label, because a sheet cell is stuck by hand. **P-touch exception, by the hardware:** the tape backend takes only a band whose height equals the head's pins (`PTouchBackend`, `ptouch_raw._ptouch_print`; there is no orientation argument), so a stacked tape label is drawn upright (width = the printable dots, length by content) and the **engine returns it turned by 90 degrees as the band**, the same as the QL backend turns an along image. That turn is not a "rotated copy of a landscape label": the label was drawn stacked first. The direction of the turn (so the text reads right when the tape is stuck) is an open check for the maintainer's hardware print and goes into `print-feasibility.md`.

## 6. The code, grouped like Kept

Kept shows a short code in two groups of three: `printedCode` in `packages/shared/src/short-code.ts` of the public source [keptinventory/kept](https://github.com/keptinventory/kept/blob/75dda8941348c723d260b78a815a1333f6659e37/packages/shared/src/short-code.ts) (commit `75dda89`, 2026-12-16; the function says "A code as it is printed (D134): ... 3 + 3 around a non-breaking hyphen, `7KQ4MZ` to `7KQ‑4MZ`", where the hyphen is U+2011, `PRINTED_CODE_HYPHEN`). The web app's map uses the same split (`apps/web/src/map/engine/engine.ts`, `printed`). **There is no underscore in Kept's rule**; the mockup page drew `K7D_2QX` for the Kept cards, which is not Kept's form (Q2).

Labelyard already prints the same split with an ASCII hyphen (`codes.printed_code`: `7KQ-4MZ`), and `parse_reference`/`_fold` accept U+2010 to U+2015 and `-`, so a typed or scanned code folds back either way (M10).

**Font check (2026-12-16, Pillow 40 px, `backend/app/page_render/fonts/`):** `DejaVuSans.ttf` (tape) draws U+2011 exactly like the ASCII hyphen; `IBMPlexMono-Bold.ttf` (the code line on QL) and `AtkinsonHyperlegibleNext-Variable.ttf` (name and path on QL) have **no glyph** for U+2011 and draw the missing-glyph box. So the printed code uses the **ASCII hyphen-minus (U+002D) in every font** (B3); it looks the same as Kept's and a missing-glyph box is impossible. A test pins that no printed code contains U+2011.

## 7. What the lines hold

All three kinds: **code**, **name**, **line 3**. Line 3 is the place path for a thing and a place, brand and model for a container (the place stays left off a container on purpose, as in P4 note `place_left_off`).

- **Path form (M5):** the steps of Kept's `path` **without the first element** (the location), joined with ` › `, unchanged `place_path_of` (`UG › Büro`; for a thing outside any place the "Unplaced" step goes as today). `thing_lines` no longer prints `In <last step>`; the P4 mockup p4-06 for a thing is superseded by this page **for the five new styles. Classic keeps it** (`classic_lines`: a thing's line 2 is `In <last step>`, empty outside any place; a container's brand and model is not cleaned a second time).
- **Kept style:** the full path, bounded to `PATH_MAX` steps and `LINE_MAX` characters as today, cut at the **front** with `…` by pixel width when it does not fit one line (the last steps matter most). Name: up to two lines, then `…`.
- **Name first on QL 29 and tape (the mockup wins over an earlier two-line reading of the table):** the bottom row carries the path (cut at the front, or brand and model of a container) and the code; the path is left off only when the item has none or the row has no room, so `name_first_ql29` is the name over one row, not name and code only.
- **Other styles (proposal B4, for the maintainer):** the same full path in the same form on one line, cut at the front; **Tower on QL 29** and every variant the matrix gives only one text line to the path show **the last two steps**; variants without room for a third line (`kept_small`, and the Kept style on 9 mm tape, which has code and name) drop the path and keep code and name; the text-only 9 mm label draws the path next to the code, as the mockup does.
- **Bounds (the sheet cell label is capped at 4 KiB as compact JSON, `CELL_LABEL_MAX_BYTES`):** each path step is cut to `LINE_MAX` (60) characters and the joined path to `TEXT_MAX` (200) characters with `…`, in `KeptFacts` itself, so a hostile payload is cut, never refused, and the worst case (12 steps, a 60-character multi-byte name, a long brand and model) fits the cap.
- Container line 3 (`brand model`) keeps P4's cleaning (leading "Box " and trailing size dropped).

## 8. QR content per medium (M3)

| Medium | QR holds | Why |
|---|---|---|
| QL rolls, tape from 12 mm up, sheet cells | the address `<integrations.kept.web_url>/l/<short_code>` (ADR 0088) | fits at 2 dots/module or better; a phone camera opens it |
| Tape 9 mm and 6 mm | the bare short code, 6 characters of the uppercase alphanumeric set, QR version 1 (21 modules) | the full address needs version 3 (29 modules + quiet zone): fewer than 2 dots/module on 50 dots, fewer than 1 on 32 |

**Where Classic draws it always carries the address** (QL 62, QL 102, P-touch 12, 18, 24 mm, cells: rc.2 printed it; the bare code does not apply to it, and a Classic label asks for the web address wherever it draws a QR code). On 9, 6 and 3.5 mm tape Classic is the Kept style and follows the table above. A bare code is read by Kept's scanner and by a phone camera as plain text; Kept's own scan accepts a bare typed code (`normaliseInputCode`, folded by `fold_short_code`). The label says so in the print dialog (note key `short_code_qr`). A bare code needs **no web address**, so a Kept label on 9 or 6 mm tape prints without `integrations.kept.web_url`; ADR 0088's `web_address_required` applies to the variants that carry the address. Which variant prints is known only when the loaded tape is known: the webhook reads the loaded tape while it prepares the delivery and answers `web_address_required` before it reserves anything; if the tape changes after the delivery was accepted, the deferred job fails with the same code. This changes a decision, so it is a new, complete ADR (section 14).

## 9. Settings, migration, API

### 9.1 Keys (M9)

`integrations.kept.label.<kind>.style` (enum `kept|name_first|headline|kind_bar|tower|classic`, default `kept` on a fresh install), `integrations.kept.label.<kind>.orientation` (enum `auto|across|along`, default `auto`; the key exists today with `across|along`, default `across`), `.copies` unchanged. **Renamed, not removed (M11):** `.content_type` becomes `.classic_content_type` and `.layout_preset` becomes `.classic_layout_preset`; they keep `KEPT_LABEL_CONTENT_TYPES` and `KEPT_LABEL_PRESETS` as their choices and only Classic reads them. The Kept rule source's **generic** content types go (section 9.4). The size is no setting (section 5.1).

### 9.2 Migration of stored values (Alembic, strictly after the head at implementation time)

**An install that had the Kept integration configured** is every install with any trace of it: a stored `integrations.kept.*` settings row, a `webhooks.kept_label.*` row, a print rule or an `integration_print_defaults` row of source `kept`, or an inbox line of source `kept`. For each of the three kinds the migration writes style `classic`, with the stored values below or, where nothing was stored, the rc.2 defaults (`qr_three_lines`, `compact`, `across`). An install **without any** such trace is fresh: no rows are written and the defaults apply (style `kept`, orientation `auto`):

| Old stored value | New value |
|---|---|
| any `content_type` (`qr_three_lines`, `qr_two_lines`, `qr_one_line`, `qr_only`) | style `classic` (M11) and the content type kept as `classic_content_type` |
| `layout_preset` (`compact`, `small_qr`, `standard`) | kept as `classic_layout_preset` (Classic draws the rc.2 label with it) |
| `orientation = across` or `along` | kept as stored (`auto` where nothing was stored) |

*(Changed 2026-12-17, M11: the target was style `kept` with the preset dropped, and a kind without stored rows got no row; an update would have changed every printed Kept label, including those of an install that never saved a label setting.)* The old `content_type` and `layout_preset` rows are renamed to the two `classic_*` keys, which only Classic reads and the Settings page shows when Classic is chosen; a fresh install has style `kept` and the P4 defaults in the `classic_*` keys. The same migration rewrites **the layouts stored for the Kept source** (M9): in `print_rules` and `integration_print_defaults` every layout `{"kind": "content_type", "content_type": X, ...}` of source `kept` becomes `{"kind": "kept_style", "style": "classic", "classic": {"content_type": X}}` (plus `orientation` where stored). **Parked lines** (the inbox lines of source `kept`) keep the layout and the fields they were created with and print through the generic renderer as before; their select shows the stored value as "Previous layout" until a style is chosen, and a refresh from Kept does not change the layout. The migration carries its **own frozen copy** of this mapping and imports nothing from `app` (as `20261213i2` does); a test pins the migration to the same table. Downgrade writes `content_type` and `layout_preset` back from the defaults and drops `style`; the `classic_*` keys become `content_type` and `layout_preset` again.

### 9.3 API

`LabelDefaults` (`app/schemas/label_data.py`, answered as `extra["label_defaults"]` by the lookup) replaces `content_type` and `layout_preset` by `classic_content_type` and `classic_layout_preset` and gains `style: str`; `orientation` stays (values `auto|across|along`). `sources` stays and describes the style-independent parts (QR, code, name, line 3) in print order. `RawLabelData` and `LabelData` gain an optional `kept` object (`KeptFacts`: `kind`, `code`, `name`, `place_path: list[str]`, `brand_model: str | None`, `style`, `orientation`, `classic: {content_type, layout_preset} | None`, set only with style `classic`; `None` with that style means the rc.2 defaults) used with `content_type=kept_label`. The print request sets `content_type: "kept_label"` for Kept items; `qr_payload` carries the address, the renderer swaps it for the bare code on 9 and 6 mm (section 8). The check and preview answers carry the resolved variant (`id`, `style`, `direction`, `fallback_from`, `direction_note`) and, per direction, whether it is available with a reason key (section 5.5). OpenAPI and `schema.gen.ts` are regenerated.

**One rule for style and direction at print time: the layout wins over the facts.** The `style` and `orientation` inside `KeptFacts` are the defaults at the moment the facts were built; when a line or a decision carries a `kept_style` layout, its style and direction replace them before the variant is resolved, on every print path (single print, batch, webhook, sheet, retry, "Print again"). `snapshot_hash` ignores the `kept` object, so identical items still merge and hashes stored before the upgrade stay valid.

### 9.4 Inbox select (M6), rule editor (M9)

**Inbox and cart (M6, M7).** A Kept line's layout select lists the six styles instead of the six generic layouts (Classic shows its content type and preset), and a direction control with the options Automatic, Across and Along. The choice is stored as the tagged layout `{"kind": "kept_style", "style": "tower", "orientation": "across"}` (`orientation` optional, `auto` when absent); for Classic `{"kind": "kept_style", "style": "classic", "classic": {"content_type": "qr_two_lines", "layout_preset": "compact"}}` (`classic` only with that style, `layout_preset` optional), a new kind registered in `inbox/layouts.py` (the registry was built so a new kind needs no migration); no choice means "the kind's default". Size and variant are never stored on the line: `resolve_variant` picks them for the medium at print time, so one line prints correctly on a QL, a tape and a sheet. Other sources keep their generic list unchanged.

**Rule editor and rule source (M9).** The editor's layout field for a Kept decision offers **only** the six styles, Classic's content type and preset, and the direction; the Kept rule source no longer offers generic content types (`RuleSource` gains a `layout_kind`, default `content_type`, `kept` is `kept_style`). A rule that names no layout prints in the kind's style. *(2026-12-25)* A rule names no medium, so choosing the Tower writes **Automatic** and offers no other direction: an explicit `across` would turn a sheet cell and the Tower would no longer fit it (section 5.4). A direction already stored with a Tower rule stays shown as stored. Existing rules and the integration default are migrated by section 9.2; a rule edited later shows the style.

**What happens to existing Kept lines.** A line already in the cart with a stored generic layout keeps it and prints as stored (section 9.2); nothing is rewritten under the user.

## 10. Security

The renderer takes text from Kept (names, paths): control characters and length are bounded by `KeptLabelPayload` and `lines._bounded` today; the new renderer adds a width cut by pixels and never draws outside its box (hostile-input test in section 11). The QR payload is built by the server only (ADR 0088); the bare short code is the folded, validated code (`fold_short_code`), never caller text. No new route, no new secret.

## 11. Tests and acceptance

- **Classic is the rc.2 label (M11):** the expected images are built from hand-written rc.2 inputs and a frozen copy of the rc.2 line mapping, never from today's helpers, over every kind, QL 62 (across; a stored `along` must equal across, M12), QL 102, P-touch 12, 18, 24 mm and the sheet cell (9, 6 and 3.5 mm are fallback tests), with each stored content type and preset; counter-tests drop the preset, the orientation and `facts.classic` in turn; a one-time cross-check against a clone at `7feb23f5` compares the images.
- **Pure:** `resolve_variant` over the full grid (style x direction x medium x kind x cell sizes): every cell resolves; fallback order; the rows of section 5.2 pinned by name; impossible combinations never returned. Code grouping equals Kept's `printedCode` for 6 characters and passes other lengths through. Path forms: location dropped, Unplaced dropped, front cut, last two steps.
- **Render, per variant:** the image has the medium's printable height; the QR decodes to the expected payload (address or bare code) from the rendered bitmap (the ADR 0071 pattern, `test_on_6_mm_the_qr_code_holds_the_short_code_and_decodes`); every module is a whole number of dots; no ink beyond the printable area; the smallest text is at least 2.5 mm em; a worst-case name (the mockup's long names) never grows the QR code.
- **Counter-tests** (each regression test once against the unfixed code, the layer that fires named): a style without a variant must fall back and not raise; the bare code on 12 mm must be refused by the table (test fails if the rule is removed).
- **Wiring:** lookup, webhook delivery, rule-tester preview and sheet print draw the same label for the same item (one builder, as P5a B11); `web_address_required` only for variants that carry the address; 9 mm tape prints without an address.
- **Frontend:** the style setting per kind with a live preview of the variant for the selected printer's medium; the print dialog shows style and, when the hub fell back, why.
- **Hardware (maintainer):** one QL, one PT, one sheet; results go into `docs/learnings/print-feasibility.md`; the builder asks for the print and never fakes it.

## 12. UI touch points and mockups

| Screen | New or reused |
|---|---|
| Layout mockups (`p5b-01`, all media, side by side) | **done**, in PR #550; **addendum** with the stacked form of each style on QL 62 and PT 24, plan Task 1 |
| Settings, Kept, label format per kind: style cards (six, Classic with its content type and preset) with the variant preview for the active printer's medium, the direction (Automatic, Across, Along), copies | **new mockup P5b-2** (replaces the content type, preset and orientation fields) |
| Print dialog for a Kept item: style, resolved variant, fallback note, the `short_code_qr` note on 9 and 6 mm | **new mockup P5b-3**, variant of the P4 print dialog |
| Inbox and cart: the layout select of a Kept line with the six styles (Classic with its content type and preset) and the direction control (disabled states of 5.5), the "Previous layout" entry for old lines, the resolved variant under the select for the chosen printer | **new mockup P5b-4**, variant of P3 01 (M6) |
| Rule editor: Kept decision with the six styles, Classic's content type and preset, and the direction instead of the generic layouts | **small mockup P5b-5**, variant of P3 06 (M9) |

Backend tasks start before the mockups are approved; UI tasks wait for them (D25).

## 13. Order of work

0. Mockup addendum: the stacked form of each style on QL 62 and PT 24 (plan Task 1), approved with the spec.
1. Pure style table, code grouping, path rule (no rendering).
2. Data: `kept_label` content type, `KeptFacts`, builder.
3. QR payload per medium, ADR for it.
4. Renderers: Kept style on QL, then on tape, then Name first and Headline, then Kind bar and Tower, then sheet cells.
5. Settings keys, migration, ADR for the style setting.
6. Server wiring (lookup, webhook, tester preview, decisions), API and OpenAPI.
7. Mockups P5b-2 to 4, approval, UI.
8. Docs (en, de), hardware check, ADR reconciliation, ship gate.

## 14. ADRs (the owner side writes them inside the matching task; numbers re-checked before taking)

Next free on the milestone branch: **0089 / D80** (P4 holds 0079, 0080 and 0082 to 0084 in reserve; the plan re-checks `docs/decisions/`, the README index and open PRs).

| ADR / label | Decision | Relations |
|---|---|---|
| **0089 / D80** | A Kept label's style and direction are set per kind and the hub picks the variant for the medium by a pure function with a fixed fallback; the per-kind content type and layout preset are replaced, the Kept rules and defaults are migrated to Classic, the rc.2 label as a sixth style (M11) | Related: 0071, 0081, 0087 |
| **0090 / D81** | The QR of a Kept label holds the address from 12 mm tape, QL rolls and sheet cells up, and the bare short code on 9 and 6 mm tape; the web address is needed only where the address is printed | **Supersedes 0088** (restated completely) |
| **0091 / D82** | A Kept label shows the full place path without the location (Kept's form); `In <last step>` is dropped in every style except Classic (M11) | Related: 0081 |

## 15. Builder's calls

| # | Call |
|---|---|
| B1 | Default style `kept` for all three kinds |
| B2 | No size setting: the size follows the medium. On QL 62 the automatic direction draws the Kept compact label (QR geometry printed 2026-11-09); `kept_small` (62 × 15 mm, 4 dots/module) is not built until a print test and a maintainer wish |
| B3 | The code is printed with the ASCII hyphen in every font; U+2011 has no glyph in Plex Mono or Atkinson (section 6) |
| B4 | Path form of the non-Kept styles (section 7) |
| B5 | Every old content type migrates to style `classic` (M11), for every kind of a configured install |
| B6 | Fallback order (section 5.3) and the cell thresholds between the mockup cells (section 5.4) |
| B7 | The 6 mm one-line variant prints the name and the code, as the mockup draws it; the code is in the QR as well (the maintainer approved the mockups as drawn: where this text and a mockup disagree on line content, the mockup wins) |
| B8 | `kept_label` carries facts, not pre-mapped lines (spool-label pattern); the old line map stays for legacy lines and the generic types |
| B9 | `orientation` (`auto|across|along`) is part of the stored `kept_style` layout; the resolved variant is never stored on a line |
| B10 | The across length cap of the QL 62 roll (50 mm, `ACROSS_MAX_LENGTH_PX`) is raised to 200 mm for `kept_label` only (maintainer, 2026-12-16); other content types keep 50 mm |
| B11 | Classic keeps rc.2 exactly, including the address QR and `In <last step>`, where rc.2's label was sound; on 9, 6 and 3.5 mm tape it falls back to the Kept style (maintainer, 2026-12-17); where rc.2 refused (`across` on P-touch tape) or never turned (a cell) it draws along or unturned and says so (M11) |

## 16. Questions the maintainer answered (2026-12-16) and what is still a proposal

| # | Question | Answer |
|---|---|---|
| Q1 | Four styles or five | Five: Kept style, Name first, Headline, Kind bar, Tower; the fallback between related styles stays (M8) | *(2026-12-17: plus Classic, the rc.2 label, as a sixth style, M11.)*
| Q2 | Code form | Like Kept: 3 + 3 with a hyphen, no underscore (M10). Kept's hyphen is U+2011; the QL fonts have no glyph for it, so the printed code uses the ASCII hyphen (section 6, B3) |
| Q3a | Settings default | The style choice plus the direction; the size follows the medium; stored values migrate to Classic, the rc.2 label (M9, M11, section 9.2) |
| Q3b | Rule editor | Only the Kept styles and the direction, not the generic layouts (M9, section 9.4) |
| Q3c | Orientation | The print direction on the medium with content-driven length, on rolls, tape and sheet cells, with QR left in one direction and above or below in the other (M7, section 5.5) |

**Decided on 2026-12-16 (approval of this page, its mockups and the stacked addendum `ce06e65d`):** every proposal of this document stands as drawn: side by side is `along` and stacked is `across` on every medium; the Automatic default on QL 62 draws the Kept compact label; a sheet cell turned by 90 degrees for `across`; the stacked form of each style as drawn; the path form of the non-Kept styles (section 7); the cell thresholds (B6); parked lines keep their old layout, shown as "Previous layout". **Added:** on QL 62 and 102 the stacked (`across`) Kept label's **length follows the content**: the existing across cap of 50 mm (`ACROSS_MAX_LENGTH_PX`) is raised to the along cap of 200 mm for `kept_label` (B10) and the QR code is never shrunk to make a label fit; a line longer than the cap ends in an ellipsis. **Known and accepted:** on PT 24 and 18 mm tape long words are wrapped inside the word, and Name first and Headline look the same there; Name first stacked on QL 62 is drawn as `headline_stacked` (6.6 mm name), the mockup's separate 5.4 mm form is not drawn. **Also known and accepted (Task 8):** the stacked Kept label's name on QL is drawn bold (the addendum draws weight 400), and the Tower on QL 62 is 62 × 56 to 64 mm, its length following the content.

## 17. Maintainer approval

Given on 2026-12-16 (spec, plan, mockups p5b-01 including the stacked addendum `ce06e65d`, PR #550).
