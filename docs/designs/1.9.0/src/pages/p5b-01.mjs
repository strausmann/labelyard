// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P5b-1 — Kept label layouts for every medium: (a) in Kept's own style, (b) own designs. Landscape and portrait, large and small,
// QL rolls, P-touch tapes and sheet cells, drawn to scale. Mockup only (D25): no product code.

import { views } from "../p3lib.mjs";
import { LABEL_CSS, STK_CSS, DATA, KINDS, cardHtml, labelHtml, prepare, qrVerdict, textVerdict, stkGroup, stkCard, turnedHtml, dirControl } from "../p5blib.mjs";

const QLP = 58.93; // 696 dots at 300 dpi
const QLX = 1.53;
const note = (a, b) => [a, b];
const MAP_KEPT = note("Line map", "<code>qr_three_lines</code> with a new line map: line_1 = code, line_2 = name, line_3 = path (thing, place) or brand and model (container). The renderer stays as it is.");
const MAP_KEPT2 = note("Line map", "<code>qr_two_lines</code> with line_1 = code, line_2 = name. The path is left off: there is no room for a third line.");

// ---------- QL rolls (300 dpi, 696 dots = 58.93 mm across 62 mm; 306 dots = 25.9 mm across 29 mm) ----------
const ql = (c) => prepare({ medium: "ql", dpi: 300, ...c });
const FEED = note("Feed", "The QL keeps about 3 mm of feed at each end of a label (print-feasibility.md), so the cut label is the drawn length plus about 6 mm of blank tape in the roll, not on the label.");
const QL62 = [
  ql({ id: "ql62-kept-compact", title: "Kept style, compact", dir: "a", orient: "landscape", size: "62 × 20 mm", needs: "line map only", design: "kept", full: { w: 62, h: 20 }, print: { x: QLX, y: 0, w: QLP, h: 20 }, qrTarget: 17, qrQ: 2, em: [4.4, 3.6, 2.7],
    o: { m: 1.5, gap: 2, f1: 4.4, f2: 3.6, f3: 2.7, nl: 2, tg: 0.4 },
    note: [MAP_KEPT, note("Against today", "Today's compact label (below) prints the name large, then brand and model, then <code>Kept 7KQ-4MZ</code> small. Kept's style turns it around: the code leads, bold, because it is what a person types or reads out; the name wraps to two lines."), note("Geometry", "Same QR box as the printed Compact preset (6 dots per module, quiet zone 2 modules along the feed), so it is as scannable as the label printed on 2026-11-09."), FEED] }),
  ql({ id: "ql62-kept-large", title: "Kept style, large (text along the feed)", dir: "a", orient: "landscape", size: "90 × 62 mm", needs: "line map only", design: "kept", full: { w: 90, h: 62 }, print: { x: 0, y: QLX, w: 90, h: QLP }, qrTarget: 40, qrQ: 2, em: [7, 5.2, 3.6],
    o: { m: 3, gap: 3.5, f1: 7, f2: 5.2, f3: 3.6, nl: 3, tg: 0.8 },
    note: [MAP_KEPT, note("Orientation", "The <code>along</code> orientation of QL 62 mm exists today (full-width QR box); this is the Kept-style line map on it. A box the size of a shoe box is readable from about 1.5 m."), note("Length", "90 mm is a choice, not a limit; the roll is endless. Use the same 90 mm for all three kinds so a shelf of boxes looks even.")] }),
  ql({ id: "ql62-kept-small", title: "Kept style, small", dir: "a", orient: "landscape", size: "62 × 15 mm", needs: "line map only", design: "kept", full: { w: 62, h: 15 }, print: { x: QLX, y: 0, w: QLP, h: 15 }, qrTarget: 12, qrQ: 2, em: [3.2, 2.8],
    o: { m: 1.2, gap: 1.6, f1: 3.2, f2: 2.8, nl: 1 },
    note: [MAP_KEPT2, note("Honest limit", "The QR box shrinks to about 11 mm, 4 dots per module (0.34 mm). The printed presets use 6. This is the smallest QR this layout offers; a print test must confirm it before it becomes a preset (open check).")] }),
  ql({ id: "ql62-headline", title: "Headline (name across the full width)", dir: "b", orient: "landscape", size: "62 × 30 to 38 mm, follows content", needs: "new layout", design: "headline", var: true, full: { w: 62, h: 38 }, print: { x: QLX, y: 0, w: QLP, h: 38 }, qrTarget: 17, qrQ: 2, em: [7, 4.2, 2.8],
    o: { m: 2, gap: 2, f1: 4.2, f2: 7, f3: 2.8, nl: 2 },
    note: [note("Idea", "The name is the headline, one or two lines across the whole label, 7 mm high (20 pt). The QR code, the code and the path sit in a row below it. For a box or a shelf read from a distance, the name is what people look for."), note("Length", "Follows the content like the QL presets do: a one-line name gives a shorter label (see the place)."), note("Needs", "A new renderer (name block over a QR row). Same data as today.")] }),
  ql({ id: "ql62-tower", title: "Tower (QR on top)", dir: "b", orient: "portrait", size: "62 × 64 mm", needs: "new layout", design: "tower", full: { w: 62, h: 64 }, print: { x: QLX, y: 0, w: QLP, h: 64 }, qrTarget: 34, qrQ: 2, em: [6, 4.6, 3],
    o: { m: 2.5, gap: 2, f1: 4.6, f2: 6, f3: 3, nl: 2 },
    note: [note("Idea", "Portrait, read upright: a big QR code (33.5 mm, 12 dots per module, very robust to scan) with the name, path and code centred under it. Good on the lid of a box that is scanned from above."), note("Needs", "Like the Spoolman Tower label (<code>spool_tower</code>), a QR-on-top layout; new for Kept."), note("Orientation", "Across the tape width, so the label is as long as the content; nothing rotates.")] }),
  ql({ id: "ql62-band", title: "Kind bar", dir: "b", orient: "landscape", size: "62 × 28 mm", needs: "new layout", design: "band", full: { w: 62, h: 28 }, print: { x: QLX, y: 0, w: QLP, h: 28 }, qrTarget: 17, qrQ: 2, em: [4.2, 4.4, 2.7],
    o: { m: 1.8, m2: 1.8, gap: 2, f1: 4.2, f2: 4.4, f3: 2.7, nl: 2, bh: 7.5 },
    note: [note("Idea", "A black bar on top carries a symbol for the kind (hexagon = thing, pin = place, box = container) and the code in white. A shelf with all three kinds is sorted by sight, without words, so no translation is needed."), note("Honest limit", "Solid black areas are printed as thermal dots: the QL handles a 7.5 mm bar, but it uses more of the roll's heat head; not printed yet.")] }),
  ql({ id: "ql62-worst", title: "Worst case: long names (Kept style, compact)", dir: "a", orient: "landscape", size: "62 × 20 mm", needs: "line map only", design: "kept", worst: true, full: { w: 62, h: 20 }, print: { x: QLX, y: 0, w: QLP, h: 20 }, qrTarget: 17, qrQ: 2, em: [4.4, 3.6, 2.7],
    o: { m: 1.5, gap: 2, f1: 4.4, f2: 3.6, f3: 2.7, nl: 2, tg: 0.4 },
    note: [note("Rule shown", "The name is cut after two lines and the path after one, each ending in “…”. The label never grows or shrinks the QR code; the lines are already bounded to 60 characters by <code>lines.py</code>."), note("Not tested", "A name of one very long word is wrapped inside the word (a last resort).")] }),
];
const QL29 = [
  ql({ id: "ql29-kept", title: "Kept style (text along the feed)", dir: "a", orient: "landscape", size: "62 × 29 mm", needs: "new medium", design: "kept", full: { w: 62, h: 29 }, print: { x: 0, y: QLX, w: 62, h: 25.93 }, qrTarget: 23, qrQ: 2, em: [4.2, 3.6, 2.6],
    o: { m: 2, gap: 2, f1: 4.2, f2: 3.6, f3: 2.6, nl: 2, tg: 0.4 },
    note: [MAP_KEPT, note("Medium", "QL 29 mm endless is in <code>QL_DK_ENDLESS_TAPES</code> (306 dots) but has no layout in <code>TAPE_GEOMETRY</code>; this needs the along layout for 29 mm. 62 × 29 is also the size of a die-cut roll (DK-11209), so the drawing fits both; Labelyard prints endless rolls only."), FEED] }),
  ql({ id: "ql29-side", title: "Name first (text along the feed)", dir: "b", orient: "landscape", size: "90 × 29 mm", needs: "new layout", design: "side", full: { w: 90, h: 29 }, print: { x: 0, y: QLX, w: 90, h: 25.93 }, qrTarget: 23, qrQ: 2, em: [3.4, 6.2, 3],
    o: { m: 2, m2: 1, gap: 2.5, f1: 3.4, f2: 6.2, f3: 3, nl: 2 },
    note: [note("Idea", "The name at 6.2 mm (17.6 pt) takes the left, the QR code the right; path and code share the bottom line. 90 × 29 mm is also the size of the die-cut address label (DK-11201)."), note("Needs", "New renderer; the same one serves the tape “name first” layouts below.")] }),
  ql({ id: "ql29-tower", title: "Tower (QR on top)", dir: "b", orient: "portrait", size: "29 × 44 mm", needs: "new layout", design: "tower", full: { w: 29, h: 44 }, print: { x: QLX, y: 0, w: 25.93, h: 44 }, qrTarget: 23, qrQ: 2, em: [3.4, 3, 2.5],
    o: { m: 1.2, gap: 1.5, f1: 3.4, f2: 3, f3: 2.5, nl: 2 },
    note: [note("Idea", "Portrait on the narrow roll: the QR box fills the printable 25.9 mm (22.4 mm box, 8 dots per module), the name and code under it."), note("Honest limit", "Only 23.5 mm of text width: a long word such as “Weihnachtsdeko” fits at 3 mm and is wrapped inside the word at larger sizes. Path is cut to one line.")] }),
];

// ---------- P-touch tapes (180 dpi, 7.087 dots per mm) ----------
const pt = (c) => prepare({ medium: "pt", dpi: 180, stack: true, needs: "line map only", ...c, full: { w: c.len, h: c.tape }, print: { x: 0, y: (c.tape - c.p) / 2, w: c.len, h: c.p }, size: `${c.len} × ${c.tape} mm tape` });
const PTNOTE = (dots, mm) => note("Printable height", `${dots} dots = ${mm} mm of the tape (dashed line). The tape is longer than the label; length is a choice.`);
const TAPE = [
  pt({ id: "pt24-kept", title: "24 mm · Kept style", dir: "a", orient: "landscape", tape: 24, p: 18.06, len: 72, design: "kept", qrTarget: 17.9, qrQ: 1, em: [4, 3.4, 2.5], o: { m: 1.5, m2: 0.6, gap: 2, f1: 4, f2: 3.4, f3: 2.5, nl: 2, tg: 0.35 },
    note: [PTNOTE(128, 18.06), MAP_KEPT, note("QR", "Same geometry as the 24 mm <code>qr_two_lines</code> (124 dots, calculated from 12 mm, not printed yet); the third line fits.")] }),
  pt({ id: "pt24-side", title: "24 mm · Name first", dir: "b", orient: "landscape", tape: 24, p: 18.06, len: 82, design: "side", qrTarget: 17.9, qrQ: 1, needs: "new layout", em: [3.2, 5.4, 2.8], o: { m: 1.5, m2: 0.6, gap: 2.5, f1: 3.2, f2: 5.4, f3: 2.8, nl: 2 },
    note: [PTNOTE(128, 18.06), note("Idea", "The name at 5.4 mm (15 pt) on up to two lines, QR on the right, path and code on the bottom line. Reads from across a bench.")] }),
  pt({ id: "pt18-kept", title: "18 mm · Kept style", dir: "a", orient: "landscape", tape: 18, p: 15.81, len: 66, design: "kept", qrTarget: 15.7, qrQ: 1, em: [3.4, 3, 2.5], o: { m: 1.4, m2: 0.5, gap: 2, f1: 3.4, f2: 3, f3: 2.5, nl: 2, tg: 0.3 },
    note: [PTNOTE(112, 15.81), MAP_KEPT, note("QR", "The box shrinks to 13.1 mm (3 dots per module) because 112 dots do not divide into 31 modules twice.")] }),
  pt({ id: "pt18-side", title: "18 mm · Name first", dir: "b", orient: "landscape", tape: 18, p: 15.81, len: 74, design: "side", qrTarget: 15.7, qrQ: 1, needs: "new layout", em: [2.8, 4.6, 2.6], o: { m: 1.4, m2: 0.5, gap: 2.5, f1: 2.8, f2: 4.6, f3: 2.6, nl: 2 },
    note: [PTNOTE(112, 15.81), note("Idea", "As on 24 mm, name at 4.6 mm (13 pt).")] }),
  pt({ id: "pt12-kept2", title: "12 mm · Kept style, two lines", dir: "a", orient: "landscape", tape: 12, p: 9.88, len: 58, design: "kept", qrTarget: 9.8, qrQ: 1, em: [3.1, 2.54], o: { m: 0.6, m2: 0.3, gap: 1.6, f1: 3.1, f2: 2.54, nl: 1, tg: 0.3 },
    note: [PTNOTE(70, 9.88), MAP_KEPT2, note("Evidence", "The printed geometry: 66 × 66 dots for the full-address QR next to two text lines (DejaVu 22 and 18 px), a phone read it on the first try (2026-12-09). Code first instead of second changes only the line map.")] }),
  pt({ id: "pt12-kept3", title: "12 mm · Kept style, three lines", dir: "a", orient: "landscape", tape: 12, p: 9.88, len: 58, design: "kept", qrTarget: 9.8, qrQ: 1, em: [2.6, 2.5, 2.5], o: { m: 0.6, m2: 0.25, gap: 1.6, f1: 2.6, f2: 2.5, f3: 2.5, nl: 1, tg: 0.1 },
    note: [PTNOTE(70, 9.88), MAP_KEPT, note("Honest limit", "All three lines sit at the printed minimum (2.5 mm, about 7 pt) with 0.1 mm between them; legible on paper, never printed. If the name is more important than the path, use the two-line variant.")] }),
  pt({ id: "pt12-side", title: "12 mm · Name first", dir: "b", orient: "landscape", tape: 12, p: 9.88, len: 62, design: "side", qrTarget: 9.8, qrQ: 1, needs: "new layout", em: [2.5, 4, 2.5], o: { m: 0.6, m2: 0.3, gap: 2, f1: 2.5, f2: 4, f3: 2.5, nl: 1 },
    note: [PTNOTE(70, 9.88), note("Idea", "One line of name at 4 mm (11 pt), path and code under it. A longer name is cut with “…”.")] }),
  pt({ id: "pt9-full", title: "9 mm · Kept style, full-address QR", dir: "a", orient: "landscape", tape: 9, p: 7.06, len: 56, design: "kept", qrTarget: 7, qrQ: 1, em: [2.6, 2.5], o: { m: 0.6, m2: 0.3, gap: 1.5, f1: 2.6, f2: 2.5, nl: 1, tg: 0.2 },
    note: [PTNOTE(50, 7.06), MAP_KEPT2, note("Honest limit", "The full address (version 3, 29 modules) leaves one dot per module: a 4.4 mm code with 0.14 mm modules. It is decided in ADR 0071 for the Spoolman link and not printed yet. It fits only while the address stays within 42 characters; one more and the code no longer fits 50 dots.")] }),
  pt({ id: "pt9-short", title: "9 mm · Kept style, short-code QR", dir: "a", orient: "landscape", tape: 9, p: 7.06, len: 56, design: "kept", qrTarget: 7, qrQ: 1, qrN: 21, needs: "new QR payload", em: [2.6, 2.5], o: { m: 0.6, m2: 0.3, gap: 1.5, f1: 2.6, f2: 2.5, nl: 1, tg: 0.2 },
    note: [PTNOTE(50, 7.06), MAP_KEPT2, note("Payload", "The QR holds the bare short code (version 1, 21 modules, 2 dots per module, 6.5 mm). It scans in a code reader but is no web address, so a phone camera shows only text. Works only if Kept's own scanner resolves a bare code (open question 1).")] }),
  pt({ id: "pt9-text", title: "9 mm · Text only", dir: "b", orient: "landscape", tape: 9, p: 7.06, len: 50, design: "text", needs: "new layout", em: [2.5, 3.2, 2.5], o: { m: 1, m2: 0.2, f1: 2.5, f2: 3.2, f3: 2.5, nl: 1 },
    note: [PTNOTE(50, 7.06), note("Idea", "No QR code: the name at 3.2 mm (9 pt), path and code under it. For things a person finds by reading, not scanning.")] }),
  pt({ id: "pt6-text", title: "6 mm · One line, no QR", dir: "b", orient: "landscape", tape: 6, p: 4.52, len: 62, design: "line", needs: "new layout", em: [3.2, 2.6], o: { m: 1, f1: 2.6, f2: 3.2 },
    note: [PTNOTE(32, 4.52), note("Idea", "Name bold at 3.2 mm (9 pt) and the code behind it, one line. Two lines would need text below 2.2 mm each.")] }),
  pt({ id: "pt6-short", title: "6 mm · One line with a short-code QR", dir: "b", orient: "landscape", tape: 6, p: 4.52, len: 62, design: "line", qrTarget: 4.5, qrQ: 1, qrN: 21, needs: "new QR payload", em: [3.2, 2.6], o: { m: 0.6, gap: 1.4, f1: 2.6, f2: 3.2 },
    note: [PTNOTE(32, 4.52), note("Payload", "Bare short code, version 1, 21 modules at one dot each (3.3 mm). ADR 0071 decided it for the Spoolman short code and a test decodes the bitmap; nobody has printed it. Same question as on 9 mm.")] }),
  { id: "pt6-nope", title: "6 mm · full-address QR", size: "6 mm tape", infeasible: "29 modules plus the quiet zone need 31 of the 32 printable dots: one dot (0.14 mm) per module, a 4.4 mm code that is no better than the 9 mm case but with no room for text beside it. One more character in the address (version 4, 33 modules) and it no longer fits at all. Reason: print-feasibility.md, “P-touch 6 mm TZe, full URL: not feasible”. Use the one-line label above." },
  { id: "pt35-nope", title: "3.5 mm · any QR code", size: "3.5 mm tape", infeasible: "24 printable dots: not even a version 1 code with its quiet zone fits at one dot per module. The 3.5 mm tape has no QR code in any Labelyard layout (ADR 0071); a Kept label here would be the code in text only. Not designed on this page." },
];

// ---------- sheets (cell sizes are typical examples; 300 dpi assumed, nothing printed yet) ----------
const sh = (c) => prepare({ medium: "sheet", dpi: 300, needs: "line map only", ...c, full: { w: c.w, h: c.h }, print: { x: 0, y: 0, w: c.w, h: c.h }, size: `${c.w} × ${c.h} mm cell` });
const SHEETNOTE = note("Sheet", "Cell sizes are typical examples (a 3 × 8 grid, 40-up and so on); the real cell comes from the chosen sheet type. The label fills the cell; the paper around it is blank. Nothing here is printed yet: module sizes are calculated for a 300 dpi laser or inkjet.");
const SHEETS = [
  sh({ id: "sh-70x36-kept", title: "A4, 24 per sheet (3 × 8) · Kept style", dir: "a", orient: "landscape", w: 70, h: 36, design: "kept", qrTarget: 24, qrQ: 3, em: [6, 4.6, 3], o: { m: 3, gap: 3, f1: 6, f2: 4.6, f3: 3, nl: 2, tg: 0.7 }, note: [MAP_KEPT, note("Against Kept", "The same arrangement as the label in Kept's own dialog: QR left, code bold, name, small path. The code is shown grouped as Kept does (see open question 2)."), SHEETNOTE] }),
  sh({ id: "sh-70x36-headline", title: "A4, 24 per sheet · Headline", dir: "b", orient: "landscape", w: 70, h: 36, design: "headline", qrTarget: 14, qrQ: 3, needs: "new layout", em: [6, 3.8, 2.8], o: { m: 3, gap: 2, f1: 3.8, f2: 6, f3: 2.8, nl: 2 }, note: [note("Idea", "As on the QL roll: name 6 mm across the cell, QR row below. The QR drops to 11.9 mm (4 dots per module) to leave room for the headline."), SHEETNOTE] }),
  sh({ id: "sh-70x36-band", title: "A4, 24 per sheet · Kind bar", dir: "b", orient: "landscape", w: 70, h: 36, design: "band", qrTarget: 22, qrQ: 3, needs: "new layout", em: [4.6, 5, 3], o: { m: 3, m2: 2.5, gap: 3, f1: 4.6, f2: 5, f3: 3, nl: 2, bh: 7 }, note: [note("Idea", "Kind symbol and code in a black bar. On a sheet the black costs ink, not thermal dots; one bar per label is small."), SHEETNOTE] }),
  sh({ id: "sh-70x36-worst", title: "A4, 24 per sheet · Worst case, Kept style", dir: "a", orient: "landscape", w: 70, h: 36, design: "kept", worst: true, qrTarget: 24, qrQ: 3, em: [6, 4.6, 3], o: { m: 3, gap: 3, f1: 6, f2: 4.6, f3: 3, nl: 2, tg: 0.7 }, note: [note("Rule shown", "Name two lines, path one line, each ending in “…”; the QR code and the code stay whole."), SHEETNOTE] }),
  sh({ id: "sh-66-kept", title: "Letter, 30 per sheet (3 × 10) · Kept style", dir: "a", orient: "landscape", w: 66.7, h: 25.4, design: "kept", qrTarget: 20, qrQ: 3, em: [4.4, 3.8, 2.7], o: { m: 2.2, gap: 2.2, f1: 4.4, f2: 3.8, f3: 2.7, nl: 2, tg: 0.5 }, note: [MAP_KEPT, SHEETNOTE] }),
  sh({ id: "sh-45-kept", title: "A4, 40 per sheet (4 × 10) · Kept style", dir: "a", orient: "landscape", w: 45.7, h: 25.4, design: "kept", qrTarget: 18, qrQ: 2, em: [3.8, 3.2, 2.5], o: { m: 1.8, gap: 1.8, f1: 3.8, f2: 3.2, f3: 2.5, nl: 2, tg: 0.4 }, note: [MAP_KEPT, note("Text width", "23.5 mm: “Akkuschrauber” fits at 3.2 mm; longer single words are wrapped inside the word."), SHEETNOTE] }),
  sh({ id: "sh-45-worst", title: "A4, 40 per sheet · Worst case, Kept style", dir: "a", orient: "landscape", w: 45.7, h: 25.4, design: "kept", worst: true, qrTarget: 18, qrQ: 2, em: [3.8, 3.2, 2.5], o: { m: 1.8, gap: 1.8, f1: 3.8, f2: 3.2, f3: 2.5, nl: 2, tg: 0.4 }, note: [SHEETNOTE] }),
  sh({ id: "sh-38-kept", title: "A4, 65 per sheet (5 × 13) · Kept style, two lines", dir: "a", orient: "landscape", w: 38.1, h: 21.2, design: "kept", qrTarget: 14, qrQ: 2, em: [3, 2.5], o: { m: 1.6, gap: 1.6, f1: 3, f2: 2.5, nl: 2, tg: 0.4 }, note: [MAP_KEPT2, SHEETNOTE] }),
  sh({ id: "sh-25-qr", title: "A4, 189 per sheet (the ASN size) · QR and code", dir: "b", orient: "landscape", w: 25.4, h: 10, design: "qrcode", qrTarget: 8.4, qrQ: 2, needs: "new layout", em: [3], o: { m: 0.8, m2: 0, gap: 1.2, f1: 3 }, note: [note("Honest limit", "A name does not fit. 3 dots per module (0.25 mm) is below the 4 to 5 dots the larger cells get: print this size at 600 dpi or test it first. The same cell is used for ASN labels (P4-7c)."), SHEETNOTE] }),
  sh({ id: "sh-63-tower", title: "A4, 9 per sheet (3 × 3) · Tower", dir: "b", orient: "portrait", w: 63.5, h: 88.9, design: "tower", qrTarget: 44, qrQ: 3, needs: "new layout", em: [6, 6.4, 4], o: { m: 4, gap: 3, f1: 6, f2: 6.4, f3: 4, nl: 2 }, note: [note("Idea", "Portrait cell for a big tag: 41.5 mm QR code, name 6.4 mm, path and code. For storage boxes and shelves."), SHEETNOTE] }),
];


// ---------- the stacked arrangement (addendum, Task 1): QR above or below, length follows the content ----------
// 5 px per mm for everything on this view, so a QL 62 label, a 24 mm tape and a cell are drawn at one scale.
const MEDIA = {
  ql62: { gtitle: "QL 62, across the roll", gsub: "62 mm wide, 696 dots = 58.9 mm printable, 300 dpi", medium: "ql", dpi: 300, full: { w: 62, h: 0 }, print: { x: QLX, y: 0, w: QLP, h: 0 }, qrQ: 2 },
  pt24: { gtitle: "PT 24 mm tape, across", gsub: "128 dots = 18.1 mm printable, 180 dpi; the tape feeds downwards", medium: "pt", dpi: 180, full: { w: 24, h: 0 }, print: { x: 2.97, y: 0, w: 18.06, h: 0 }, qrQ: 1, qrTarget: 17.9 },
  pt18: { gtitle: "PT 18 mm tape, across", gsub: "112 dots = 15.8 mm printable, 180 dpi", medium: "pt", dpi: 180, full: { w: 18, h: 0 }, print: { x: 1.1, y: 0, w: 15.81, h: 0 }, qrQ: 1, qrTarget: 15.7 },
};
// per style and medium: qrTarget (QL), text sizes in mm em f1 code, f2 name, f3 path, name lines nl, path lines ml, bar height bh
const SP = {
  kept: { stk: "kept", ql62: { qrTarget: 34, o: { m: 2, mt: 2, gap: 2, tg: 0.8, f1: 6.4, f2: 5, f3: 3.4, nl: 2, ml: 1 } }, pt24: { o: { m: 0.5, mt: 1.2, gap: 1.2, tg: 0.5, f1: 3.6, f2: 2.6, f3: 2.5, nl: 3, ml: 2 } }, pt18: { o: { m: 0.4, mt: 1.2, gap: 1, tg: 0.4, f1: 3.2, f2: 2.5, f3: 2.5, nl: 3, ml: 2 } } },
  name_first: { stk: "name", ql62: { qrTarget: 28, o: { m: 2, mt: 2, gap: 2, tg: 0.8, f1: 4.6, f2: 5.4, f3: 3.2, nl: 2, ml: 1 } }, pt24: { o: { m: 0.5, mt: 1.2, gap: 1.2, tg: 0.5, f1: 3.4, f2: 2.6, f3: 2.5, nl: 3, ml: 2 } }, pt18: { o: { m: 0.4, mt: 1.2, gap: 1, tg: 0.4, f1: 3.2, f2: 2.5, f3: 2.5, nl: 3, ml: 2 } } },
  headline: { stk: "name", ql62: { qrTarget: 28, o: { m: 2, mt: 2, gap: 2, tg: 0.8, f1: 4.6, f2: 6.6, f3: 3.2, nl: 2, ml: 1 } }, pt24: { o: { m: 0.5, mt: 1.2, gap: 1.2, tg: 0.5, f1: 3.4, f2: 2.6, f3: 2.5, nl: 3, ml: 2 } }, pt18: { o: { m: 0.4, mt: 1.2, gap: 1, tg: 0.4, f1: 3.2, f2: 2.5, f3: 2.5, nl: 3, ml: 2 } } },
  kind_bar: { stk: "band", ql62: { qrTarget: 28, o: { m: 2, mt: 2, gap: 2, tg: 0.8, f1: 5.2, f2: 5, f3: 3.2, nl: 2, ml: 1, bh: 8.5 } }, pt24: { o: { m: 0.5, mt: 1.2, gap: 1.2, tg: 0.5, f1: 2.8, f2: 2.6, f3: 2.5, nl: 3, ml: 2, bh: 5.2 } }, pt18: { o: { m: 0.4, mt: 1.2, gap: 1, tg: 0.4, f1: 2.5, f2: 2.5, f3: 2.5, nl: 3, ml: 2, bh: 4.4 } } },
  tower: { stk: "tower", ql62: { qrTarget: 34, o: { m: 2, mt: 2, gap: 2, tg: 0.8, f1: 5.2, f2: 5.6, f3: 3.4, nl: 2, ml: 1 } }, pt24: { o: { m: 0.5, mt: 1.2, gap: 1.2, tg: 0.5, f1: 3.4, f2: 2.6, f3: 2.5, nl: 3, ml: 2 } }, pt18: { o: { m: 0.4, mt: 1.2, gap: 1, tg: 0.4, f1: 3.2, f2: 2.5, f3: 2.5, nl: 3, ml: 2 } } },
};
const stk = (style, med) => { const sp = SP[style], m = MEDIA[med], q = sp[med]; const o = q.o; return prepare({ ...m, stk: sp.stk, qrTarget: q.qrTarget ?? m.qrTarget, em: [o.f1, o.f2, o.f3], o, d: undefined }); };
const grpHtml = (style, meds, extras = {}) => `<div class="grows">${meds.map((m) => stkGroup(stk(style, m), extras[m] ?? [])).join("")}</div>`;
const WRAP = ["warn", "long words wrap inside the word (Weihnachtsdeko, Akkuschrauber); 17 mm of text width"];
const WRAP18 = ["warn", "long words wrap inside the word; 14.8 mm of text width"];
const STACK_CARDS = [
  { id: "stk-kept", title: "Kept style, stacked", groups: grpHtml("kept", ["ql62", "pt24", "pt18"], { pt24: [WRAP], pt18: [WRAP18] }),
    note: [["Arrangement", "QR on top, then the code bold, the name, the path, all left aligned (spec 5.2). <code>kept_stacked</code> on QL 62 at 12 dots per module, <code>kept_stacked_tape</code> across the printable width of the tape."], ["Length", "QL 62: the label is 62 mm wide and as long as the content needs. The existing cap for across labels is 50 mm; this label measures 57 mm, and every style below comes out between 51 and 64 mm (Name first 51 to 57, Kind bar 52, Tower 57 to 64). The cap has to be raised for stacked labels (to about 70 mm) or the QR made smaller; that is a question for the maintainer."], ["Code", "<code>K7D-2QX</code> with the ASCII hyphen in every font."]] },
  { id: "stk-name", title: "Name first, stacked", groups: grpHtml("name_first", ["ql62", "pt24", "pt18"], { pt24: [WRAP], pt18: [WRAP18] }),
    note: [["Arrangement", "Name large on top, the QR below it, the code and the path last (spec 5.2, <code>headline_stacked</code> / <code>name_first_stacked_tape</code>)."], ["QR size", "10 dots per module on QL 62 (a proposal; the spec gives no size for this variant), 4 and 3 dots on the tape."], ["Tape", "The name cannot be set larger than the Kept style on 24 and 18 mm tape: the longest invented word fixes the size at about 2.6 mm. Name first and Headline are drawn the same on tape."]] },
  { id: "stk-headline", title: "Headline, stacked", groups: grpHtml("headline", ["ql62", "pt24", "pt18"], { pt24: [WRAP], pt18: [WRAP18] }),
    note: [["Arrangement", "The same stacked form as Name first with the name at 6.6 mm on QL 62; Name first and Headline lead with the name in both arrangements, so the stacked forms differ only in size (spec 5.3: they stand in for each other)."], ["Open", "Whether the two stay separate styles in the stacked arrangement, or Headline is just the larger name."]] },
  { id: "stk-bar", title: "Kind bar, stacked", groups: grpHtml("kind_bar", ["ql62", "pt24", "pt18"], { pt24: [WRAP], pt18: [WRAP18] }),
    note: [["Arrangement", "The black bar across the top with the kind symbol and the code in white, the QR below it, then the name and the path (spec 5.2, <code>kind_bar_stacked</code>). The bar is the only place the code appears."], ["Print", "A solid bar is a thermal-head load on the QL (the existing note on the Kind bar card: print test before it becomes a preset); on tape a bar of 5 mm is the same load per area."]] },
  { id: "stk-tower", title: "Tower", groups: grpHtml("tower", ["ql62", "pt24", "pt18"], { pt24: [WRAP], pt18: [WRAP18] }),
    note: [["Arrangement", "Stacked by nature: QR on top, then name, path and code, all centred (spec 5.2). Choosing the Tower fixes the direction to across. On QL 29 it is drawn on the QL 29 page (<code>tower_ql29</code>, the only style with an across form there)."], ["Not drawn", "12 mm tape and below: the code at 2.5 mm needs about 74 dots, 12 mm tape has 70 (spec 5.2)."]] },
];

// A sheet cell, turned. Portrait 63.5 x 88.9 mm: along = as the cell is (the Tower), across = the Kept style drawn for 88.9 x 63.5 and turned.
const CELLP = { w: 63.5, h: 88.9 };
const cellAlong = prepare({ medium: "sheet", dpi: 300, id: "c-along", design: "tower", full: { w: CELLP.w, h: CELLP.h }, print: { x: 0, y: 0, w: CELLP.w, h: CELLP.h }, qrTarget: 44, qrQ: 3, em: [6, 6.4, 4], o: { m: 4, gap: 3, f1: 6, f2: 6.4, f3: 4, nl: 2 } });
const cellTurned = prepare({ medium: "sheet", dpi: 300, id: "c-turned", design: "kept", cell: CELLP, full: { w: CELLP.h, h: CELLP.w }, print: { x: 0, y: 0, w: CELLP.h, h: CELLP.w }, qrTarget: 40, qrQ: 3, em: [7, 5.2, 3.6], o: { m: 3.5, gap: 4, f1: 7, f2: 5.2, f3: 3.6, nl: 3, tg: 0.8, sep: "-" } });
const figsOf = (fn, c) => `<div class="figs">${KINDS.map((k) => `<figure class="fig"><div class="lbwrap">${fn(c, k)}</div><figcaption>${c.d[k].word}</figcaption></figure>`).join("")}</div>`;
const turnedCard = `<section class="card" id="stk-cell"><header><h3>Sheet cell turned by 90 degrees (A4, 9 per sheet, 63.5 × 88.9 mm)</h3><div class="bd"><span class="badge info">Calculated</span><span class="badge warn">Proposal, spec 16</span></div></header>
<div class="grows"><div class="grp2"><h4>Along: the cell as it is <span class="muted small">portrait cell, the Tower (spec 5.4)</span></h4>${figsOf(labelHtml, cellAlong)}</div>
<div class="grp2"><h4>Across: turned by 90 degrees <span class="muted small">the Kept style drawn for 88.9 × 63.5 mm, rotated into the cell</span></h4>${figsOf(turnedHtml, cellTurned)}</div></div>
<dl class="spec" style="grid-template-columns:9rem minmax(0,1fr)"><dt>Meaning</dt><dd>“Across” in a cell does not mean stacked: it means the variant is chosen for the cell with width and height swapped and the image is turned, so a portrait cell gets the landscape Kept label reading along its long side. In a landscape cell the same choice gives a stacked label.</dd><dt>Why</dt><dd>A sheet cell is stuck by hand and read either way up; nothing else (tape, roll) may be turned, because their text rules were measured upright (spec 5.5).</dd><dt>Turn direction</dt><dd>Clockwise, drawn here; the direction is a detail for the sheet task.</dd><dt>QR</dt><dd>${cellTurned.qr.m} dots per module (calculated, 300 dpi), box ${cellTurned.qr.mm} mm; Tower along: ${cellAlong.qr.m} dots, ${cellAlong.qr.mm} mm.</dd></dl></section>`;

const ASN = prepare({ medium: "sheet", dpi: 300, id: "c-asn", design: "qrcode", full: { w: 25.4, h: 10 }, print: { x: 0, y: 0, w: 25.4, h: 10 }, qrTarget: 8.4, qrQ: 2, em: [3], o: { m: 0.8, m2: 0, gap: 1.2, f1: 3, sep: "-" } });
const OPT = (a, b, c2, sa, sb, sc) => [{ label: "Automatic", sub: sa, state: a }, { label: "Along", sub: sb, state: b }, { label: "Across", sub: sc, state: c2 }];
const disabledCard = `<section class="card" id="stk-disabled"><header><h3>Where the turned direction is disabled</h3><div class="bd"><span class="badge info">Calculated</span><span class="badge warn">Proposal, spec 16</span></div></header>
<div class="grows"><div class="grp2"><h4>A4, 189 per sheet <span class="muted small">25.4 × 10 mm cell, the ASN size</span></h4>${figsOf(labelHtml, ASN)}<p class="gv"><span class="v warn"><i></i>turned the canvas is 10 × 25.4 mm; code and QR side by side need about 25 mm of width</span></p></div>
${dirControl({ medium: "Direction, as the inbox select draws it for this cell", opts: OPT("on", "off", "dis", "Along", "As the cell is", "Turned 90°"), reason: "The turned label does not fit this cell.", resolved: "QR and code, as the cell is" })}</div>
<dl class="spec" style="grid-template-columns:9rem minmax(0,1fr)"><dt>Rule</dt><dd>The option is shown but cannot be chosen, with the reason in words under the control (a tooltip alone does not exist on a phone). A direction stored for a cell that cannot print it never fails the print: the other direction prints and the answer says so (spec 5.5).</dd></dl></section>`;
const statesCard = `<section class="card" id="stk-states"><header><h3>The direction control on other media</h3><div class="bd"><span class="badge info">Calculated</span><span class="badge warn">Proposal, spec 16</span></div></header>
<div class="grows">${dirControl({ medium: "QL 62 roll", opts: OPT("on", "off", "off", "Kept style, compact", "QR left", "QR above"), resolved: "Kept style, compact (QR left, across the roll)" })}
${dirControl({ medium: "PT 12 mm tape", opts: OPT("on", "off", "dis", "Along", "QR left", "QR above"), reason: "This tape is too narrow for an across label.", resolved: "Kept style, three lines (along)" })}
${dirControl({ medium: "QL 29 roll, style Name first", opts: OPT("on", "off", "dis", "Along", "QR left", "QR above"), reason: "QL 29 prints across for the Tower only.", resolved: "Name first (along)" })}
${dirControl({ medium: "QL 62 roll, style Tower", opts: OPT("off", "dis", "on", "", "not offered", "Stacked by nature"), reason: "The Tower is stacked by nature; the direction is fixed to across.", resolved: "Tower (QR above)" })}</div>
<dl class="spec" style="grid-template-columns:9rem minmax(0,1fr)"><dt>Words</dt><dd>The option names are the proposal; the spec calls them along and across. Each option says in a few words what it does on this medium, so no option needs a manual.</dd></dl></section>`;

const stackedView = `<div class="sec" style="--u:5px"><header><h1 class="title">Stacked: the QR above or below the rest</h1><p class="muted" style="max-width:85ch">Addendum to this page for the maintainer's wording: on a roll the label is at most the roll width high or wide (62 mm), and the length follows the content, never a fixed 62 × 100 mm. In the other direction the QR code sits <strong>above or below</strong> the rest instead of to the left. The direction choice exists for QL rolls, P-touch tape and sheet cells. Five styles, each on QL 62 and on 24 and 18 mm tape, thing, container and place; all names and codes are invented.</p>
<p class="muted small" style="max-width:85ch">Status: every drawing here is <strong>Calculated</strong>, nothing is printed. Everything is also a <strong>proposal</strong> in the sense of spec section 16: that “stacked” is the across direction on every medium, the stacked arrangement of each style, the path form of the non-Kept styles and the wording of the direction control are inferred from the maintainer's words and wait for review. Scale: 5 px = 1 mm, one scale for everything on this view; the lengths are measured from the drawn label.</p></header>
<div class="scalebar"><i style="width:calc(var(--u) * 10)"></i><span>10 mm. A 96 dpi screen shows 3.78 px per mm, so the labels are drawn 1.32 × life size. Dashed blue line: the printable area.</span></div>
${STACK_CARDS.map(stkCard).join("")}${turnedCard}${disabledCard}${statesCard}
<section class="card"><h3>Not drawn, and why</h3><ul class="muted small" style="margin:0;padding-left:18px;display:flex;flex-direction:column;gap:4px"><li><strong>QL 29 across</strong> for any style but the Tower: none; the direction falls to along (Kept style). The Tower is on the QL 29 page.</li><li><strong>PT 12, 9, 6 and 3.5 mm across:</strong> the code at 2.5 mm needs about 74 dots; these tapes have 70, 50, 32 and 24.</li><li><strong>Die-cut rolls:</strong> the control is hidden (spec 5.5).</li></ul></section></div>
<script>document.fonts.ready.then(function(){document.querySelectorAll(".lbwrap").forEach(function(w){var s=w.parentNode.querySelector("[data-len]");if(!s)return;var u=parseFloat(getComputedStyle(w).getPropertyValue("--u"))||5;var l=w.querySelector(".lb");s.textContent=(Math.round(l.getBoundingClientRect().height/u*2)/2).toFixed(1);});});</script>`;

const ALL = [...QL62, ...QL29, ...TAPE, ...SHEETS];
const real = ALL.filter((c) => !c.infeasible);
const grp = (name, list, view) => `<tr class="grp"><td colspan="5">${name}</td></tr>` + list.filter((c) => !c.infeasible).map((c) => {
  const qv = qrVerdict(c), tv = textVerdict(c);
  return `<tr><td><a href="?view=${view}#${c.id}" style="color:var(--link)">${c.title}</a><div class="muted small">${c.dir === "a" ? "(a) Kept style" : "(b) own"} · ${c.orient}</div></td><td>${c.size}</td><td><span class="v ${qv[0]}"><i></i>${c.qr ? `${c.qr.m} dots/module · ${c.qr.mm} mm` : "none"}</span></td><td><span class="v ${tv[0]}"><i></i>${Math.min(...c.em)} mm em</span></td><td>${c.needs}</td></tr>`;
}).join("");

const scale = (px) => `<div class="scalebar"><i style="width:calc(var(--u) * 10)"></i><span>10 mm. Scale ${px} px = 1 mm. A 96 dpi screen shows 3.78 px per mm, so the labels are drawn ${(px / 3.78).toFixed(2)} × life size. Dashed blue line: the printable area of the medium.</span></div>`;
const TODAY = prepare({ id: "today", medium: "ql", dpi: 300, title: "today", dir: "a", orient: "landscape", design: "today", full: { w: 62, h: 17 }, print: { x: QLX, y: 0, w: QLP, h: 17 }, qrTarget: 15, qrQ: 2, em: [4.2, 3, 2.6], size: "62 × 17 mm", needs: "", note: [], o: { m: 1.5, gap: 2, f1: 2.6, f2: 3.6, f3: 3 } });
const todayRow = `<div class="figs">${KINDS.map((k) => `<figure class="fig"><div class="lbwrap">${labelHtml(TODAY, k)}</div><figcaption>${DATA[k].word}</figcaption></figure>`).join("")}</div>`;

const section = (u, intro, cards) => `<div class="sec" style="--u:${u}px">${intro}${scale(u)}${cards.map(cardHtml).join("")}</div>`;

const overview = `<div class="sec" style="--u:4px">
<header><h1 class="title">Kept labels: layouts for every medium</h1><p class="muted" style="max-width:80ch">The operator has no good Kept labels yet. This page proposes two directions on the media Labelyard prints: <strong>(a) Kept style</strong>, the label as Kept's own dialog draws it (QR left, the short code bold, the name, a small place path), and <strong>(b) own designs</strong>. Each variant shows the three kinds side by side: <em>thing</em>, <em>container</em> and <em>place</em>. All data is invented. The QR codes have the right module count but are drawings, not scannable.</p></header>
<section class="card"><h3>How to read the cards</h3><dl class="spec" style="grid-template-columns:9rem minmax(0,1fr)"><dt>Direction</dt><dd><span class="badge info">(a) Kept style</span> is the same arrangement as Kept's label; <span class="badge plain">(b) Own design</span> is a Labelyard idea.</dd><dt>Orientation</dt><dd>As the label reads when it is stuck on: <em>landscape</em> is wider than tall, <em>portrait</em> taller than wide. P-touch tape is always a strip; a portrait strip is a landscape strip stuck on its side, so tapes have no portrait variants.</dd><dt>Needs</dt><dd><span class="badge ok">line map only</span> existing content type, different mapping of the lines (the renderer stays). <span class="badge warn">new layout</span> a new renderer. <span class="badge warn">new medium</span> a medium without a layout today. <span class="badge warn">new QR payload</span> the QR holds something other than the address.</dd><dt>Verdicts</dt><dd><span class="v ok"><i></i>as printed</span> inside what has been printed on real hardware (print-feasibility.md) · <span class="v warn"><i></i>calculated</span> follows from the dot counts, needs a print test · <span class="v bad"><i></i>not recommended</span>.</dd><dt>Quiet zone</dt><dd>Counted inside the QR box. The tape or paper edge adds white around it.</dd><dt>Fonts</dt><dd>Drawn in the mockup font. Print fonts are the ones named in print-feasibility.md (DejaVu on tape, Atkinson Hyperlegible Next and IBM Plex Mono on QL).</dd></dl></section>
<section class="card"><h3>What the app prints today (QL 62 mm, the approved container label)</h3>${todayRow}<p class="muted small" style="margin:0">Name large, then brand and model (the place is left off on purpose), then <code>Kept 7KQ-4MZ</code> small. One layout for every kind (<code>qr_three_lines</code>, preset compact) and only on the QL 62 mm roll; nothing for P-touch tape, QL 29 or sheets uses the Kept line map yet.</p></section>
<section class="card"><h3>All variants</h3><table class="mx"><thead><tr><th>Variant</th><th>Size</th><th>QR code</th><th>Smallest text</th><th>Needs</th></tr></thead><tbody>${grp("QL 62 mm roll (300 dpi)", QL62, "ql62")}${grp("QL 29 mm roll (300 dpi)", QL29, "ql29")}${grp("P-touch tape (180 dpi)", TAPE, "tape")}${grp("Sheets (A4, Letter)", SHEETS, "sheets")}</tbody></table></section>
<section class="card"><h3>Not possible, and why</h3><ul class="muted small" style="margin:0;padding-left:18px;display:flex;flex-direction:column;gap:4px"><li><strong>Full-address QR on 6 mm and 3.5 mm tape.</strong> 32 and 24 printable dots against 31 modules (with quiet zone) and no text beside it. Cards in the tape section.</li><li><strong>Three lines on 9 mm tape and below.</strong> 50 dots shared by three lines are 2 mm text each, under the printed minimum of 2.5 mm.</li><li><strong>Name and QR on a 25.4 × 10 mm cell.</strong> The cell holds a QR box and one short text; the name has no place.</li><li><strong>QL 12 mm roll.</strong> Not designed here; the medium itself is an open check (#381).</li></ul></section>
</div>`;

export default {
  file: "p5b-01-kept-label-layouts",
  title: "P5b-1 Kept label layouts",
  paper: true,
  dsf: 2,
  views: ["overview", "ql62", "ql29", "tape", "sheets", "stacked"],
  viewSpecs: [{ id: "overview" }, { id: "ql62" }, { id: "ql29" }, { id: "tape" }, { id: "sheets" }, { id: "stacked" }],
  css: LABEL_CSS + STK_CSS,
  body: () => `<div class="pg">${views({
    overview,
    ql62: section(4, `<header><h1 class="title">QL 62 mm roll</h1><p class="muted">696 printable dots across the tape = 58.9 mm (the dashed line). The label is 62 mm across; the length is free. Orientation “across” puts the text across the tape width and the label length follows the content; “along” rotates the label so it is 62 mm tall (printed rotated by the backend).</p></header>`, QL62),
    ql29: section(4, `<header><h1 class="title">QL 29 mm roll</h1><p class="muted">306 printable dots = 25.9 mm. Three layouts; the two long ones are 62 and 90 mm, the sizes of the matching die-cut rolls, but they print on the endless roll. QL 29 has no layout in the engine today, every card here is new work for the medium.</p></header>`, QL29),
    tape: section(8, `<header><h1 class="title">P-touch tape, 24 to 6 mm</h1><p class="muted">180 dpi: 7.09 dots per mm. The tape is drawn at its real width; the dashed line is what the head can print (128, 112, 70, 50 and 32 dots on laminated TZe). Only strips: the text always runs along the tape.</p></header>`, TAPE),
    sheets: section(4, `<header><h1 class="title">Sheets</h1><p class="muted">One cell of the sheet, drawn at the size of the cell. Cells are typical examples; the real sizes come from the sheet types in Labelyard. A portrait cell is also shown. Letter sheets use the same layouts at their own cell sizes.</p></header>`, SHEETS),
    stacked: stackedView,
  }, {
    overview: [
      "Mockup for approval before any code is written (D25). Nothing on this page ships.",
      "Open question 1: should a short label (9 mm and 6 mm tape) carry a QR with the bare short code (version 1, fewer modules, larger dots)? It needs Kept's own scanner to resolve a bare code; a phone camera would show only text.",
      "Open question 2: how is the code shown? Kept groups it with an underscore (K7D_2QX), the app prints a hyphen and the word “Kept” today (Kept 7KQ-4MZ). The (a) cards follow Kept; the (b) cards follow the app. One of them should win.",
      "Open question 3: which of these become built-in presets, and does a printer decide the layout (a QL 62 roll always uses X) or does each kind keep its own setting as now (integrations.kept.label.&lt;kind&gt;.layout_preset)?",
    ],
  }) }</div>`,
};
