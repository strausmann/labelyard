<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 1.9.0 P5b: Kept label layouts per medium

- **Date:** 2026-12-16
- **Status:** design for maintainer review; mockups (section 12) are approved by this page's PR (#550), ADRs (section 14) gate the merges
- **Milestone:** [1.9.0](https://github.com/strausmann/labelyard/milestone/9), package **P5b**, issue [#551](https://github.com/strausmann/labelyard/issues/551). Refs #489, #173.
- **Builds on:** [`2026-12-15-p4-integration-layer-design.md`](2026-12-15-p4-integration-layer-design.md) (Kept plugin, the three label kinds, the approved QL 62 container label p4-06), [`2026-12-15-p5a-kept-webhook-design.md`](2026-12-15-p5a-kept-webhook-design.md) (label from the payload, the Kept rule source), ADR 0071 (spool labels offer only layouts that fit the tape), 0081, 0087, 0088.
- **Mockups:** [`docs/designs/1.9.0/p5b-01-kept-label-layouts.html`](../../designs/1.9.0/p5b-01-kept-label-layouts.html), views overview, ql62, ql29, tape and sheets; PNGs in `docs/designs/1.9.0/png/p5b-01-kept-label-layouts-*-1280-light.png`.
- **Decision marking:** **"M#"** is a maintainer decision of 2026-12-16 (section 2); **"B#"** is a builder's call of this document (section 15); **"Q#"** is an open question (section 16).

## 1. Intent

Kept labels print today in one layout (`qr_three_lines`, preset `compact`), and only on the QL 62 mm roll is the Kept line map agreed. The label does not look like a Kept label, there is nothing for P-touch tape, QL 29 or label sheets that knows Kept, and the setting asks the admin for an exact layout preset that only makes sense for one medium.

P5b makes the label **follow the medium**. An admin chooses a **style** per kind of item (thing, container, place); the hub picks the **variant** of that style that fits the roll, tape or sheet cell the label is printed on, and falls back where a style cannot be drawn. The styles and variants of the mockups are built, and combinations that cannot work are not offered (`docs/learnings/print-feasibility.md`).

## 2. Maintainer decisions (2026-12-16, binding)

| # | Decision |
|---|---|
| **M1** | Build the styles of the mockups: **Kept style** (QR left, code bold, name, small place path, as Kept draws its own label), **Name first**, **Headline** and **Kind bar** (large media: QL 62, sheets) and **Tower** (portrait: QL 62, QL 29, portrait sheet cells). Scope is the variants in the mockups; impossible combinations are as marked there. The issue counts four styles, the later list of the new select names five entries; see Q1. |
| **M2** | The Kept code is shown grouped like Kept shows it (section 6). |
| **M3** | On 9 mm and 6 mm tape the QR may carry the bare short code (QR version 1, larger modules); 12 mm and up carry the full address `<web>/l/<code>`. |
| **M4** | The layout is chosen **automatically per medium**. The setting per kind is a **style**; the hub picks the variant for the loaded tape, roll or sheet cell. This replaces the exact per-kind layout preset `integrations.kept.label.<kind>.layout_preset`. |
| **M5** | A thing label shows the full place path without the location (`UG › Büro`), as Kept does; the P4 rule "In <last step>" goes. The Kept style uses Kept's form; the other styles are decided in section 7 and marked as a proposal. |

| **M6** | In the **print inbox**, the layout select of a Kept line no longer lists the generic hub layouts ("QR code, code and title", "QR code and code", "QR code, code, title and detail", "QR code only", "Code and title, without QR code", "Code only, without QR code"). For a Kept line it offers the new styles instead: Kept style, Name first, Headline, Kind bar, Tower. Size and variant are chosen automatically by the medium (section 9.4). |
| **M7** | Besides the style, the person chooses in the same select whether the label prints **landscape or portrait** ("quer oder hoch"); the size still follows the medium. How orientation meets Tower and media with one possible orientation is **this document's proposal** (section 5.5, Q3). |

**Not decided by the maintainer, so only this document's proposal:** what the Settings per-kind default looks like beyond M4 (section 9.1) and whether the rule editor's layout picker for Kept decisions changes (section 9.4). Both are marked in section 16 and are not assumed anywhere else.

## 3. Goals, non-goals, anti-goals

**Goals**

1. Each kind has a style setting; a thing, a container and a place print in the Kept style by default.
2. For every medium Labelyard prints Kept labels on (QL 62 across and along, QL 29, P-touch tape 24 to 3.5 mm, label sheets), exactly one variant is drawn for a given style, chosen by a pure function of the style and the medium (section 5).
3. A style with no variant on a medium falls back in a fixed order and never fails the print (section 5.3).
4. The code, the name and the place path read like Kept's own label (sections 6 and 7).
5. Where the QR codes carries the bare short code, no web address is needed to print (section 8).
6. An update does not change what an existing installation prints beyond the new look: stored values map to a style (section 9.2).

**Non-goals**

- A style or variant editor, user-defined layouts, colours, logos. The layout catalogue is P6.
- QL 12 mm DK roll and QL die-cut sizes (the medium itself is an open check, [#381](https://github.com/strausmann/labelyard/issues/381)); they keep the P4 label.
- Person fields (D72), a layout per printer, a layout per rule beyond the optional style override of section 9.4.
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

Style (`KeptStyle`): `kept`, `name_first`, `headline`, `kind_bar`, `tower` (the five entries of the inbox select, M6; Q1). Default for all three kinds: `kept` (B1). The tester and every list show the five names in the order Kept style, Name first, Headline, Kind bar, Tower.

Size (`KeptSize`, B2): `standard`, `small`, `large`. It exists only where one medium offers several sizes of one variant: the QL 62 roll in the Kept style (`small` 62 × 15 mm, `standard` 62 × 20 mm, `large` 90 × 62 mm along). On every other medium it is ignored. Default `standard`.

### 5.2 The matrix (what the mockups draw)

`Dots/module` and smallest text are from the mockup page; **status** says how it is known (Printed, Calculated, Decided, Open; see `print-feasibility.md`). Rows marked "print test" are built and offered, and the maintainer's hardware check confirms or refutes them (the issue's last acceptance line).

| Medium | Style `kept` | Styles `name_first` and `headline` | Style `kind_bar` | Style `tower` |
|---|---|---|---|---|
| **QL 62 across** | `kept_compact` 62 × 20, 3 lines, 6 dots/module (Compact preset, Printed 2026-11-09); `kept_small` 62 × 15, 2 lines, 4 dots/module (print test) | `headline` 62 × 30 to 38, 6 dots (Calculated); `name_first` has none here and falls to `headline` | `kind_bar` 62 × 28, 6 dots, solid bar (print test) | none: falls back |
| **QL 62 along** | `kept_large` 90 × 62, 14 dots/module (Printed geometry, as the along presets) | falls back | falls back | `tower` 62 × 64 portrait, 12 dots (Calculated) |
| **QL 29** | `kept_ql29` 62 × 29, 8 dots (new medium) | `name_first_ql29` 90 × 29, 8 dots; `headline` falls to `name_first` | none: falls back | `tower_ql29` 29 × 44 portrait, 8 dots (23.5 mm text width: one-line path) |
| **Tape 24 / 18** | `kept_tape` 3 lines, 4 / 3 dots/module (Calculated from 12 mm) | `name_first_tape` 24: name 5.4 mm on up to two lines, QR right | none | none (a strip has no portrait) |
| **Tape 12** | `kept_tape_12` 2 dots/module; 3 lines when the item has a path, else 2 | `name_first_tape` | none | none |
| **Tape 9** | `kept_tape_9_short`: QR with the bare short code, 2 dots/module (Decided, ADR 0071 precedent) | `text_only_9`: no QR, 2.5 mm text | none | none |
| **Tape 6** | `one_line_short_6`: one line (the name) and a short-code QR, 1 dot/module (Calculated, print test) | same | none | none |
| **Tape 3.5** | `text_only_3_5`: one line, no QR, text from the front (ADR 0071) | same | none | none |
| **Sheet cell** | by cell size, section 5.4 | `headline_cell` (cells from 70 × 36); `name_first` falls to `headline` there | `kind_bar_cell` (cells from 70 × 36) | `tower_cell` (portrait cells from 60 × 80) |

**Not possible, as the mockup page marks it:** full-address QR on 6 mm and 3.5 mm tape (fewer than one dot per module); full-address QR on 9 mm (1 dot/module) is replaced by the short code (M3); three lines on 9 mm tape and below (2 mm text); name and QR on a cell smaller than 38 × 21 mm (it shows QR and code only); the QL 12 mm roll.

### 5.3 Fallback

`resolve_variant(style, kind, medium) -> Variant` is a pure function. Order: the requested style, then its neighbour (`name_first` and `headline` stand in for each other, the name leads in both), then `kept`, then `name_first`, then the **plain** label (the P4 three-line `qr_*` layout, which every medium that prints a QR today already draws). The first style that has a variant for the medium wins; `Variant.fallback_from` names the style that was asked for, so the dialog and the tester can say "Tower is not available on 9 mm tape, drawn as Kept style". A test pins that **every supported medium resolves for every style** and that no resolution ends on a variant that breaks a rule of print-feasibility (module size, text size).

### 5.4 Sheet cells

A sheet cell has no named medium; `resolve_variant` receives the cell's width and height in hundredths of a millimetre. Kept style: three lines from a cell height of 25 mm, two lines from 21 mm, **QR and code** from 10 mm (the A4 189-per-sheet ASN size draws exactly that), nothing below (the existing `check_item_fits` refuses). `headline_cell` and `kind_bar_cell` need 70 × 36 mm, `tower_cell` a portrait cell of at least 60 × 80 mm; a smaller cell falls back as in 5.3. A cell on a sheet type that cannot draw a QR (`allow_qr` false) draws the same variant without the QR code (ADR 0088 rule on page printers stays).

### 5.5 Orientation (M7; interaction rules are a proposal, Q3)

Orientation is as the label reads once stuck on: `landscape` (wider than tall) or `portrait` (taller than wide), as the mockup page defines it. It is a second input of `resolve_variant(style, orientation, kind, medium)`; default `landscape`. The size is never chosen: the medium decides it.

Proposal, for the maintainer:

| Case | What happens | What the UI shows |
|---|---|---|
| Style **Tower** | Inherently portrait: the orientation is `portrait` and fixed | The orientation control shows "Portrait" selected and "Landscape" disabled with the reason "Tower is a portrait label" |
| Portrait, style with a portrait variant on the medium (only Tower has one: QL 62, QL 29, portrait sheet cells) | that variant | the resolved variant name under the select |
| Portrait, style without a portrait variant (Kept style, Name first, Headline, Kind bar) | The hub draws the **Tower** (the nearest portrait design) and says so (`Variant.fallback_from`) | note "Drawn as Tower: <style> has no portrait form" |
| **P-touch tape** (every width) | Orientation is ignored: a strip has no portrait, a portrait strip is a landscape strip stuck on its side (mockup page) | the control is disabled, "Tape prints as a strip" |
| Sheet cell | Orientation follows the cell shape first: portrait on a landscape cell (or the reverse) is not drawn rotated; the variant for the cell wins and the control shows the cell's own shape | note "This sheet's cells are landscape" |
| QL 62 landscape in the Kept style | `across` (the roll's width carries the text) for `kept_compact`/`kept_small`, `along` for `kept_large` per size (section 5.1); orientation `landscape` covers both | none |

A rotated copy of a landscape label (print it turned 90 degrees) is rejected as the portrait answer: text running up a tape or roll reads badly and every QR/text rule of print-feasibility was measured upright.

## 6. The code, grouped like Kept

Kept shows a short code in two groups of three: `printedCode` in `packages/shared/src/short-code.ts` of the public source [keptinventory/kept](https://github.com/keptinventory/kept/blob/75dda8941348c723d260b78a815a1333f6659e37/packages/shared/src/short-code.ts) (commit `75dda89`, 2026-12-16; the function says "A code as it is printed (D134): ... 3 + 3 around a non-breaking hyphen, `7KQ4MZ` to `7KQ‑4MZ`", where the hyphen is U+2011, `PRINTED_CODE_HYPHEN`). The web app's map uses the same split (`apps/web/src/map/engine/engine.ts`, `printed`). **There is no underscore in Kept's rule**; the mockup page drew `K7D_2QX` for the Kept cards, which is not Kept's form (Q2).

Labelyard already prints the same split with an ASCII hyphen (`codes.printed_code`: `7KQ-4MZ`, fonts have U+002D, not every font has U+2011), and `parse_reference`/`_fold` accept U+2010 to U+2015 and `-`, so a typed or scanned code folds back either way. Decision: **keep `printed_code` unchanged (B3)**; the Kept style prints it bold without the word "Kept" (the mockups' line 1), the other styles in the place their mockup gives.

## 7. What the lines hold

All three kinds: **code**, **name**, **line 3**. Line 3 is the place path for a thing and a place, brand and model for a container (the place stays left off a container on purpose, as in P4 note `place_left_off`).

- **Path form (M5):** the steps of Kept's `path` **without the first element** (the location), joined with ` › `, unchanged `place_path_of` (`UG › Büro`; for a thing outside any place the "Unplaced" step goes as today). `thing_lines` no longer prints `In <last step>`; the P4 mockup p4-06 for a thing is superseded by this page.
- **Kept style:** the full path, bounded to `PATH_MAX` steps and `LINE_MAX` characters as today, cut at the **front** with `…` by pixel width when it does not fit one line (the last steps matter most). Name: up to two lines, then `…`.
- **Other styles (proposal B4, for the maintainer):** the same full path in the same form on one line, cut at the front; **Tower on QL 29** and every variant the matrix gives only one text line to the path show **the last two steps**; variants without room for a third line (9 mm and below, `kept_small`) drop the path and keep code and name.
- Container line 3 (`brand model`) keeps P4's cleaning (leading "Box " and trailing size dropped).

## 8. QR content per medium (M3)

| Medium | QR holds | Why |
|---|---|---|
| QL rolls, tape from 12 mm up, sheet cells | the address `<integrations.kept.web_url>/l/<short_code>` (ADR 0088) | fits at 2 dots/module or better; a phone camera opens it |
| Tape 9 mm and 6 mm | the bare short code, 6 characters of the uppercase alphanumeric set, QR version 1 (21 modules) | the full address needs version 3 (29 modules + quiet zone): fewer than 2 dots/module on 50 dots, fewer than 1 on 32 |

A bare code is read by Kept's scanner and by a phone camera as plain text; Kept's own scan accepts a bare typed code (`normaliseInputCode`, folded by `fold_short_code`). The label says so in the print dialog (note key `short_code_qr`). A bare code needs **no web address**, so a Kept label on 9 or 6 mm tape prints without `integrations.kept.web_url`; ADR 0088's `web_address_required` applies to the variants that carry the address. This changes a decision, so it is a new, complete ADR (section 14).

## 9. Settings, migration, API

### 9.1 Keys (proposal, Q3)

The maintainer decided that the layout follows the medium (M4); what the **Settings per-kind default** looks like is this document's proposal, not a maintainer decision (Q3). Proposal: `integrations.kept.label.<kind>.style` (enum `kept|name_first|headline|kind_bar|tower`, default `kept`), `integrations.kept.label.<kind>.size` (enum `standard|small|large`, default `standard`), `.copies` unchanged. **Replaced in the registry (the only Settings change):** `.content_type`, `.layout_preset`, `.orientation` go; `KEPT_LABEL_PRESETS` and `KEPT_LABEL_ORIENTATIONS` go with them. `KEPT_LABEL_CONTENT_TYPES` stays: the Kept rule source still offers the generic content types (section 9.4).

### 9.2 Migration of stored values (proposal with 9.1; Alembic, strictly after head `20261213i4`, or the head at implementation time)

Per kind, from the stored rows only (a kind with no stored row keeps the defaults and gets no new row):

| Old stored value | New value |
|---|---|
| any `content_type` (`qr_three_lines`, `qr_two_lines`, `qr_one_line`, `qr_only`) | style `kept` (the four types all drew QR left, which is the Kept family; B5) |
| `orientation = along` | size `large` |
| `layout_preset = small_qr` (across) | size `small` |
| `layout_preset = compact` or `standard`, orientation across | size `standard` |

The old rows are deleted. The migration carries its **own frozen copy** of this mapping and imports nothing from `app` (as `20261213i2` does); a test pins the migration to the same table. Downgrade restores nothing it cannot recompute: it writes `layout_preset`/`orientation` back from `size` and drops `style`.

### 9.3 API

`LabelDefaults` (`app/schemas/label_data.py`, answered as `extra["label_defaults"]` by the lookup) drops `content_type`, `layout_preset` and `orientation` and gains `style: str`, `size: str`. `sources` stays and now describes the style-independent parts (QR, code, name, line 3) in print order. `RawLabelData` and `LabelData` gain an optional `kept` object (`KeptFacts`: `kind`, `code`, `name`, `place_path: list[str]`, `brand_model: str | None`, `style`, `size`) used with `content_type=kept_label`. The print request sets `content_type: "kept_label"` for Kept items; `qr_payload` carries the address, the renderer swaps it for the bare code on 9 and 6 mm (section 8). OpenAPI and `schema.gen.ts` are regenerated.

### 9.4 Inbox select (decided, M6), rule editor (open, Q3)

**Inbox and cart (M6).** A Kept line's layout select lists the five styles instead of the six generic layouts (the select is driven by the source's offered layouts; beside it sits the orientation control of M7, `GET` of the inbox layouts). The choice is stored as the tagged layout `{"kind": "kept_style", "style": "tower", "orientation": "portrait"}` (`orientation` optional, default `landscape`), a new kind registered in `inbox/layouts.py` (the registry was built so a new kind needs no migration); no choice means "the kind's default style". Size and variant are never stored on the line: `resolve_variant` picks them for the medium at print time, so one line prints correctly on a QL, a tape and a sheet. Other sources keep their generic list unchanged.

**What happens to existing Kept lines and decisions.** A line already in the cart with a stored generic layout (`{"kind": "content_type", ...}`) keeps it and prints as stored; its select shows "Previous layout: <name>" as a read-only first entry until the user picks a style. Parked lines keep their stored fields (the P4 line map) and print through the generic renderer until refreshed or re-chosen. Rules and the integration default are **not** touched by P5b.

**Rule editor and rule source (proposal, Q3).** Until the maintainer decides, the editor's layout picker for Kept decisions and the Kept rule source's content types stay as in P5a, and a decision may additionally name a `kept_style` layout. A decision without a layout prints in the kind's style (`kept_label`). The follow-up, if the maintainer wants the generic list gone from rules too, is small: rules with a `content_type` layout of source `kept` are set to no layout, and the picker offers the styles.

## 10. Security

The renderer takes text from Kept (names, paths): control characters and length are bounded by `KeptLabelPayload` and `lines._bounded` today; the new renderer adds a width cut by pixels and never draws outside its box (hostile-input test in section 11). The QR payload is built by the server only (ADR 0088); the bare short code is the folded, validated code (`fold_short_code`), never caller text. No new route, no new secret.

## 11. Tests and acceptance

- **Pure:** `resolve_variant` over the full grid (style x medium x kind x cell sizes): every cell resolves; fallback order; the rows of section 5.2 pinned by name; impossible combinations never returned. Code grouping equals Kept's `printedCode` for 6 characters and passes other lengths through. Path forms: location dropped, Unplaced dropped, front cut, last two steps.
- **Render, per variant:** the image has the medium's printable height; the QR decodes to the expected payload (address or bare code) from the rendered bitmap (the ADR 0071 pattern, `test_on_6_mm_the_qr_code_holds_the_short_code_and_decodes`); every module is a whole number of dots; no ink beyond the printable area; the smallest text is at least 2.5 mm em; a worst-case name (the mockup's long names) never grows the QR code.
- **Counter-tests** (each regression test once against the unfixed code, the layer that fires named): a style without a variant must fall back and not raise; the bare code on 12 mm must be refused by the table (test fails if the rule is removed); the migration maps `along` to `large`.
- **Wiring:** lookup, webhook delivery, rule-tester preview and sheet print draw the same label for the same item (one builder, as P5a B11); `web_address_required` only for variants that carry the address; 9 mm tape prints without an address.
- **Frontend:** the style setting per kind with a live preview of the variant for the selected printer's medium; the print dialog shows style and, when the hub fell back, why.
- **Hardware (maintainer):** one QL, one PT, one sheet; results go into `docs/learnings/print-feasibility.md`; the builder asks for the print and never fakes it.

## 12. UI touch points and mockups

| Screen | New or reused |
|---|---|
| Layout mockups (`p5b-01`, all media) | **done**, in PR #550 |
| Settings, Kept, label format per kind: style cards (five) with the variant preview for the active printer's medium, size select where the QL 62 offers one, copies | **new mockup P5b-2** (replaces the content type, preset and orientation fields) |
| Print dialog for a Kept item: style, resolved variant, fallback note, the `short_code_qr` note on 9 and 6 mm | **new mockup P5b-3**, variant of the P4 print dialog |
| Inbox and cart: the layout select of a Kept line with the five styles and the landscape/portrait control (disabled states of 5.5), the "Previous layout" entry for old lines, the resolved variant under the select for the chosen printer | **new mockup P5b-4**, variant of P3 01 (M6) |
| Rule editor: Kept decision, style option beside the existing layout picker | **small mockup P5b-5**, variant of P3 06 (shape depends on Q3) |

Backend tasks start before the mockups are approved; UI tasks wait for them (D25).

## 13. Order of work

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
| **0089 / D80** | A Kept label's style is set per kind and the hub picks the variant for the medium by a pure function with a fixed fallback; the per-kind layout preset, content type and orientation settings are replaced | Related: 0071, 0081, 0087 |
| **0090 / D81** | The QR of a Kept label holds the address from 12 mm tape, QL rolls and sheet cells up, and the bare short code on 9 and 6 mm tape; the web address is needed only where the address is printed | **Supersedes 0088** (restated completely) |
| **0091 / D82** | A Kept label shows the full place path without the location (Kept's form); `In <last step>` is dropped | Related: 0081 |

## 15. Builder's calls

| # | Call |
|---|---|
| B1 | Default style `kept` for all three kinds |
| B2 | One extra setting `size` for the QL 62 Kept style (`small`, `standard`, `large`) so the three mockup sizes stay choosable without a setting per variant; ignored elsewhere |
| B3 | The code is printed with the ASCII hyphen as today; U+2011 is not used in print fonts |
| B4 | Path form of the non-Kept styles (section 7) |
| B5 | Every old content type migrates to style `kept` |
| B6 | Fallback order requested, `kept`, `name_first`, plain |
| B7 | The 6 mm one-line variant prints the name; the code lives in the QR |
| B8 | `kept_label` carries facts, not pre-mapped lines (spool-label pattern); the old line map stays for legacy lines and the generic types |
| B9 | `orientation` is part of the stored `kept_style` layout; `size` is not stored on a line |

## 16. Open questions only the maintainer can answer

1. **Q1, four styles or five.** The issue says "Four styles"; the maintainer's later list of the inbox select names five: Kept style, Name first, Headline, Kind bar, Tower. This spec builds **five style values** (the select list) and treats "Headline" as the large-media sibling of "Name first" (the fallback sends one to the other where the medium has only one of them). Say if Name first and Headline should be one style (four values).
2. **Q2, the code form.** Kept groups 3 + 3 with a non-breaking hyphen (`K7D‑2QX`), not an underscore (section 6). Print the hyphen form as today (B3), or do you really want the underscore on labels?
3. **Q3, Settings default and rule editor.** M6 (the inbox select) and M4 (the layout follows the medium) are decided. Not decided, and proposed only: (a) the Settings per-kind default becomes a **style** plus a QL 62 **size** and the old content type, preset and orientation keys are replaced (sections 9.1 and 9.2); (b) the rule editor's picker for Kept decisions gets the styles next to, or instead of, the generic content types (section 9.4). (c) the orientation rules of section 5.5 (Tower fixed portrait, a portrait request for a style without a portrait form drawn as Tower, no choice on tape or sheet cells). Confirm, change or drop each.

## 17. Maintainer approval

Pending (this page and the mockups, PR #550).
