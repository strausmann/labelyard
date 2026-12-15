// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P4-7c — Paperless: one ASN label close up (QR with <prefix><number> and the same text beside it, true 25.4 × 10 mm proportions) and the sheet with used and free cells (#151).

import { P4CSS, app, asnSheet, crumbsP4, icon, ic, note, qr, range, views } from "../p4lib.mjs";

const label = (u, num = "ASN00107") => `<div class="truelabel" style="--u:${u}px;width:${25.4 * u}px;height:${10 * u}px;gap:${u * 1.2}px;padding:0 ${u * 1}px">${qr("asn:" + num, 8 * u)}<b style="font-family:'Atkinson Hyperlegible Mono',monospace;font-size:${u * 2.55}px;line-height:1;white-space:nowrap;letter-spacing:-.02em">${num}</b></div>`;
const dims = (u, l) => `<div class="col g4" style="width:${25.4 * u + 2}px;max-width:100%"><div class="dim"><span>25.4 mm</span><i></i></div><div class="row g8">${l}<div class="dimv" style="height:${10 * u}px"><span>10 mm</span><i></i></div></div></div>`;

function page(v) {
  const fresh = range(1, 50);
  return `<div class="col g24">${crumbsP4("Paperless", "Print ASN labels", "Label")}<header class="col g4"><h1 class="title">ASN label</h1><p class="muted">Sheet type L4731REV · 25.4 × 10 mm · 189 per sheet · prefix <code>ASN</code>, 5 digits</p></header>
  <div class="grid2" style="grid-template-columns:minmax(0,1fr) minmax(0,22rem);align-items:start">
   <div class="col g16">
    <section class="panel col g12" aria-labelledby="cl-h"><h2 class="section" id="cl-h">Close-up, 12 × true size</h2>${dims(12, label(12))}
     <p class="small muted">The QR code carries <code>ASN00107</code>, the prefix and the number, as Paperless reads it. The same text stands beside it at a readable size (about 3 mm high). Prefix and padding as configured.</p></section>
    <section class="panel col g12" aria-labelledby="ts-h"><h2 class="section" id="ts-h">True size on screen</h2><div class="row g16 wrap-row" style="align-items:center">${label(3.78)}${label(3.78, "ASN00112")}${label(3.78, "ASN00118")}</div><p class="small muted">Screens vary slightly in size: check the real size with the calibration sheet.</p></section>
    <section class="panel col g8" aria-labelledby="rd-h"><h2 class="section" id="rd-h">Sheet values</h2><dl class="kv"><dt>Margins</dt><dd>13.5 mm top and bottom · 8.6 mm left and right</dd><dt>Gaps</dt><dd>2.5 mm across · 0 mm down (the calibration sheet settles this)</dd><dt>Layout</dt><dd>7 across × 27 down, pitch 10 mm</dd></dl></section>
   </div>
   <section class="panel col g12" aria-labelledby="sh-h"><h2 class="section" id="sh-h">Sheet</h2>${asnSheet(v === "partly" ? { used: [], fresh, sheet: "New sheet", hl: 1 } : { used: range(1, 149), fresh: range(150, 189), sheet: "L4731REV-0004", hl: 150 })}
    <p class="small muted">${v === "partly" ? "The first label goes into cell 1 (outlined). Cells 51 to 189 stay free for later." : "The first label goes into cell 150 (outlined), the first free cell. Used cells stay as they were."}</p></section></div></div>`;
}
export default {
  file: "p4-07c-asn-label",
  title: "P4-7c ASN label and sheet preview",
  views: ["new-sheet", "started-sheet"],
  viewSpecs: [{ id: "new-sheet" }, { id: "started-sheet" }],
  css: P4CSS + `@media(max-width:1023px){.grid2{grid-template-columns:minmax(0,1fr)!important}}`,
  body: () => app({ active: "Paperless", content: views({ "new-sheet": page("partly"), "started-sheet": page("started") }, {
    "new-sheet": [
      "One label at the proportions of the real one (25.4 × 10 mm, drawn 12 times larger with measures): the QR code with <prefix><number> on the left, the same text readable beside it. The second panel draws three labels at about true size (CSS millimetres, so only approximately).",
      "The sheet map shows the used cells (grey), this job's cells (blue), the free cells (white) and the first cell that will be printed (outlined). It is the preview that appears in the job page (P4-7a) and in the archive afterwards.",
      "Open point for the build: the issue says the 0 mm gap down may be wrong for the real sheet; the calibration sheet from 1.8.0 settles it and the values here follow the issue until then.",
    ],
    "started-sheet": ["Using up a started sheet: 149 cells used, the 40 free cells filled in order."],
  }) }),
};
