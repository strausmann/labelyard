// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P5b-3 — Print dialog for a Kept item (variant of P4-6): style, resolved variant, direction, fallback and short-code notes.

import { P4CSS, app, badge, icon, note, views } from "../p4lib.mjs";
import { field, input, select, stepper } from "../lib.mjs";
import { MED, P5B2CSS, STYLE_LISTBOX, classicFields, dirSeg, drawn, fallbackText, resolve, styleName } from "../p5b2lib.mjs";

function page({ med = "ql62", style = "kept", dir = "auto", type = "qr_three_lines", preset = "compact", copiesFocus = false, list = false, kind = "thing" }) {
  const r = resolve(style, dir, med, { type, preset });
  const fb = fallbackText(r, style);
  const notes = [];
  if (fb) notes.push(note("warn", "Style changed", fb, "warn"));
  if (r.dirNote) notes.push(note("warn", "Direction changed", r.dirNote, "warn"));
  if (r.id === "kept_tape9_short") notes.push(note("info", "The QR code holds the short code, not the web address.", "On 9 mm and 6 mm tape the full address does not fit. A phone camera shows the code as text; type the code into Kept or Labelyard to open the item.", "info"));
  const styleCtl = list ? `<div class="select is-focus up" data-kbfocus><span>${styleName(style)}</span></div>${STYLE_LISTBOX(style)}` : select(styleName(style));
  const classic = style === "classic" ? classicFields({ type, preset, fieldFn: field, selectFn: select, hintType: "", hintPreset: "" }).replace('class="grid2 cfields"', 'class="col g12 cfields"') : "";
  const copies = copiesFocus ? input("1", { unit: "×", focus: true, caret: true, kb: true }) : stepper("1", "×");
  const btnTxt = "Print 1 label";
  return `<div class="col g24"><header class="col g4"><div class="row g12 wrap-row"><h1 class="title wrap">Akkuschrauber 18 V</h1>${badge("Thing", "plain", "archive")}</div><p class="muted">Kept · Thing · Keller › Regal 2 · <a href="#">Open in Kept ${icon("external", 14)}</a></p></header>
  <div class="idgrid">
   <section class="panel col g12 a-prev" aria-labelledby="pv-h"><h2 class="section" id="pv-h">Preview</h2><div class="paper2">${drawn(r, kind, { big: true })}</div><p class="resolved"><span class="muted">Drawn as</span> <b>${r.title}</b> <span class="muted">· ${r.size}</span></p><p class="small muted">Shown 5 px to the millimetre. ${MED[med].printer}. ${style === "classic" ? "This is the hub's own render." : "The QR code is drawn, not scannable."}</p>${notes.join("")}</section>
   <section class="panel col g16 a-print" aria-labelledby="pr-h"><h2 class="section" id="pr-h">Print</h2>${field("Printer", select(MED[med].printer), "Ready · " + (med === "pt9" ? "9 mm tape" : med === "pt12" ? "12 mm tape" : "62 mm continuous"))}${field("Style", styleCtl)}${classic}<div class="field"><label>Direction</label>${dirSeg({ med, style, dir })}</div>${field("Copies", copies)}<div class="row g8 wrap-row panel-only"><a class="btn primary" href="#">${btnTxt}</a><a class="btn" href="#">${icon("cart", 18)}Add to inbox</a></div></section>
   <section class="panel col g8 a-det" aria-labelledby="mp-h"><h2 class="section" id="mp-h">Where each part comes from</h2><dl class="kvx" style="grid-template-columns:9rem minmax(0,1fr)"><dt>QR code</dt><dd>The Kept address <code>&lt;web address&gt;/l/&lt;short code&gt;</code>; on 9 mm and 6 mm tape the bare short code.</dd><dt>Code</dt><dd>The short code in two groups of three, <code>K7D-2QX</code>.</dd><dt>Name</dt><dd>The name of the thing, up to two lines.</dd><dt>Path</dt><dd>The place path without the location, <code>Keller › Regal 2</code>; a container shows brand and model instead.</dd></dl></section>
  </div>
  <div class="printbar bar-only" role="region" aria-label="Print"><span class="grow"></span><a class="btn" href="#">${icon("cart", 18)}Add to inbox</a><a class="btn primary" href="#">${btnTxt}</a></div></div>`;
}

export default {
  file: "p5b-03-kept-print-dialog",
  title: "P5b-3 Kept print dialog",
  views: ["roll", "classic", "list", "tape", "copies"],
  viewSpecs: [{ id: "roll" }, { id: "classic" }, { id: "list", kb: true }, { id: "tape" }, { id: "copies", kb: true }],
  css: P4CSS + P5B2CSS + `.a-print .dc{max-width:none}.a-print .dseg .o small{font-size:11px}.a-print .cfields{margin:0}.a-print .listbox{margin-top:4px}`,
  body: () => app({ active: "", content: views({
    roll: page({}),
    classic: page({ style: "classic" }),
    list: page({ list: true }),
    tape: page({ med: "pt9", style: "tower", dir: "across" }),
    copies: page({ copiesFocus: true }),
  }, {
    roll: ["The print page of a Kept item (variant of P4-6) with the new Print panel: Printer, Style, Direction, Copies. The default is the Kept style with Automatic, which on a 62 mm roll is the compact Kept label. Under the preview the resolved variant is named (“Drawn as Kept style, compact · 62 × 20 mm”), so the person sees what Automatic means for this printer.", "The list of styles is the same six everywhere (Kept style, Name first, Headline, Kind bar, Tower, Classic). The direction control shows the options Automatic, Across and Along."],
    classic: ["A migrated install: Classic is selected and shows its two selects (content type, layout preset) with the stored values, and the preview is the rc.2 label (name, “In Regal 2”, “Kept K7D-2QX”), a real render from the hub."],
    list: ["The style list open with the on-screen keyboard height (390 × 500): the select, the list and the Print button stay in view. Each entry carries its one-line description."],
    tape: ["9 mm tape with the Tower and Across chosen: the Tower cannot be drawn on 9 mm tape and falls back to the Kept style with a short-code QR (spec 5.3); Across is not possible on a tape this narrow, so the label prints along. The dialog says both, and says what the short-code QR means for a phone camera (note key short_code_qr, spec 8). Nothing fails: it prints."],
    copies: ["The copies field focused on a phone: with the on-screen keyboard open the field and the Print button stay visible."],
  }) }),
};
