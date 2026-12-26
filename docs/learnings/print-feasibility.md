<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# What prints on which medium

This file answers one question: **what can be printed, and read back, on which medium?** It holds the results of real prints, so the same question is not settled again in every issue.

It is **mandatory reading** before choosing a layout, a QR payload or a font size for a medium. When a print on real hardware confirms or refutes something, add it here in the same PR.

Each entry says how it is known:

- **Printed** — printed on real hardware and checked (scanned, measured or read).
- **Decided** — an ADR or issue fixed it, but nobody has printed it yet.
- **Calculated** — follows from the dot counts below, not from a print.

## Printable height per medium

The printable height in dots limits everything else. At 180 dpi one dot is about 0.14 mm. Source: `PT_TZE_TAPES` and `PT_HS_2_1_TAPES` in `backend/app/printer_models/pt.py`.

| P-touch tape | Laminated (TZe) | Heat-shrink 2:1 |
|---|---|---|
| 3.5 mm (`width_mm=4`) | 24 dots | — |
| 6 mm | 32 dots | 28 dots |
| 9 mm | 50 dots | 48 dots |
| 12 mm | 70 dots | 66 dots |
| 18 mm | 112 dots | 106 dots |
| 24 mm | 128 dots | 128 dots |

QL rolls: see `dots_printable` in `backend/app/printer_models/ql.py`.

## QR codes

A QR code of version *v* is `17 + 4v` modules wide. Every module needs at least one whole printer dot, better two. A longer payload needs a higher version, so more modules must fit into the same height.

| Medium | QR content | Status | Evidence |
|---|---|---|---|
| P-touch 12 mm TZe (PT-P750W) | `qr_two_lines`: QR 66 × 66 dots at x=2, y=2, text from x=72 | **Printed** — a phone scans it reliably | 2026-06-04 four-variant smoke test, winner V4; values in [#101](https://github.com/strausmann/labelyard/issues/101) |
| P-touch 12 mm TZe | Full URL, code over the tape height next to two text lines | **Printed** — a phone read it on the first try | 2026-12-09, [#503 comment](https://github.com/strausmann/labelyard/issues/503#issuecomment-7546639905) |
| P-touch 12 mm TZe | QR drawn on a 300 dpi canvas (106 px high) and scaled down | **Printed, failed** — the top 2–3 modules were cut off, not scannable | 2026-06-03; fixed by rendering at the printer's 180 dpi (70 dots) |
| P-touch 18 mm and 24 mm TZe | `qr_two_lines` | **Calculated** — geometry scaled from 12 mm by dot ratio, not smoke-tested yet | `TAPE_GEOMETRY`, [#101](https://github.com/strausmann/labelyard/issues/101) |
| QL 62 mm DK roll | Three across-width presets, QR 18.8 or 21.9 mm | **Printed** — scanned reliably, see [below](#ql-62-mm-across-the-tape-width) | 2026-11-09, [#258](https://github.com/strausmann/labelyard/issues/258) |
| QL 12 mm DK roll | Text and QR with two lines; a Kept label draws the P-touch 12 mm forms (the tape width does not say "QL"), as every generic layout does | **Open** — not printed yet | [#381](https://github.com/strausmann/labelyard/issues/381) |
| P-touch 9 mm TZe | Full Spoolman link | **Decided**, not printed yet | [ADR 0071](../decisions/0071-spool-labels-offer-only-spool-layouts.md) |
| P-touch 6 mm TZe | Spoolman short code `WEB+SPOOLMAN:S-<id>` (QR version 1) | **Decided**, decoded from the rendered bitmap by `test_on_6_mm_the_qr_code_holds_the_short_code_and_decodes` in `backend/tests/unit/services/test_spool_label_narrow.py`; not printed yet | [ADR 0071](../decisions/0071-spool-labels-offer-only-spool-layouts.md) |
| P-touch 6 mm TZe | Full URL | **Not feasible (calculated)** — fewer than one dot per module | [ADR 0071](../decisions/0071-spool-labels-offer-only-spool-layouts.md), rejected alternatives |
| P-touch 3.5 mm TZe | — | No QR code | [ADR 0071](../decisions/0071-spool-labels-offer-only-spool-layouts.md); `test_on_3_5_mm_there_is_no_qr_code_and_the_text_starts_at_the_front` |

## QL 62 mm across the tape width

Status: **Printed** on a QL-820NWB with 62 mm DK endless tape on 2026-11-09 ([#258](https://github.com/strausmann/labelyard/issues/258)). The text runs across the tape and the label length follows the content. The maintainer chose Compact as the preferred layout (a saved layout with a preview); the other two stay available as templates.

| Preset | Preview | QR code | QR quiet zone along the feed | Layout margin along the feed | Feed margin sent | Content length |
|---|---|---|---|---|---|---|
| Compact (preferred) | ![Compact preview](img/ql62-across-compact.png) | 18.8 mm (6 px modules, QR version 3) | 2 modules | 0 mm | 0 dots | 16.8 mm |
| Small QR | ![Small QR preview](img/ql62-across-small-qr.png) | 18.8 mm | 4 modules | 0.5 mm | 12 dots | 19.8 mm |
| Standard | ![Standard preview](img/ql62-across-standard.png) | 21.9 mm (QR budget 42 % of the width; the 7 px modules x 37 = 259 px come to 37 %) | 4 modules | 2 mm | 35 dots (`brother_ql` default) | 26.0 mm |

Common to all three:

- The width across the tape is exactly `dots_printable[0]` = 696 px at 300 dpi, so `brother_ql` never resizes the image.
- The QR code is on the left. Every module is a whole number of device pixels. The quiet zone across the width is 4 modules.
- The text block sits to the right of the QR code: the code (asset tag) in IBM Plex Mono Bold, largest; the title in Atkinson Hyperlegible Next Bold; the model in Atkinson Hyperlegible Next Regular; the serial in IBM Plex Mono.
- Text is rendered in greyscale and then thresholded at about 55 % ink.
- Within a preset the QR size is fixed per tape width. More text makes the label longer and never makes the QR smaller (maintainer decision).

Findings (both resolved by four prints in a row on 2026-11-09):

- **Feed:** the QL-820NWB keeps about 3 mm of feed at each end whatever feed margin is sent (35, 12 or 0 dots). The labels only got shorter by the layout margin removed in the image. Keep the `brother_ql` default feed margin, since sending less has no effect, and minimise only the layout margin and the quiet zone along the feed. Minimum label length is the content plus about 2 × 3 mm.
- **Scanning:** all four printed QR codes scanned reliably with a phone, including Compact with its 2-module quiet zone along the feed. Compact keeps 2 modules along the feed and 4 across the width.

The preview images are the approved spike output. The golden images in `backend/tests/fixtures/ql_layout/` share their dimensions (696 × 198, 234 and 307 px) but differ in the text area, so they are not a substitute.

## Kept labels

The Kept label is drawn from the item's facts by `backend/app/services/kept_label/`; the variant follows the medium (`resolve_variant`). Every QR code has whole-dot modules at the size below and is refused, never shrunk, when the address needs more modules than its box holds. Text is at least 2.5 mm em everywhere (18 dots at 180 dpi on tape); the other QL variants use 2.7 mm, and the Tower on QL 29 draws its path at 2.5 mm, as the mockup does. 1.9.0 P5b, [#551](https://github.com/strausmann/labelyard/issues/551).

| Medium | Variant | QR code | Status | Evidence |
|---|---|---|---|---|
| QL 62 mm across (the automatic choice) | `kept_compact`: code (bold), name on two lines, path | 6 dots per module, version 3, quiet zone 2 modules along the feed | **Printed** — QL-820NWB, 62 mm continuous roll, 1.9.0-rc.5, 2026-12-25: came out as the preview shows (maintainer). Scanning not reported yet | decoded from the bitmap by `test_kept_compact_is_62_wide_with_qr_at_6_dots_per_module` |
| QL 62 mm along | none: the former `kept_large` band (over 16 cm of roll per label). A stored `along` prints the style's automatic form across ([ADR 0089](../decisions/0089-a-kept-labels-style-and-direction-are-set-per-kind-and-the-variant-follows-the-medium.md)) | — | **Printed, not used** — 2026-12-25, maintainer: of no use for Kept | `test_along_on_ql_62_is_the_automatic_form_of_the_style_with_a_note` |
| QL 29 mm along | `kept_ql29`: band 306 dots high | 8 dots per module (box 22.4 mm) | **Calculated** — the 29 mm roll has no generic layout | `test_kept_ql29_fits_306_dots_at_8_dots_per_module_and_is_not_refused_by_the_geometry_lookup` |
| P-touch 24 mm TZe | `kept_tape`: code, name (two lines), path; band 128 dots high | 4 dots per module, version 3 (116 dots, 6 dots margin) | **Calculated** — geometry scaled from the printed 12 mm | `test_18_and_24_mm_use_the_modules_of_spec_5_2` |
| P-touch 18 mm TZe | `kept_tape`: band 112 dots high | 3 dots per module, version 3 (87 dots, 12 dots margin) | **Calculated** | `test_18_and_24_mm_use_the_modules_of_spec_5_2` |
| P-touch 12 mm TZe | `kept_tape_12`: code, name, path or, for a container, brand and model (three lines; two when there is no third) in 2.5 mm text | 2 dots per module, version 3 (58 dots, the geometry printed 2026-12-09) | **Calculated** — the QR geometry is the printed one, the Kept text lines are new | `test_12_mm_with_and_without_a_path_has_three_or_two_lines` |
| P-touch 9 mm TZe | `kept_tape_9_short`: code over name on two lines (2 x 24 of 50 dots) | the bare short code, version 1, 2 dots per module (42 of 50 dots) | **Decided** — the address would need 58 dots | `test_9_mm_qr_decodes_to_the_bare_code_at_2_dots_per_module`, `test_9_mm_kept_style_has_two_lines_code_over_name_as_drawn` |
| P-touch 9 mm TZe | `text_only_9` (Name first): name 3.2 mm over path (or brand and model) and code, no QR code | none | **Decided** | `test_text_only_9_mm_has_the_name_large_over_the_path_and_the_code` |
| P-touch 6 mm TZe | `one_line_short_6`: the name (3.2 mm) and the code (2.5 mm) on one line | the bare short code, version 1, 1 dot per module (21 of 32 dots) | **Decided** — decoded from the rendered bitmap, not printed yet | `test_6_mm_qr_is_version_1_at_1_dot_per_module_and_decodes` |
| P-touch 3.5 mm TZe | `text_only_3_5`: code and name, text from the front | none | **Decided** (ADR 0071) | `test_3_5_mm_has_no_qr_and_the_text_starts_at_the_front` |
| QL 62 mm across, Headline | `headline`: the name 7 mm over the width (two lines), below it the QR code with the code (bold) over the path; 696 dots wide, length follows the content | 6 dots per module, version 3, box 33 modules | **Calculated** | `test_headline_qr_row_is_6_dots_with_the_code_and_the_path_to_its_right`, `test_headline_length_follows_the_content` |
| QL 62 mm across, chosen across, Headline | `headline_stacked`: the name 6.6 mm on top, the QR code below it, the code and the path last; 696 dots wide, at most 200 mm | 10 dots per module, never shrunk | **Calculated** | `test_the_stacked_forms_put_the_name_on_top_and_the_qr_below`, `test_the_headline_stacked_is_never_shrunk_to_fit` |
| QL 29 mm along, Name first | `name_first_ql29`: 90 x 29 mm (1063 x 306 dots), the name 6.2 mm (two lines), the path left and the code right on the bottom row, the QR code right | 8 dots per module, version 3 | **Calculated** | `test_name_first_ql29_is_306_dots_across_and_decodes` |
| P-touch 24, 18 and 12 mm TZe, Name first (and Headline: the same drawing) | `name_first_tape`: the name 5.4 / 4.6 / 4.0 mm (two lines on 24 and 18, one on 12), the path left and the code right on the bottom row, the QR code right; the text is 2.5 mm at the least | 4 / 3 / 2 dots per module, version 3 | **Calculated** | `test_name_first_on_tape_fits_each_width`, `test_name_first_and_headline_are_the_same_drawing_on_pt_24_and_18` |
| P-touch 24 and 18 mm TZe across, Name first stacked | `name_first_stacked_tape`, drawn upright (128 / 112 dots wide), the name 2.6 / 2.5 mm on up to three lines (long words are cut inside the word), the QR code across, the code and the path below; `render_kept_label` returns it as the band (`band.to_pt_band`) | 4 / 3 dots per module, centred | **Calculated** — which way the stacked tape label reads is an open hardware check (see the band row below) | `test_the_stacked_forms_put_the_name_on_top_and_the_qr_below` |
| P-touch 24 and 18 mm TZe across, every stacked form | `kept_stacked_tape`, `kind_bar_stacked_tape`, `tower_tape`, `name_first_stacked_tape`: drawn upright (128 / 112 dots wide), turned by `PT_ACROSS_TURN` (`ROTATE_90`, counter-clockwise: the top row of the label is the first column of the band) into a band as high as the head's pins, because the tape backend has no orientation argument | 4 / 3 dots per module, centred | **Calculated** — **open check for the hardware print: which way does the stacked tape label read** on the stuck tape; if it reads upside down the turn is `ROTATE_270`, one constant | `test_a_stacked_tape_image_is_the_band`, `test_the_top_of_the_upright_label_is_the_first_column_of_the_band` |
| QL 62 mm across, Kind bar | `kind_bar`: a solid bar 7.5 mm high (kind symbol left, the code in white right), below it the QR code with name and path; 696 x about 331 dots | 6 dots per module, version 3 | **Printed** — QL-820NWB, 62 mm continuous roll, 1.9.0-rc.5, 2026-12-25: the solid bar came out as the preview shows (maintainer). Scanning not reported yet | `test_the_kind_bar_is_a_solid_band_of_the_declared_height_and_the_code_is_white` |
| QL 62 mm chosen across, Kept style stacked | `kept_stacked` (QR on top, code bold, name, path left aligned); 696 dots wide, length follows the content up to 200 mm (`KEPT_ACROSS_MAX_LENGTH_PX`, applied by the Kept renderer; every other content type keeps the 50 mm cap) | 12 dots per module, never shrunk | **Printed** — QL-820NWB, 62 mm continuous roll, 1.9.0-rc.5, 2026-12-25: came out as the preview shows (maintainer). Scanning not reported yet | `test_a_stacked_ql62_label_is_not_cut_at_50_mm_and_keeps_its_qr_size`, `test_other_content_types_keep_the_50_mm_across_cap` |
| QL 62 mm chosen across, Kind bar stacked | `kind_bar_stacked` (bar 8.5 mm, QR, name, path); 696 dots wide, up to 200 mm | 10 dots per module, never shrunk | **Calculated** | the same tests |
| QL 62 mm across, Tower | `tower`: the QR code centred on top, then name (6 mm, two lines), path (3 mm) and code (4.6 mm), centred; about 62 x 56 to 64 mm | 12 dots per module | **Printed** — QL-820NWB, 62 mm continuous roll, 1.9.0-rc.5, 2026-12-25: came out as the preview shows (maintainer). Scanning not reported yet | `test_tower_qr_is_centred_on_top_and_decodes` |
| QL 29 mm across, Tower | `tower_ql29`: 306 dots wide, the QR code at 8 dots (box 22.4 mm), name 3 mm, path 2.5 mm on one line showing the last two steps, code 3.4 mm | 8 dots per module | **Calculated** — the mockup's 2.5 mm path; the 29 mm roll has no generic layout | `test_tower_on_ql29_keeps_the_last_two_steps_of_the_path_and_is_across_on_a_roll_without_an_across_layout` |
| Classic: QL 62 mm (across only), QL 102 mm, P-touch 18 and 24 mm TZe, sheet cells | `classic`, `classic_tape`, `classic_cell`: the 1.9.0-rc.2 label, drawn by the generic layout with the stored content type, preset and direction (the direction is followed on QL 102 only); a thing's line 2 stays `In <last step>`; characters the font lacks print as `?`, never as an empty box (ruling 2026-12-17) | the address, as rc.2 (the generic layout decides the module size) | **Printed** — the maintainer's container labels of 2026-12; QL 62 across again with QL-820NWB, 62 mm continuous roll, 1.9.0-rc.5, 2026-12-25: came out as the preview shows (maintainer). Scanning not reported for that run | `test_classic_is_byte_identical_to_the_rc2_label_from_hand_written_inputs` |
| Sheet cell 70 x 36 mm (A4, 24 per sheet), Kept style | `kept_cell_3`: QR code left, code (bold, 6 mm), name on two lines (4.6 mm), path (3 mm); the variant is chosen from the cell, the QR code is the sheet's (whole device pixels, four quiet modules inside its square) | 8 dots per module at 300 dpi (0.68 mm), version 3 | **Calculated** — the mockup's cells, decoded from the rendered bitmap | `test_the_mockup_cells_draw_their_variant_and_the_qr_decodes` |
| Sheet cell 70 x 36 mm, Headline and Kind bar | `headline_cell` (name across the top, QR row below) and `kind_bar_cell` (black bar with symbol and code, QR and text below) | Headline 3 dots (0.25 mm), Kind bar 6 dots (0.51 mm) at 300 dpi | **Calculated**; the bar costs ink, not thermal dots | same test |
| Sheet cell 66.7 x 25.4 and 45.7 x 25.4 mm (Letter 30-up, A4 40-up) | `kept_cell_3`, text sizes follow the cell height (2.5 mm em at the least) | 5 dots (0.42 mm) at 300 dpi | **Calculated** | same test |
| Sheet cell 38.1 x 21.2 mm (A4 65-up) | `kept_cell_2`: code and name, the path is left off | 4 dots (0.34 mm) at 300 dpi | **Calculated** | same test |
| Sheet cell 25.4 x 10 mm (A4 189-up, the ASN size) | Kept: `qr_and_code`: QR code and the grouped code, no name. **Paperless ASN label** (the cell source `paperless-asn`, never this variant): its own design in `backend/app/asn/labels.py`, the QR code and the same text beside it, drawn on the whole cell less 0.5 mm, text never cut | Kept: 2 dots (0.17 mm) at 300 dpi: **below the 0.25 mm of the other cells, marginal**; print at 600 dpi (4 dots) or test it first. **ASN label: whole-dot modules at the floor of 3 dots (0.25 mm) at 300 dpi and 6 at 600, never lower; quiet zone four modules, two when the floor needs it; a label that does not fit is refused, not drawn smaller** | Kept: Calculated, hardware check pending (it decodes at 150, 300 and 600 dpi). **ASN label: Calculated, not yet measured on hardware** (decodes with the reader Paperless uses; the L4731REV print and the 0 mm vertical gap V2 are open: see [Open checks](#open-checks) for exactly what to print and what to look at) | `test_the_cell_draws_at_every_job_resolution`; ASN: `backend/tests/unit/asn/test_asn_labels.py` |
| Sheet cell 63.5 x 88.9 mm (A4 9-up), Tower | `tower_cell`: QR code centred on top, name, path, code centred | 12 dots (1.0 mm) at 300 dpi | **Calculated** | same test |
| Sheet cell, `across` | the variant of the cell **turned by 90 degrees** (chosen for the swapped cell, drawn upright, turned clockwise into the cell): a 70 x 36 cell draws `qr_and_code`, a portrait 63.5 x 88.9 cell the side-by-side label; the Tower asked turned falls back to the Kept style. Classic is never turned | as the variant | **Calculated**; the clockwise turn is the mockup's, no hardware check yet | `test_across_in_a_portrait_cell_draws_a_side_by_side_label_turned`, `test_a_classic_cell_ignores_across` |
| Sheet cell, sheet type without a QR code | the same variant without the QR code (the text takes its room); no web address is needed | none | **Calculated** | `test_a_cell_without_qr_draws_text_only_and_needs_no_web_address` |
| Classic: P-touch 12 mm TZe | `classic_tape`: the generic along strip | the address, the generic geometry, 2.3 dots per module | Marginal quiet zone, hardware check pending (it decodes from the rendered bitmap) | `test_classic_is_byte_identical_to_the_rc2_label_from_hand_written_inputs` (the 12 mm cases decode) |
| Classic: QL 29 mm, P-touch 9, 6 and 3.5 mm TZe | none: the Kept style's variant (`kept_ql29`, `kept_tape_9_short`, `one_line_short_6`, `text_only_3_5`), `fallback_from == classic` | the Kept style's rule: rc.2's address QR had 1.59, 0.97 and 0.69 dots per module on 9, 6 and 3.5 mm tape (calculated; 6 and 3.5 mm not feasible); QL 29 was refused by rc.2 | **Decided** (maintainer, 2026-12-17) | `test_classic_on_9_6_and_3_5_mm_tape_falls_back_to_the_kept_style`, `test_classic_on_ql_29_falls_back_and_says_so` |

**Classic text the fonts lack (ruling, 2026-12-17).** Classic does not print empty missing-glyph boxes: before the generic engine draws, the lines go through `draw.printable` like every other style (a run of undrawable characters, such as emoji or Arabic, becomes one `?`; invisible format characters and variation selectors are dropped). Each line is checked against the exact face the generic render draws it in: QL 62 and 102 draw the name line in IBM Plex Mono Bold (Latin, Cyrillic, Vietnamese; no Greek or Arabic) and the other lines in Atkinson (Latin only), P-touch tape draws every line in DejaVu Sans (also Greek, Cyrillic, Arabic, arrows). Identity with rc.2 is required only where rc.2's output was legible, that is for text the drawing face covers. `test_classic_never_prints_empty_boxes_for_characters_the_font_lacks`.

**How Classic was proven identical to rc.2.** Extract the rc.2 code into a scratch directory (`git archive 7feb23f5 backend/app | tar -x -C <dir>`) and run it with that directory first on the import path. Render each input through rc.2's own pipeline (`kept_lines`, `line_map(kind).apply`, `fit_content_type`, then `LayoutEngine().render(tape, content_type, LabelData(...), orientation=..., preset=...)`) and through P5b (`build_kept_facts(style=CLASSIC, classic=ClassicLayout(...))`, then `LayoutEngine().render(tape, ContentType.KEPT_LABEL, ...)`); compare size and sha256 of the pixels. Input grid: items (container with brand and model, place, thing in a place, thing outside any place, plus names with a leading "Box " or a size in brackets, a long path step, a deep path, umlauts) x tapes 62, 102, 24, 18, 12 mm x orientation none, across, along x the four content types x the presets compact, small_qr, standard (62 and 102 only). Result: byte-identical on QL 62, QL 102 and P-touch 24, 18 and 12 mm. Since 2026-12-25 one difference is deliberate: on QL 62 a stored `along` prints across (ADR 0089). An `across` on P-touch tape is the one difference: rc.2 refused it (`UnsupportedTapeError`), Classic draws along and says `tape_has_no_across_layout`. The committed tests do the same against the frozen copy `rc2_reference.py` and hand-written literals.
| P-touch 24 and 18 mm TZe across, Kind bar stacked | the bar 5 mm high (about 35 dots) across the printable width with the kind symbol and the code in white (2.8 / 2.5 mm), the QR code below it, name and path last | 4 / 3 dots per module | **Calculated** — a 5 mm bar on tape is the same load per area as on the QL: print test | `test_tape_has_the_bar_on_top_and_the_qr_across_the_printable_width` |
| Any medium, characters the font lacks | Arabic, emoji and other characters outside Plex Mono and Atkinson print as one `?` per run | **Limit** — the repo ships no broader fallback face (DejaVu covers no emoji), so a coverage check replaces them instead of printing an empty box | `test_characters_the_font_lacks_never_print_as_empty_boxes` |
| QL 102 mm and the other rolls (38, 50, 54 mm) | the plain label: the P4 label, its refusals included (QL 38, 50, 54 answer `unsupported_tape`) | as before | **Printed** (as P4) | `test_the_plain_label_equals_the_p4_label` |

## Text

| Medium | Font size | Status | Evidence |
|---|---|---|---|
| P-touch 12 mm TZe | Identifier 22 px, title 18 px (DejaVu Sans) | **Printed** — both easy to read | 2026-06-04 smoke test, V4 |
| Any | Font size without a TrueType font in the image | **Printed, failed** — Pillow falls back to a fixed bitmap font and ignores the size | 2026-06-04; the image ships `fonts-dejavu-core` |

## Feed between labels

| Way of printing | Blank tape | Status |
|---|---|---|
| One print call per label (PT-P750W) | about 22.5 mm before every label | **Printed** — 2026-06-04 |
| All labels of a batch in one print call, half-cut between them | about 5 mm between labels | **Printed** with the Brother iOS app as reference — 2026-06-04 |
| QL-820NWB, 62 mm DK endless tape, any feed margin sent (35, 12 or 0 dots) | about 3 mm at each end, so the minimum label length is the content plus about 2 × 3 mm | **Printed** — four prints in a row, 2026-11-09, see [QL 62 mm across the tape width](#ql-62-mm-across-the-tape-width) |

## Open checks

Print these when the hardware is at hand, then move the row above to **Printed**:

- Kept labels printed on the 62 mm roll on 2026-12-25 (`kept_compact`, `kept_stacked`, `kind_bar`, `tower`, Classic): does a phone read them, and does Kept's scanner?

- 9 mm TZe with a full Spoolman link — does a phone read it?
- 6 mm TZe with the short code — do Spoolman and a scanner read it?
- Kept labels on 6 mm TZe: does a one-dot QR code (version 1, bare short code) read with Kept's scanner and a phone camera?
- Kept labels on 9 mm TZe: does the bare short code at 2 dots per module read with Kept's scanner?
- Sheet cell 25.4 x 10 mm (189-up) with the Kept label at 2 dots per module (300 dpi): does it read with Kept's scanner and a phone camera, and does the clockwise turn of an `across` cell read right when the sheet is stuck on?
- **Paperless ASN label on the Avery L4731REV sheet (A4, 189-up, 25.4 x 10 mm): not yet measured.** The maintainer prints **one** sheet, partly, with the ASN job (new sheet, about 40 labels, the printer's calibration applied for the tray in use, 300 dpi; once more at 600 dpi if the printer offers it), from a series with a marker (for example `ASN-GEM-20107`) and, on the same sheet or a second one, from a series without (for example `ASN00107`). Then look at, and write down here with the date, the printer, the tray, the dpi and the numbers:
  1. **Does Paperless read it?** Scan the sheet's labels (a few on a real page) into Paperless: is the ASN of each document the number on the label, with the prefix and marker stripped (one wrong number is a failure; the run of the whole sheet is the test)? Does a phone camera read the QR code at normal reading distance?
  2. **The grid against the die cuts.** Is each label's QR code centred in its label, at the first, the middle and the last row and in the left and the right column? Measure the offset in mm. This is the open check V2 (the 0 mm vertical gap of the L4731REV): does the vertical pitch of 10 mm hold over 27 rows, or does the last row drift?
  3. **The text.** Is the number readable at 3 mm cap height, not cut, and are both lines (head over number) on one label when the text needs two?
  4. **The quiet zone.** Does the code still read when the label is stuck on a dark or printed page border (four modules at 300 dpi are 1 mm)?
  5. **The ID cell.** Does the code of the sheet itself (the hub's own label in its cell) scan with the hub?
  When these are written down, change the ASN part of the row above to **Printed**.
- Classic label on 12 mm TZe: does the address QR (2.3 dots per module, marginal quiet zone) read with Kept's scanner and a phone camera?
- 18 mm and 24 mm TZe with `qr_two_lines` — do the scaled values hold?
- QL 12 mm DK roll ([#381](https://github.com/strausmann/labelyard/issues/381)).
